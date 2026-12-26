"""Local simulation runner that never talks to a cloud API."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from iac_deepagent.exceptions import StackExecutionError
from iac_deepagent.stacks.registry import StackManifest
from iac_deepagent.telemetry import traced_span


class SimulationRunner:
    """Apply, verify, and destroy stacks as JSON state on disk."""

    def __init__(self, run_dir: Path, *, dry_run: bool = False) -> None:
        self.run_dir = Path(run_dir)
        self.dry_run = dry_run
        self.state_dir = self.run_dir / "state"
        self.plan_dir = self.run_dir / "plans"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.plan_dir.mkdir(parents=True, exist_ok=True)

    def state_path(self, stack: str) -> Path:
        return self.state_dir / f"{stack}.json"

    def read_state(self, stack: str) -> dict[str, Any] | None:
        path = self.state_path(stack)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def plan(self, manifest: StackManifest, upstream: dict[str, Any]) -> dict[str, Any]:
        with traced_span("iac.stack.plan", stack=manifest.name, dry_run=self.dry_run):
            actions = []
            current = self.read_state(manifest.name)
            for resource in manifest.resources:
                address = f"{resource.get('type', 'resource')}.{resource.get('name', 'unnamed')}"
                action = "create" if current is None else "noop"
                actions.append({"address": address, "action": action, "resource": resource})
            plan = {
                "stack": manifest.name,
                "depends_on": list(manifest.depends_on),
                "upstream": upstream,
                "actions": actions,
                "outputs": dict(manifest.outputs),
                "dry_run": self.dry_run,
            }
            plan_path = self.plan_dir / f"{manifest.name}.json"
            plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
            return plan

    def apply(self, manifest: StackManifest, plan: dict[str, Any], upstream: dict[str, Any]) -> dict[str, Any]:
        with traced_span("iac.stack.apply", stack=manifest.name, dry_run=self.dry_run):
            existing = self.read_state(manifest.name)
            if existing and existing.get("status") == "applied":
                return existing
            result = {
                "stack": manifest.name,
                "status": "planned" if self.dry_run else "applied",
                "dry_run": self.dry_run,
                "resources": [action["resource"] for action in plan.get("actions", [])],
                "outputs": self._resolve_outputs(manifest, upstream),
                "upstream": upstream,
            }
            if not self.dry_run:
                self.state_path(manifest.name).write_text(json.dumps(result, indent=2), encoding="utf-8")
            return result

    def verify(self, manifest: StackManifest, apply_result: dict[str, Any], upstream: dict[str, Any]) -> dict[str, Any]:
        with traced_span("iac.stack.verify", stack=manifest.name, dry_run=self.dry_run):
            errors: list[str] = []
            if not self.dry_run:
                state = self.read_state(manifest.name)
                if state is None:
                    errors.append(f"{manifest.name} has no applied state")
                elif state.get("status") != "applied":
                    errors.append(f"{manifest.name} state is {state.get('status')}")
            expected_outputs = set(manifest.outputs)
            actual_outputs = set((apply_result or {}).get("outputs") or {})
            missing = expected_outputs - actual_outputs
            if missing:
                errors.append(f"{manifest.name} missing outputs: {sorted(missing)}")
            for dep in manifest.depends_on:
                if dep not in upstream:
                    errors.append(f"{manifest.name} missing upstream outputs from {dep}")
            return {
                "stack": manifest.name,
                "passed": not errors,
                "errors": errors,
                "outputs": (apply_result or {}).get("outputs") or {},
            }

    def destroy(self, manifest: StackManifest) -> dict[str, Any]:
        with traced_span("iac.stack.rollback", stack=manifest.name, dry_run=self.dry_run):
            path = self.state_path(manifest.name)
            existed = path.is_file()
            if existed and not self.dry_run:
                path.unlink()
            return {
                "stack": manifest.name,
                "destroyed": existed or self.dry_run,
                "dry_run": self.dry_run,
            }

    def _resolve_outputs(self, manifest: StackManifest, upstream: dict[str, Any]) -> dict[str, Any]:
        outputs = dict(manifest.outputs)
        if manifest.name == "cluster":
            network = upstream.get("network") or {}
            if "vpc_id" in network:
                outputs["vpc_id"] = network["vpc_id"]
        if manifest.name == "app":
            cluster = upstream.get("cluster") or {}
            if "cluster_endpoint" in cluster:
                outputs["cluster_endpoint"] = cluster["cluster_endpoint"]
        if not outputs:
            raise StackExecutionError(f"stack {manifest.name} produced no outputs")
        return outputs
