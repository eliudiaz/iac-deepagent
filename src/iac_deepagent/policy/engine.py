"""Evaluate Checkov/OPA-style rules against stack manifests, Terraform, and plan JSON."""

from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from iac_deepagent.stacks.registry import StackManifest, StackRegistry
from iac_deepagent.telemetry import traced_span

REQUIRED_TAGS = ("owner", "environment", "project")
WORLD_CIDRS = {"0.0.0.0/0", "::/0"}
DB_PORTS = {3306, 5432, 6379}
CRITICAL_PORTS = {22, 3389, 3306, 5432, 6379, 6443, 9200, 27017}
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
    "database",
    "iam_policy",
}
STATEFUL_TYPES = {"database", "volume", "bucket", "disk"}
SECRET_KEY_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)",
    re.IGNORECASE,
)
SECRET_VALUE_RE = re.compile(
    r"(?i)(aws_secret_access_key|password|api[_-]?key|secret[_-]?key)\s*[:=]\s*['\"][^'\"]{6,}['\"]"
)
PLAN_JSON_NAMES = {"plan.json", "tfplan.json", "tofu-plan.json"}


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
    """Run the local policy pack against manifests, Terraform, and plan JSON."""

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
                findings.extend(self._review_plan_files(manifest.path, manifest.name))
            findings.extend(self._review_plan_files(registry.stacks_dir, registry.stacks_dir.name))
            return self._result(findings, registry.ordered_names())

    def review_target(self, target: Path) -> PolicyResult:
        target = Path(target)
        with traced_span("iac.policy.review_target", target=str(target)):
            if target.is_file():
                if target.suffix == ".json":
                    findings = self.review_plan_json(json.loads(target.read_text(encoding="utf-8")), target.stem)
                    return self._result(findings, [target.stem])
                if target.suffix == ".tf":
                    findings = self._scan_terraform_text(
                        target.parent.name, target.name, target.read_text(encoding="utf-8")
                    )
                    return self._result(findings, [target.parent.name])
                if target.name == "stack.yaml":
                    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
                    manifest = StackManifest(
                        name=str(raw.get("name") or target.parent.name),
                        path=target.parent,
                        depends_on=list(raw.get("depends_on") or []),
                        resources=list(raw.get("resources") or []),
                        outputs=dict(raw.get("outputs") or {}),
                        raw=raw,
                    )
                    return self._result(self._review_manifest(manifest), [manifest.name])
                raise FileNotFoundError(f"unsupported policy target: {target}")

            findings: list[Finding] = []
            stacks: list[str] = []
            stack_dirs = [
                child
                for child in sorted(target.iterdir())
                if child.is_dir() and (child / "stack.yaml").is_file()
            ]
            if stack_dirs:
                registry = StackRegistry(target)
                result = self.review(registry)
                return result
            if (target / "stack.yaml").is_file():
                registry = StackRegistry(target.parent)
                manifest = next(item for item in registry.all() if item.path == target)
                findings.extend(self._review_manifest(manifest))
                findings.extend(self._review_terraform(manifest))
                findings.extend(self._review_plan_files(target, manifest.name))
                stacks.append(manifest.name)
            else:
                for tf_file in sorted(target.rglob("*.tf")):
                    findings.extend(
                        self._scan_terraform_text(
                            tf_file.parent.name, tf_file.name, tf_file.read_text(encoding="utf-8")
                        )
                    )
                findings.extend(self._review_plan_files(target, target.name))
                stacks.append(target.name)
            return self._result(findings, stacks)

    def review_plan_json(self, plan: dict[str, Any], stack: str = "plan") -> list[Finding]:
        findings: list[Finding] = []
        resources = list(_iter_plan_resources(plan))
        for resource in resources:
            findings.extend(self._review_generic_resource(stack, resource))
        findings.extend(self._check_plan_actions(stack, plan))
        return findings

    def _result(self, findings: list[Finding], stacks: list[str]) -> PolicyResult:
        blocking = [finding for finding in findings if finding.severity in self.fail_on]
        return PolicyResult(
            passed=not blocking,
            findings=findings,
            checked_rules=sorted(self.rules),
            stacks=stacks,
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
        findings.extend(self._scan_secrets(manifest.name, "stack.yaml", json.dumps(manifest.raw)))
        if manifest.raw.get("variables"):
            findings.extend(
                self._check_secret_mapping(manifest.name, "stack.yaml", manifest.raw.get("variables") or {})
            )
        for resource in manifest.resources:
            findings.extend(self._review_generic_resource(manifest.name, _normalize_manifest_resource(resource)))
        return findings

    def _review_generic_resource(self, stack: str, resource: dict[str, Any]) -> list[Finding]:
        rtype = str(resource.get("type") or "resource")
        name = str(resource.get("name") or resource.get("address") or "unnamed")
        address = str(resource.get("address") or f"{rtype}.{name}")
        values = dict(resource.get("values") or resource)
        findings: list[Finding] = []
        findings.extend(self._check_tags(stack, address, rtype, values))
        findings.extend(self._check_network(stack, address, rtype, values))
        findings.extend(self._check_encryption(stack, address, rtype, values))
        findings.extend(self._check_workload(stack, address, rtype, values))
        findings.extend(self._check_bucket(stack, address, rtype, values))
        findings.extend(self._check_iam(stack, address, rtype, values))
        findings.extend(self._check_database(stack, address, rtype, values))
        findings.extend(self._check_bucket_controls(stack, address, rtype, values))
        findings.extend(self._check_secret_mapping(stack, address, values))
        findings.extend(self._check_deletion_protection(stack, address, rtype, values))
        findings.extend(self._check_wildcard_sg(stack, address, rtype, values))
        return findings

    def _check_tags(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        canonical = _canonical_type(rtype)
        if canonical not in TAGGABLE_TYPES:
            return []
        tags = resource.get("tags") or resource.get("tags_all") or {}
        missing = [tag for tag in REQUIRED_TAGS if not tags.get(tag)]
        if missing:
            return [self._finding("CKV_IAC_002", stack, address, f"missing required tags: {', '.join(missing)}")]
        return []

    def _check_network(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        findings: list[Finding] = []
        canonical = _canonical_type(rtype)
        if canonical in {"vpc", "subnet"}:
            cidr = str(resource.get("cidr") or resource.get("cidr_block") or "")
            if cidr and not _is_private_cidr(cidr):
                findings.append(self._finding("CKV_IAC_005", stack, address, f"CIDR {cidr} is not RFC1918"))
        if canonical == "security_group":
            for rule in _ingress_rules(resource):
                port = int(rule.get("port") or 0)
                cidr = str(rule.get("cidr") or "")
                if port == 22 and cidr in WORLD_CIDRS:
                    findings.append(self._finding("CKV_IAC_001", stack, address, f"SSH is open to {cidr}"))
                if port == 6443 and cidr in WORLD_CIDRS:
                    findings.append(self._finding("CKV_IAC_006", stack, address, f"Kubernetes API is open to {cidr}"))
        return findings

    def _check_encryption(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        canonical = _canonical_type(rtype)
        encrypted = resource.get("encrypted")
        if encrypted is None:
            encrypted = resource.get("storage_encrypted")
        if canonical in {"volume", "bucket", "disk", "database"} and encrypted is False:
            return [self._finding("CKV_IAC_003", stack, address, "encryption at rest is disabled")]
        if canonical in {"volume", "bucket", "disk"} and encrypted is not True:
            return [self._finding("CKV_IAC_003", stack, address, "encryption at rest is disabled")]
        return []

    def _check_workload(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        canonical = _canonical_type(rtype)
        if canonical in {"deployment", "pod", "container"} and (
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
        canonical = _canonical_type(rtype)
        if canonical == "bucket" and str(resource.get("acl") or "private") in {"public-read", "public-read-write"}:
            return [self._finding("CKV_IAC_007", stack, address, f"bucket ACL {resource.get('acl')} is public")]
        return []

    def _check_iam(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        canonical = _canonical_type(rtype)
        blobs: list[Any] = []
        if canonical == "iam_policy" or "iam" in rtype or "policy" in resource:
            blobs.extend([resource.get("policy"), resource.get("statement"), resource.get("statements")])
            blobs.append(resource.get("actions") or resource.get("Action"))
            blobs.append(resource.get("resources") or resource.get("Resource"))
        text = json.dumps(blobs)
        if re.search(r'"Action"\s*:\s*"\*"', text) or re.search(r'"Resource"\s*:\s*"\*"', text):
            return [self._finding("CKV_IAC_008", stack, address, "IAM policy grants wildcard Action or Resource")]
        actions = resource.get("actions") or resource.get("Action") or []
        resources = resource.get("resources") or resource.get("Resource") or []
        if _contains_star(actions) or _contains_star(resources):
            return [self._finding("CKV_IAC_008", stack, address, "IAM policy grants wildcard Action or Resource")]
        return []

    def _check_database(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        findings: list[Finding] = []
        canonical = _canonical_type(rtype)
        if resource.get("publicly_accessible") is True:
            findings.append(self._finding("CKV_IAC_009", stack, address, "database is publicly accessible"))
        if canonical == "security_group":
            for rule in _ingress_rules(resource):
                port = int(rule.get("port") or 0)
                cidr = str(rule.get("cidr") or "")
                if port in DB_PORTS and cidr in WORLD_CIDRS:
                    findings.append(
                        self._finding("CKV_IAC_009", stack, address, f"database port {port} is open to {cidr}")
                    )
        return findings

    def _check_bucket_controls(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        if _canonical_type(rtype) != "bucket":
            return []
        missing = []
        if resource.get("versioning") is not True:
            missing.append("versioning")
        encrypted = resource.get("encrypted")
        if encrypted is None:
            encrypted = resource.get("sse")
        if encrypted is not True:
            missing.append("encryption")
        if resource.get("logging") is not True:
            missing.append("logging")
        if missing:
            return [self._finding("CKV_IAC_010", stack, address, f"bucket missing {', '.join(missing)}")]
        return []

    def _check_secret_mapping(self, stack: str, address: str, values: dict[str, Any]) -> list[Finding]:
        findings: list[Finding] = []
        for key, value in values.items():
            if isinstance(value, dict):
                findings.extend(self._check_secret_mapping(stack, address, value))
            elif isinstance(value, str) and SECRET_KEY_RE.search(str(key)) and value and not value.startswith("var."):
                if value.lower() not in {"changeme", "replace-me"} and len(value) >= 6:
                    findings.append(
                        self._finding("CKV_IAC_011", stack, address, f"plaintext secret in attribute {key}")
                    )
        return findings

    def _check_deletion_protection(
        self, stack: str, address: str, rtype: str, resource: dict[str, Any]
    ) -> list[Finding]:
        canonical = _canonical_type(rtype)
        tags = resource.get("tags") or {}
        environment = str(resource.get("environment") or tags.get("environment") or "")
        unprotected = resource.get("deletion_protection") is not True
        if canonical in STATEFUL_TYPES and environment == "production" and unprotected:
            return [
                self._finding(
                    "CKV_IAC_012",
                    stack,
                    address,
                    "production stateful resource lacks deletion protection",
                )
            ]
        return []

    def _check_wildcard_sg(self, stack: str, address: str, rtype: str, resource: dict[str, Any]) -> list[Finding]:
        if _canonical_type(rtype) != "security_group":
            return []
        findings: list[Finding] = []
        for direction, rules in (("ingress", _ingress_rules(resource)), ("egress", _egress_rules(resource))):
            for rule in rules:
                cidr = str(rule.get("cidr") or "")
                port = int(rule.get("port") or 0)
                protocol = str(rule.get("protocol") or "tcp")
                if cidr in WORLD_CIDRS and (port in CRITICAL_PORTS or port == 0 or protocol in {"-1", "all"}):
                    findings.append(
                        self._finding(
                            "CKV_IAC_013",
                            stack,
                            address,
                            f"wildcard {direction} rule on critical port {port or 'all'} to {cidr}",
                        )
                    )
        return findings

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
        if re.search(r'(Action|actions)\s*=\s*"\*"', text) or re.search(r'(Resource|resources)\s*=\s*"\*"', text):
            findings.append(self._finding("CKV_IAC_008", stack, filename, "Terraform IAM policy uses a wildcard"))
        for port in sorted(DB_PORTS):
            if _tf_opens_port_to_world(text, port):
                findings.append(
                    self._finding("CKV_IAC_009", stack, filename, f"Terraform opens database port {port} to the world")
                )
        if re.search(r"publicly_accessible\s*=\s*true", text):
            findings.append(self._finding("CKV_IAC_009", stack, filename, "Terraform sets publicly_accessible = true"))
        if re.search(r"versioning\s*=\s*false", text) or re.search(r"logging\s*=\s*false", text):
            findings.append(
                self._finding("CKV_IAC_010", stack, filename, "Terraform disables bucket versioning or logging")
            )
        findings.extend(self._scan_secrets(stack, filename, text))
        if re.search(r'environment\s*=\s*"production"', text) and re.search(r"deletion_protection\s*=\s*false", text):
            findings.append(
                self._finding("CKV_IAC_012", stack, filename, "Terraform disables deletion protection in production")
            )
        if ("0.0.0.0/0" in text or "::/0" in text) and re.search(r"(from_port|to_port|port)\s*=\s*0", text):
            findings.append(
                self._finding("CKV_IAC_013", stack, filename, "Terraform opens a wildcard port to the world")
            )
        return findings

    def _scan_secrets(self, stack: str, resource: str, text: str) -> list[Finding]:
        if SECRET_VALUE_RE.search(text):
            return [self._finding("CKV_IAC_011", stack, resource, "plaintext secret or credential found in IaC")]
        return []

    def _review_plan_files(self, directory: Path, stack: str) -> list[Finding]:
        findings: list[Finding] = []
        if not directory.is_dir():
            return findings
        for path in sorted(directory.glob("*.json")):
            if path.name in PLAN_JSON_NAMES or path.name.endswith(".tfplan.json") or _looks_like_plan(path):
                try:
                    plan = json.loads(path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    continue
                if isinstance(plan, dict) and _looks_like_plan_document(plan):
                    findings.extend(self.review_plan_json(plan, stack if stack else path.stem))
        return findings

    def _check_plan_actions(self, stack: str, plan: dict[str, Any]) -> list[Finding]:
        if plan.get("iac_deepagent", {}).get("allow_destroy") is True:
            return []
        findings: list[Finding] = []
        for change in plan.get("resource_changes") or []:
            actions = list((change.get("change") or {}).get("actions") or [])
            address = str(change.get("address") or "unknown")
            if "delete" in actions:
                findings.append(
                    self._finding(
                        "CKV_IAC_014",
                        stack,
                        address,
                        f"plan contains destructive actions {actions}",
                    )
                )
        if plan.get("resource_drift"):
            findings.append(self._finding("CKV_IAC_014", stack, "plan", "plan JSON reports resource drift"))
        return findings


def _canonical_type(rtype: str) -> str:
    mapping = {
        "aws_vpc": "vpc",
        "aws_subnet": "subnet",
        "aws_security_group": "security_group",
        "aws_ebs_volume": "volume",
        "aws_s3_bucket": "bucket",
        "aws_db_instance": "database",
        "aws_iam_policy": "iam_policy",
        "aws_iam_role_policy": "iam_policy",
        "google_storage_bucket": "bucket",
    }
    return mapping.get(rtype, rtype)


def _normalize_manifest_resource(resource: dict[str, Any]) -> dict[str, Any]:
    values = dict(resource)
    values["type"] = str(resource.get("type") or "resource")
    values["name"] = str(resource.get("name") or "unnamed")
    values["address"] = f"{values['type']}.{values['name']}"
    values["values"] = resource
    return values


def _ingress_rules(resource: dict[str, Any]) -> list[dict[str, Any]]:
    rules = []
    for rule in resource.get("ingress") or []:
        cidrs = rule.get("cidr_blocks") or rule.get("cidr") or []
        if isinstance(cidrs, str):
            cidrs = [cidrs]
        port = rule.get("port") or rule.get("from_port") or 0
        if not cidrs:
            rules.append({"port": port, "cidr": "", "protocol": rule.get("protocol")})
        for cidr in cidrs:
            rules.append({"port": port, "cidr": cidr, "protocol": rule.get("protocol")})
    return rules


def _egress_rules(resource: dict[str, Any]) -> list[dict[str, Any]]:
    rules = []
    for rule in resource.get("egress") or []:
        cidrs = rule.get("cidr_blocks") or rule.get("cidr") or []
        if isinstance(cidrs, str):
            cidrs = [cidrs]
        port = rule.get("port") or rule.get("from_port") or 0
        if not cidrs:
            rules.append({"port": port, "cidr": "", "protocol": rule.get("protocol")})
        for cidr in cidrs:
            rules.append({"port": port, "cidr": cidr, "protocol": rule.get("protocol")})
    return rules


def _contains_star(value: Any) -> bool:
    if value == "*":
        return True
    if isinstance(value, list):
        return any(item == "*" for item in value)
    return False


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


def _looks_like_plan(path: Path) -> bool:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(raw, dict) and _looks_like_plan_document(raw)


def _looks_like_plan_document(plan: dict[str, Any]) -> bool:
    return any(key in plan for key in ("planned_values", "resource_changes", "format_version", "terraform_version"))


def _iter_plan_resources(plan: dict[str, Any]) -> list[dict[str, Any]]:
    resources: list[dict[str, Any]] = []
    root = ((plan.get("planned_values") or {}).get("root_module") or {})
    for resource in root.get("resources") or []:
        values = dict(resource.get("values") or {})
        values["type"] = resource.get("type")
        values["name"] = resource.get("name")
        values["address"] = resource.get("address")
        resources.append(values)
    if not resources:
        for change in plan.get("resource_changes") or []:
            after = dict((change.get("change") or {}).get("after") or {})
            after["type"] = change.get("type")
            after["name"] = change.get("name")
            after["address"] = change.get("address")
            resources.append(after)
    return resources
