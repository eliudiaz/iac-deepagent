#!/usr/bin/env python3
"""Self-contained IaC policy checker. Python 3.11+ standard library only."""
from __future__ import annotations

import argparse
import ipaddress
import json
import re
import sys
from pathlib import Path

RULES = {
    "CKV_IAC_001": ("SSH must not be open to the world", "high"),
    "CKV_IAC_002": ("Required ownership tags", "high"),
    "CKV_IAC_003": ("Encryption at rest", "high"),
    "CKV_IAC_004": ("No privileged containers", "critical"),
    "CKV_IAC_005": ("VPC CIDRs must be private", "high"),
    "CKV_IAC_006": ("Kubernetes API must not be public", "critical"),
    "CKV_IAC_007": ("Public object storage is forbidden", "high"),
    "CKV_IAC_008": ("IAM policies must not use wildcard actions or resources", "critical"),
    "CKV_IAC_009": ("Databases must not be publicly exposed", "critical"),
    "CKV_IAC_010": ("Object storage must enable versioning, encryption, and logging", "high"),
    "CKV_IAC_011": ("Plaintext secrets are forbidden in IaC", "critical"),
    "CKV_IAC_012": ("Production stateful resources require deletion protection", "high"),
    "CKV_IAC_013": ("Wildcard security-group rules on critical ports are forbidden", "high"),
    "CKV_IAC_014": ("Unexpected destructive or drift actions in plan JSON", "high"),
}
FAIL_ON = {"high", "critical"}
TAGS = ("owner", "environment", "project")
WORLD = {"0.0.0.0/0", "::/0"}
DB_PORTS = {3306, 5432, 6379}
CRITICAL_PORTS = {22, 3389, 3306, 5432, 6379, 6443, 9200, 27017}
TAGGABLE = {
    "vpc", "subnet", "security_group", "volume", "bucket", "cluster",
    "node_group", "deployment", "service", "database", "iam_policy",
}
STATEFUL = {"database", "volume", "bucket", "disk"}
TYPE_MAP = {
    "aws_vpc": "vpc", "aws_subnet": "subnet", "aws_security_group": "security_group",
    "aws_ebs_volume": "volume", "aws_s3_bucket": "bucket", "aws_db_instance": "database",
    "aws_iam_policy": "iam_policy", "aws_iam_role_policy": "iam_policy",
}
SECRET_KEY = re.compile(r"(password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)", re.I)
SECRET_VAL = re.compile(
    r"(?i)(aws_secret_access_key|password|api[_-]?key|secret[_-]?key)\s*[:=]\s*['\"][^'\"]{6,}['\"]"
)


def canon(rtype: str) -> str:
    return TYPE_MAP.get(rtype, rtype)


def finding(rule_id: str, stack: str, resource: str, message: str) -> dict:
    title, severity = RULES[rule_id]
    return {
        "rule_id": rule_id, "title": title, "severity": severity,
        "stack": stack, "resource": resource, "message": message,
    }


def private_cidr(cidr: str) -> bool:
    try:
        return bool(ipaddress.ip_network(cidr, strict=False).is_private)
    except ValueError:
        return False


def as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def sg_rules(resource: dict, key: str) -> list[dict]:
    out = []
    for rule in resource.get(key) or []:
        cidrs = as_list(rule.get("cidr_blocks") or rule.get("cidr") or [])
        port = int(rule.get("port") or rule.get("from_port") or 0)
        proto = str(rule.get("protocol") or "tcp")
        if not cidrs:
            out.append({"port": port, "cidr": "", "protocol": proto})
        for cidr in cidrs:
            out.append({"port": port, "cidr": str(cidr), "protocol": proto})
    return out


def star(value) -> bool:
    return value == "*" or (isinstance(value, list) and "*" in value)


