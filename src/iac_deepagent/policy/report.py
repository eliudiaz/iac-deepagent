"""Serialize policy results as text, JSON, or SARIF 2.1.0."""

from __future__ import annotations

import json
from typing import Any

from iac_deepagent.policy.engine import PolicyResult

SARIF_LEVEL = {
    "critical": "error",
    "high": "error",
    "medium": "warning",
    "low": "note",
}


def render_text(result: PolicyResult) -> str:
    lines = [
        f"passed: {str(result.passed).lower()}",
        f"findings: {len(result.findings)}",
        f"rules: {', '.join(result.checked_rules)}",
    ]
    for finding in result.findings:
        lines.append(
            f"{finding.severity.upper()} {finding.rule_id} {finding.stack}/{finding.resource}: {finding.message}"
        )
    return "\n".join(lines)


def render_json(result: PolicyResult) -> str:
    return json.dumps(result.as_dict(), indent=2)


def render_sarif(result: PolicyResult, *, tool_name: str = "iac-deepagent") -> str:
    rules = [
        {
            "id": rule_id,
            "name": rule_id,
            "shortDescription": {"text": rule_id},
        }
        for rule_id in result.checked_rules
    ]
    results = []
    for finding in result.findings:
        results.append(
            {
                "ruleId": finding.rule_id,
                "level": SARIF_LEVEL.get(finding.severity, "warning"),
                "message": {"text": finding.message},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": f"{finding.stack}/{finding.resource}"}
                        }
                    }
                ],
                "properties": {
                    "severity": finding.severity,
                    "stack": finding.stack,
                    "resource": finding.resource,
                    "title": finding.title,
                },
            }
        )
    document: dict[str, Any] = {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {"driver": {"name": tool_name, "rules": rules}},
                "results": results,
                "invocations": [{"executionSuccessful": True}],
            }
        ],
    }
    return json.dumps(document, indent=2)


def render(result: PolicyResult, fmt: str) -> str:
    if fmt == "json":
        return render_json(result)
    if fmt == "sarif":
        return render_sarif(result)
    if fmt == "text":
        return render_text(result)
    raise ValueError(f"unsupported format: {fmt}")
