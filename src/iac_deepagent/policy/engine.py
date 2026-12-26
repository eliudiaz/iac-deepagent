"""Evaluate Checkov/OPA-style rules against stack manifests and Terraform."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from iac_deepagent.stacks.registry import StackManifest, StackRegistry
from iac_deepagent.telemetry import traced_span

REQUIRED_TAGS = ("owner", "environment", "project")
WORLD_CIDRS = {"0.0.0.0/0", "::/0"}
TAGGABLE_TYPES = {
    "vpc",
    "subnet",
    "security_group",
    "volume",
    "bucket",
    "cluster",
    "node_group",
    "deployment",
    "service",
}


@dataclass(slots=True)
class Finding:
    rule_id: str
    title: str
    severity: str
    stack: str
    resource: str
    message: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "title": self.title,
            "severity": self.severity,
            "stack": self.stack,
            "resource": self.resource,
            "message": self.message,
        }


@dataclass(slots=True)
class PolicyResult:
    passed: bool
    findings: list[Finding] = field(default_factory=list)
    checked_rules: list[str] = field(default_factory=list)
    stacks: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "findings": [finding.as_dict() for finding in self.findings],
            "checked_rules": list(self.checked_rules),
            "stacks": list(self.stacks),
            "blocking": [finding.as_dict() for finding in self.findings if finding.severity in {"high", "critical"}],
        }


class PolicyEngine:
    """Run the local policy pack. Optionally shell out to Checkov when installed."""

    def __init__(self, rules_path: Path) -> None:
        self.rules_path = Path(rules_path)
        raw = yaml.safe_load(self.rules_path.read_text(encoding="utf-8")) or {}
        self.fail_on = set(raw.get("fail_on") or ["high", "critical"])
        self.rules = {rule["id"]: rule for rule in raw.get("rules") or []}

    def review(self, registry: StackRegistry) -> PolicyResult:
        with traced_span("iac.policy.review", stacks=",".join(registry.ordered_names())):
            findings: list[Finding] = []
            for manifest in registry.all():
                findings.extend(self._review_manifest(manifest))
                findings.extend(self._review_terraform(manifest))
            blocking = [finding for finding in findings if finding.severity in self.fail_on]
            return PolicyResult(
                passed=not blocking,
                findings=findings,
                checked_rules=sorted(self.rules),
                stacks=registry.ordered_names(),
            )

    def _rule(self, rule_id: str) -> dict[str, Any]:
        return self.rules[rule_id]

    def _finding(self, rule_id: str, stack: str, resource: str, message: str) -> Finding:
        rule = self._rule(rule_id)
        return Finding(
            rule_id=rule_id,
            title=str(rule["title"]),
            severity=str(rule["severity"]),
            stack=stack,
            resource=resource,
            message=message,
        )

    def _review_manifest(self, manifest: StackManifest) -> list[Finding]:
        findings: list[Finding] = []
        for resource in manifest.resources:
            rtype = str(resource.get("type") or "resource")
            name = str(resource.get("name") or "unnamed")
            address = f"{rtype}.{name}"
            findings.extend(self._check_tags(manifest.name, address, rtype, resource))
            findings.extend(self._check_network(manifest.name, address, rtype, resource))
            findings.extend(self._check_encryption(manifest.name, address, rtype, resource))
            findings.extend(self._check_workload(manifest.name, address, rtype, resource))
            findings.extend(self._check_bucket(manifest.name, address, rtype, resource))
        return findings

    def _check_tags(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        if rtype not in TAGGABLE_TYPES:
            return []
        tags = resource.get("tags") or {}
        missing = [tag for tag in REQUIRED_TAGS if not tags.get(tag)]
        if missing:
            return [
                self._finding(
                    "CKV_IAC_002",
                    stack,
                    address,
                    f"missing required tags: {', '.join(missing)}",
                )
            ]
        return []

    def _check_network(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        findings: list[Finding] = []
        if rtype in {"vpc", "subnet"}:
            cidr = str(resource.get("cidr") or "")
            if cidr and not _is_private_cidr(cidr):
                findings.append(self._finding("CKV_IAC_005", stack, address, f"CIDR {cidr} is not RFC1918"))
        if rtype == "security_group":
            for rule in resource.get("ingress") or []:
                port = int(rule.get("port") or 0)
                cidr = str(rule.get("cidr") or "")
                if port == 22 and cidr in WORLD_CIDRS:
                    findings.append(
                        self._finding(
                            "CKV_IAC_001",
                            stack,
                            address,
                            f"SSH is open to {cidr}",
                        )
                    )
                if port == 6443 and cidr in WORLD_CIDRS:
                    findings.append(
                        self._finding(
                            "CKV_IAC_006",
                            stack,
                            address,
                            f"Kubernetes API is open to {cidr}",
                        )
                    )
        return findings

    def _check_encryption(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        if rtype in {"volume", "bucket", "disk"} and resource.get("encrypted") is not True:
            return [self._finding("CKV_IAC_003", stack, address, "encryption at rest is disabled")]
        return []

    def _check_workload(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        if rtype in {"deployment", "pod", "container"} and (
            resource.get("privileged") is True or resource.get("host_network") is True
        ):
            return [
                self._finding(
                    "CKV_IAC_004",
                    stack,
                    address,
                    "privileged or hostNetwork workloads are forbidden",
                )
            ]
        return []

    def _check_bucket(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        if rtype == "bucket" and str(resource.get("acl") or "private") in {
            "public-read",
            "public-read-write",
        }:
            return [self._finding("CKV_IAC_007", stack, address, f"bucket ACL {resource.get('acl')} is public")]
        return []

    def _review_terraform(self, manifest: StackManifest) -> list[Finding]:
        findings: list[Finding] = []
        for tf_file in sorted(manifest.path.glob("*.tf")):
            text = tf_file.read_text(encoding="utf-8")
            findings.extend(self._scan_terraform_text(manifest.name, tf_file.name, text))
        return findings

    def _scan_terraform_text(self, stack: str, filename: str, text: str) -> list[Finding]:
        findings: list[Finding] = []
        if re.search(r"privileged\s*=\s*true", text):
            findings.append(self._finding("CKV_IAC_004", stack, filename, "Terraform sets privileged = true"))
        if re.search(r'acl\s*=\s*"public-read', text):
            findings.append(self._finding("CKV_IAC_007", stack, filename, "Terraform sets a public bucket ACL"))
        if re.search(r"encrypted\s*=\s*false", text):
            findings.append(self._finding("CKV_IAC_003", stack, filename, "Terraform disables encryption"))
        if _tf_opens_port_to_world(text, 22):
            findings.append(self._finding("CKV_IAC_001", stack, filename, "Terraform opens SSH to the world"))
        if _tf_opens_port_to_world(text, 6443):
            findings.append(
                self._finding("CKV_IAC_006", stack, filename, "Terraform opens the Kubernetes API to the world")
            )
        return findings


def _is_private_cidr(cidr: str) -> bool:
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False
    return bool(network.is_private)


def _tf_opens_port_to_world(text: str, port: int) -> bool:
    if "0.0.0.0/0" not in text and "::/0" not in text:
        return False
    return bool(re.search(rf"(from_port|port)\s*=\s*{port}", text))
