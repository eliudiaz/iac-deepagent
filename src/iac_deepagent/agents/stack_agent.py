"""Subagent responsible for one Terraform/OpenTofu stack."""

from __future__ import annotations

from typing import Any

from iac_deepagent.stacks.registry import StackManifest
from iac_deepagent.stacks.runner import StackRunner
from iac_deepagent.telemetry import traced_span


class StackAgent:
    """Plan, apply, verify, and roll back a single stack."""

    def __init__(self, manifest: StackManifest, runner: StackRunner) -> None:
        self.manifest = manifest
        self.runner = runner

    def plan(self, upstream: dict[str, Any]) -> dict[str, Any]:
        with traced_span("iac.subagent.plan", stack=self.manifest.name):
            plan = self.runner.plan(self.manifest, upstream)
            risks = self._risks()
            return {
                "stack": self.manifest.name,
                "description": self.manifest.description,
                "depends_on": list(self.manifest.depends_on),
                "actions": plan.get("actions") or [],
                "outputs": plan.get("outputs") or dict(self.manifest.outputs),
                "risks": risks,
                "rollback": f"destroy {self.manifest.name} and restore upstream dependencies",
                "runner_plan": plan,
            }

    def apply(self, plan: dict[str, Any], upstream: dict[str, Any]) -> dict[str, Any]:
        with traced_span("iac.subagent.apply", stack=self.manifest.name):
            runner_plan = plan.get("runner_plan") or plan
            return self.runner.apply(self.manifest, runner_plan, upstream)

    def verify(self, apply_result: dict[str, Any], upstream: dict[str, Any]) -> dict[str, Any]:
        with traced_span("iac.subagent.verify", stack=self.manifest.name):
            return self.runner.verify(self.manifest, apply_result, upstream)

    def rollback(self) -> dict[str, Any]:
        with traced_span("iac.subagent.rollback", stack=self.manifest.name):
            return self.runner.destroy(self.manifest)

    def _risks(self) -> list[str]:
        risks = []
        if self.manifest.depends_on:
            risks.append(f"{self.manifest.name} requires healthy outputs from {', '.join(self.manifest.depends_on)}")
        if any(resource.get("type") == "cluster" for resource in self.manifest.resources):
            risks.append("cluster replacement is disruptive; apply only after network verification")
        if any(resource.get("type") == "deployment" for resource in self.manifest.resources):
            risks.append("application rollout depends on cluster API availability")
        return risks