def check_resource(stack: str, resource: dict) -> list[dict]:
    rtype = canon(str(resource.get("type") or "resource"))
    address = str(resource.get("address") or f"{rtype}.{resource.get('name') or 'unnamed'}")
    tags = resource.get("tags") or resource.get("tags_all") or {}
    findings = []
    if rtype in TAGGABLE:
        missing = [tag for tag in TAGS if not tags.get(tag)]
        if missing:
            findings.append(finding("CKV_IAC_002", stack, address, f"missing required tags: {', '.join(missing)}"))
    if rtype in {"vpc", "subnet"}:
        cidr = str(resource.get("cidr") or resource.get("cidr_block") or "")
        if cidr and not private_cidr(cidr):
            findings.append(finding("CKV_IAC_005", stack, address, f"CIDR {cidr} is not RFC1918"))
    if rtype == "security_group":
        for rule in sg_rules(resource, "ingress"):
            if rule["port"] == 22 and rule["cidr"] in WORLD:
                findings.append(finding("CKV_IAC_001", stack, address, f"SSH is open to {rule['cidr']}"))
            if rule["port"] == 6443 and rule["cidr"] in WORLD:
                findings.append(finding("CKV_IAC_006", stack, address, f"Kubernetes API is open to {rule['cidr']}"))
            if rule["port"] in DB_PORTS and rule["cidr"] in WORLD:
                findings.append(
                    finding("CKV_IAC_009", stack, address, f"database port {rule['port']} is open to {rule['cidr']}")
                )
        for direction, rules in (("ingress", sg_rules(resource, "ingress")), ("egress", sg_rules(resource, "egress"))):
            for rule in rules:
                world_open = rule["cidr"] in WORLD
                critical = rule["port"] in CRITICAL_PORTS or rule["port"] == 0 or rule["protocol"] in {"-1", "all"}
                if world_open and critical:
                    findings.append(
                        finding(
                            "CKV_IAC_013",
                            stack,
                            address,
                            f"wildcard {direction} on critical port {rule['port'] or 'all'}",
                        )
                    )
    encrypted = resource.get("encrypted")
    if encrypted is None:
        encrypted = resource.get("storage_encrypted")
    if rtype in {"volume", "bucket", "disk"} and encrypted is not True:
        findings.append(finding("CKV_IAC_003", stack, address, "encryption at rest is disabled"))
    if rtype == "database" and encrypted is False:
        findings.append(finding("CKV_IAC_003", stack, address, "encryption at rest is disabled"))
    privileged = resource.get("privileged") is True or resource.get("host_network") is True
    if rtype in {"deployment", "pod", "container"} and privileged:
        findings.append(finding("CKV_IAC_004", stack, address, "privileged or hostNetwork workloads are forbidden"))
    if rtype == "bucket":
        if str(resource.get("acl") or "private") in {"public-read", "public-read-write"}:
            findings.append(finding("CKV_IAC_007", stack, address, f"bucket ACL {resource.get('acl')} is public"))
        missing = [
            name
            for name, ok in (
                ("versioning", resource.get("versioning") is True),
                ("encryption", encrypted is True),
                ("logging", resource.get("logging") is True),
            )
            if not ok
        ]
        if missing:
            findings.append(finding("CKV_IAC_010", stack, address, f"bucket missing {', '.join(missing)}"))
    policy_blob = json.dumps([
        resource.get("policy"), resource.get("actions"), resource.get("Action"),
        resource.get("resources"), resource.get("Resource"),
    ])
    if rtype == "iam_policy" or "iam" in str(resource.get("type") or ""):
        wildcard = (
            '"Action": "*"' in policy_blob
            or '"Resource": "*"' in policy_blob
            or star(resource.get("actions") or resource.get("Action"))
            or star(resource.get("resources") or resource.get("Resource"))
        )
        if wildcard:
            findings.append(finding("CKV_IAC_008", stack, address, "IAM policy grants wildcard Action or Resource"))
    if resource.get("publicly_accessible") is True:
        findings.append(finding("CKV_IAC_009", stack, address, "database is publicly accessible"))
    env = str(resource.get("environment") or tags.get("environment") or "")
    if rtype in STATEFUL and env == "production" and resource.get("deletion_protection") is not True:
        findings.append(
            finding("CKV_IAC_012", stack, address, "production stateful resource lacks deletion protection")
        )
    findings.extend(check_secrets(stack, address, resource))
    return findings


def check_secrets(stack: str, address: str, values: dict) -> list[dict]:
    findings = []
    for key, value in values.items():
        if isinstance(value, dict):
            findings.extend(check_secrets(stack, address, value))
        elif (
            isinstance(value, str)
            and SECRET_KEY.search(str(key))
            and len(value) >= 6
            and not value.startswith("var.")
        ):
            findings.append(finding("CKV_IAC_011", stack, address, f"plaintext secret in attribute {key}"))
    return findings


