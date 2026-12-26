"""Select the simulation or Terraform runner."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from iac_deepagent.stacks.registry import StackManifest
from iac_deepagent.stacks.simulator import SimulationRunner
from iac_deepagent.stacks.terraform import TerraformRunner


class StackRunner(Protocol):
    dry_run: bool

    def plan(self, manifest: StackManifest, upstream: dict) -> dict: ...
    def apply(self, manifest: StackManifest, plan: dict, upstream: dict) -> dict: ...
    def verify(self, manifest: StackManifest, apply_result: dict, upstream: dict) -> dict: ...
    def destroy(self, manifest: StackManifest) -> dict: ...
    def read_state(self, stack: str) -> dict | None: ...


def build_runner(kind: str, run_dir: Path, *, dry_run: bool) -> SimulationRunner | TerraformRunner:
    if kind == "terraform":
        return TerraformRunner(run_dir, dry_run=dry_run)
    return SimulationRunner(run_dir, dry_run=dry_run)
