"""Helpers shared by graph nodes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from iac_deepagent.agents.stack_agent import StackAgent
from iac_deepagent.stacks.registry import StackRegistry
from iac_deepagent.stacks.runner import build_runner
from iac_deepagent.state import GraphState
from iac_deepagent.store import RunCatalog


def history_with(state: GraphState, step: str) -> list[str]:
    return [*list(state.get("history") or []), step]


def run_dir_for(state: GraphState) -> Path:
    return Path(state["work_dir"]) / "runs" / state["run_id"]


def catalog_for(state: GraphState) -> RunCatalog:
    return RunCatalog(Path(state["work_dir"]) / "runs.sqlite")


def registry_for(state: GraphState) -> StackRegistry:
    return StackRegistry(Path(state["stacks_dir"]))


def runner_for(state: GraphState):
    return build_runner(state.get("runner") or "simulate", run_dir_for(state), dry_run=bool(state.get("dry_run")))


def agents_for(state: GraphState) -> dict[str, StackAgent]:
    registry = registry_for(state)
    runner = runner_for(state)
    return {manifest.name: StackAgent(manifest, runner) for manifest in registry.all()}


def upstream_outputs(apply_results: dict[str, Any], depends_on: list[str]) -> dict[str, Any]:
    upstream: dict[str, Any] = {}
    for dep in depends_on:
        result = apply_results.get(dep) or {}
        upstream[dep] = result.get("outputs") or {}
    return upstream