def scan_tf(stack: str, filename: str, text: str) -> list[dict]:
    findings = []
    checks = [
        (r"privileged\s*=\s*true", "CKV_IAC_004", "Terraform sets privileged = true"),
        (r'acl\s*=\s*"public-read', "CKV_IAC_007", "Terraform sets a public bucket ACL"),
        (r"encrypted\s*=\s*false", "CKV_IAC_003", "Terraform disables encryption"),
        (r'(Action|actions)\s*=\s*"\*"', "CKV_IAC_008", "Terraform IAM policy uses a wildcard"),
        (r'(Resource|resources)\s*=\s*"\*"', "CKV_IAC_008", "Terraform IAM policy uses a wildcard"),
        (r"publicly_accessible\s*=\s*true", "CKV_IAC_009", "Terraform sets publicly_accessible = true"),
        (r"versioning\s*=\s*false", "CKV_IAC_010", "Terraform disables bucket versioning or logging"),
        (r"logging\s*=\s*false", "CKV_IAC_010", "Terraform disables bucket versioning or logging"),
    ]
    for pattern, rule_id, message in checks:
        if re.search(pattern, text):
            findings.append(finding(rule_id, stack, filename, message))
    world = "0.0.0.0/0" in text or "::/0" in text
    if world and re.search(r"(from_port|port)\s*=\s*22", text):
        findings.append(finding("CKV_IAC_001", stack, filename, "Terraform opens SSH to the world"))
    if world and re.search(r"(from_port|port)\s*=\s*6443", text):
        findings.append(finding("CKV_IAC_006", stack, filename, "Terraform opens the Kubernetes API to the world"))
    for port in sorted(DB_PORTS):
        if world and re.search(rf"(from_port|port)\s*=\s*{port}", text):
            findings.append(
                finding("CKV_IAC_009", stack, filename, f"Terraform opens database port {port} to the world")
            )
    if SECRET_VAL.search(text):
        findings.append(finding("CKV_IAC_011", stack, filename, "plaintext secret or credential found in IaC"))
    if re.search(r'environment\s*=\s*"production"', text) and re.search(r"deletion_protection\s*=\s*false", text):
        findings.append(finding("CKV_IAC_012", stack, filename, "Terraform disables deletion protection in production"))
    if world and re.search(r"(from_port|to_port|port)\s*=\s*0", text):
        findings.append(finding("CKV_IAC_013", stack, filename, "Terraform opens a wildcard port to the world"))
    return findings


def parse_scalar(raw: str):
    text = raw.strip()
    if text in {"true", "True"}:
        return True
    if text in {"false", "False"}:
        return False
    if text in {"null", "~", ""}:
        return None
    if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
        return text[1:-1]
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return text


def parse_yaml(text: str):
    lines = []
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        lines.append((indent, raw.strip()))

    def parse_block(index: int, indent: int):
        if index >= len(lines):
            return None, index
        if lines[index][1].startswith("- "):
            items = []
            while index < len(lines) and lines[index][0] == indent and lines[index][1].startswith("- "):
                item = lines[index][1][2:]
                index += 1
                if item.endswith(":") and (index >= len(lines) or lines[index][0] <= indent):
                    items.append({item[:-1]: None})
                elif ":" in item and not item.startswith("{"):
                    key, _, rest = item.partition(":")
                    node = {key.strip(): parse_scalar(rest) if rest.strip() else None}
                    if index < len(lines) and lines[index][0] > indent:
                        child, index = parse_block(index, lines[index][0])
                        if isinstance(child, dict):
                            node.update(child)
                        elif rest.strip() == "":
                            node[key.strip()] = child
                    items.append(node)
                elif index < len(lines) and lines[index][0] > indent:
                    child, index = parse_block(index, lines[index][0])
                    items.append(child)
                else:
                    items.append(parse_scalar(item))
            return items, index
        mapping = {}
        while index < len(lines) and lines[index][0] == indent and not lines[index][1].startswith("- "):
            key, _, rest = lines[index][1].partition(":")
            index += 1
            if rest.strip():
                mapping[key.strip()] = parse_scalar(rest)
            elif index < len(lines) and lines[index][0] > indent:
                child, index = parse_block(index, lines[index][0])
                mapping[key.strip()] = child
            else:
                mapping[key.strip()] = None
        return mapping, index

    if not lines:
        return {}
    value, _ = parse_block(0, lines[0][0])
    return value or {}


def looks_like_plan(doc: dict) -> bool:
    return any(key in doc for key in ("planned_values", "resource_changes", "format_version", "terraform_version"))


def plan_resources(plan: dict) -> list[dict]:
    resources = []
    root = ((plan.get("planned_values") or {}).get("root_module") or {})
    for resource in root.get("resources") or []:
        values = dict(resource.get("values") or {})
        values.update({"type": resource.get("type"), "name": resource.get("name"), "address": resource.get("address")})
        resources.append(values)
    if not resources:
        for change in plan.get("resource_changes") or []:
            after = dict((change.get("change") or {}).get("after") or {})
            after.update({"type": change.get("type"), "name": change.get("name"), "address": change.get("address")})
            resources.append(after)
    return resources


