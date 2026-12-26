"""Optional Terraform/OpenTofu runner for local providers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from iac_deepagent.exceptions import StackExecutionError
from iac_deepagent.stacks.registry import StackManifest
from iac_deepagent.telemetry import traced_span


def detect_iac_binary() -> str | None:
    for candidate in ("tofu", "terraform"):
        if shutil.which(candidate):
            return candidate
    return None


class TerraformRunner:
    """Run Terraform or OpenTofu against the sample local-provider stacks."""

    def __init__(self, run_dir: Path, *, dry_run: bool = False, binary: str | None = None) -> None:
        self.run_dir = Path(run_dir)
        self.dry_run = dry_run
        self.binary = binary or detect_iac_binary()
        if not self.binary:
            raise StackExecutionError("terraform/tofu was not found on PATH; use --runner simulate")
        self.work_dir = self.run_dir / "terraform"
        self.work_dir.mkdir(parents=True, exist_ok=True)

    def _stack_work(self, stack: str) -> Path:
        path = self.work_dir / stack
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _env(self, stack: str) -> dict[str, str]:
        env = os.environ.copy()
        env["TF_IN_AUTOMATION"] = "1"
        env["TF_DATA_DIR"] = str(self._stack_work(stack) / ".terraform")
        return env

    def _run(self, stack: str, args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        command = [self.binary, *args]
        completed = subprocess.run(
            command,
            cwd=cwd,
            env=self._env(stack),
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            raise StackExecutionError(f"{' '.join(command)} failed for {stack}: {completed.stderr or completed.stdout}")
        return completed

    def _vars(self, upstream: dict[str, Any]) -> list[str]:
        args: list[str] = []
        network = upstream.get("network") or {}
        cluster = upstream.get("cluster") or {}
        if "vpc_id" in network:
            args.extend(["-var", f"vpc_id={network['vpc_id']}"])
        if "cluster_endpoint" in cluster:
            args.extend(["-var", f"cluster_endpoint={cluster['cluster_endpoint']}"])
        return args

    def plan(self, manifest: StackManifest, upstream: dict[str, Any]) -> dict[str, Any]:
        with traced_span("iac.stack.plan", stack=manifest.name, runner="terraform"):
            self._run(manifest.name, ["init", "-input=false", "-no-color"], manifest.path)
            plan_file = self._stack_work(manifest.name) / "plan.tfplan"
            self._run(
                manifest.name,
                ["plan", "-input=false", "-no-color", f"-out={plan_file}", *self._vars(upstream)],
                manifest.path,
            )
            return {
                "stack": manifest.name,
                "depends_on": list(manifest.depends_on),
                "upstream": upstream,
                "actions": [{"address": manifest.name, "action": "plan"}],
                "outputs": dict(manifest.outputs),
                "dry_run": self.dry_run,
                "plan_file": str(plan_file),
            }

    def apply(self, manifest: StackManifest, plan: dict[str, Any], upstream: dict[str, Any]) -> dict[str, Any]:
        with traced_span("iac.stack.apply", stack=manifest.name, runner="terraform"):
            if self.dry_run:
                return {
                    "stack": manifest.name,
                    "status": "planned",
                    "dry_run": True,
                    "outputs": dict(manifest.outputs),
                    "upstream": upstream,
                }
            plan_file = plan.get("plan_file")
            args = ["apply", "-input=false", "-no-color", "-auto-approve"]
            if plan_file:
                args.append(str(plan_file))
            else:
                args.extend(self._vars(upstream))
            self._run(manifest.name, args, manifest.path)
            outputs = self._read_outputs(manifest)
            result = {
                "stack": manifest.name,
                "status": "applied",
                "dry_run": False,
                "outputs": outputs or dict(manifest.outputs),
                "upstream": upstream,
            }
            state_path = self.run_dir / "state"
            state_path.mkdir(parents=True, exist_ok=True)
            (state_path / f"{manifest.name}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            return result

    def verify(self, manifest: StackManifest, apply_result: dict[str, Any], upstream: dict[str, Any]) -> dict[str, Any]:
        with traced_span("iac.stack.verify", stack=manifest.name, runner="terraform"):
            errors: list[str] = []
            if not self.dry_run:
                try:
                    self._run(manifest.name, ["validate", "-no-color"], manifest.path)
                except StackExecutionError as exc:
                    errors.append(str(exc))
            for dep in manifest.depends_on:
                if dep not in upstream:
                    errors.append(f"{manifest.name} missing upstream outputs from {dep}")
            return {
                "stack": manifest.name,
                "passed": not errors,
                "errors": errors,
                "outputs": (apply_result or {}).get("outputs") or {},
            }

    def read_state(self, stack: str) -> dict[str, Any] | None:
        path = self.run_dir / "state" / f"{stack}.json"
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def destroy(self, manifest: StackManifest) -> dict[str, Any]:
        with traced_span("iac.stack.rollback", stack=manifest.name, runner="terraform"):
            if not self.dry_run:
                self._run(
                    manifest.name,
                    ["destroy", "-input=false", "-no-color", "-auto-approve"],
                    manifest.path,
                )
            state_file = self.run_dir / "state" / f"{manifest.name}.json"
            if state_file.is_file():
                state_file.unlink()
            return {"stack": manifest.name, "destroyed": True, "dry_run": self.dry_run}

    def _read_outputs(self, manifest: StackManifest) -> dict[str, Any]:
        completed = self._run(manifest.name, ["output", "-json", "-no-color"], manifest.path)
        raw = json.loads(completed.stdout or "{}")
        return {key: value.get("value") for key, value in raw.items()}
