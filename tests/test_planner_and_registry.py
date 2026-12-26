from pathlib import Path

from iac_deepagent.agents.planner import DeepPlanner
from iac_deepagent.stacks.registry import StackRegistry
from iac_deepagent.stacks.simulator import SimulationRunner


def test_stack_dependency_order(repo_root: Path) -> None:
    registry = StackRegistry(repo_root / "stacks")
    assert registry.ordered_names() == ["network", "cluster", "app"]


def test_planner_assigns_subagents_and_stages(repo_root: Path, tmp_path: Path) -> None:
    registry = StackRegistry(repo_root / "stacks")
    runner = SimulationRunner(tmp_path / "run", dry_run=True)
    plan = DeepPlanner(registry, runner).plan(environment="demo", dry_run=True)
    assert plan["order"] == ["network", "cluster", "app"]
    assert [stage["subagent"] for stage in plan["stages"]] == [
        "stack-agent:network",
        "stack-agent:cluster",
        "stack-agent:app",
    ]
    assert plan["stages"][1]["depends_on"] == ["network"]
    assert plan["stages"][2]["depends_on"] == ["cluster"]
    assert plan["reasoning"]