def check_plan(plan: dict, stack: str) -> list[dict]:
    findings = []
    for resource in plan_resources(plan):
        findings.extend(check_resource(stack, resource))
    if (plan.get("iac_deepagent") or {}).get("allow_destroy") is True:
        return findings
    for change in plan.get("resource_changes") or []:
        actions = list((change.get("change") or {}).get("actions") or [])
        if "delete" in actions:
            findings.append(
                finding(
                    "CKV_IAC_014",
                    stack,
                    str(change.get("address") or "unknown"),
                    f"plan contains destructive actions {actions}",
                )
            )
    if plan.get("resource_drift"):
        findings.append(finding("CKV_IAC_014", stack, "plan", "plan JSON reports resource drift"))
    return findings


def scan_path(target: Path) -> tuple[list[dict], list[str]]:
    findings, stacks = [], []
    if target.is_file():
        if target.suffix == ".json":
            plan = json.loads(target.read_text(encoding="utf-8"))
            return check_plan(plan, target.stem), [target.stem]
        if target.suffix == ".tf":
            return scan_tf(target.parent.name, target.name, target.read_text(encoding="utf-8")), [target.parent.name]
        if target.name == "stack.yaml":
            data = parse_yaml(target.read_text(encoding="utf-8"))
            stack = str((data or {}).get("name") or target.parent.name)
            found = []
            for resource in (data or {}).get("resources") or []:
                found.extend(check_resource(stack, resource))
            found.extend(check_secrets(stack, "stack.yaml", data or {}))
            return found, [stack]
        raise SystemExit(f"unsupported target: {target}")
    stack_dirs = [child for child in sorted(target.iterdir()) if child.is_dir() and (child / "stack.yaml").is_file()]
    search_roots = stack_dirs or [target]
    if stack_dirs:
        search_roots = [target, *stack_dirs]
    for root in search_roots:
        stack = root.name
        manifest = root / "stack.yaml"
        if manifest.is_file():
            data = parse_yaml(manifest.read_text(encoding="utf-8")) or {}
            stack = str(data.get("name") or root.name)
            stacks.append(stack)
            for resource in data.get("resources") or []:
                findings.extend(check_resource(stack, resource))
            findings.extend(check_secrets(stack, "stack.yaml", data))
        for tf_file in sorted(root.glob("*.tf")):
            findings.extend(scan_tf(stack, tf_file.name, tf_file.read_text(encoding="utf-8")))
        for json_file in sorted(root.glob("*.json")):
            try:
                doc = json.loads(json_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if isinstance(doc, dict) and looks_like_plan(doc):
                findings.extend(check_plan(doc, stack))
    if not stacks:
        stacks.append(target.name)
    return findings, stacks


def render(findings: list[dict], stacks: list[str], fmt: str) -> str:
    blocking = [item for item in findings if item["severity"] in FAIL_ON]
    payload = {
        "passed": not blocking,
        "findings": findings,
        "checked_rules": sorted(RULES),
        "stacks": stacks,
        "blocking": blocking,
    }
    if fmt == "json":
        return json.dumps(payload, indent=2)
    if fmt == "sarif":
        results = []
        for item in findings:
            results.append({
                "ruleId": item["rule_id"],
                "level": "error" if item["severity"] in FAIL_ON else "warning",
                "message": {"text": item["message"]},
                "locations": [{
                    "physicalLocation": {
                        "artifactLocation": {"uri": f"{item['stack']}/{item['resource']}"}
                    }
                }],
            })
        return json.dumps({
            "version": "2.1.0",
            "runs": [{
                "tool": {"driver": {
                    "name": "iac-guardrails",
                    "rules": [{"id": rid, "name": rid} for rid in sorted(RULES)],
                }},
                "results": results,
            }],
        }, indent=2)
    lines = [f"passed: {str(payload['passed']).lower()}", f"findings: {len(findings)}"]
    for item in findings:
        lines.append(
            f"{item['severity'].upper()} {item['rule_id']} {item['stack']}/{item['resource']}: {item['message']}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate IaC policy with the standard library only.")
    parser.add_argument("target", help="Directory, stack.yaml, .tf file, or terraform/tofu plan JSON")
    parser.add_argument("--format", choices=("text", "json", "sarif"), default="text")
    args = parser.parse_args(argv)
    findings, stacks = scan_path(Path(args.target))
    print(render(findings, stacks, args.format))
    return 0 if not any(item["severity"] in FAIL_ON for item in findings) else 2


if __name__ == "__main__":
    sys.exit(main())
