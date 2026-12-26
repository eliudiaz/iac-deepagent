"""Deep planner that decomposes a multi-stack deployment."""

from __future__ import annotations

from typing import Any

from iac_deepagent.agents.stack_agent import StackAgent
from iac_deepagent.stacks.registry import StackRegistry
from iac_deepagent.stacks.runner import StackRunner
from iac_deepagent.telemetry import traced_span


class DeepPlanner:
    """Inspect stacks, assign a subagent per stack, and synthesize a staged plan.

    The default planner is deterministic so the demo runs with zero model
    credentials. Each stack is planned by its own subagent; the parent agent
    then orders those plans by the dependency graph.
    """

    def __init__(self, registry: StackRegistry, runner: StackRunner) -> None:
        self.registry = registry
        self.runner = runner

    def plan(self, *, environment: str, dry_run: bool) -> dict[str, Any]:
        with traced_span("iac.planner.plan", environment=environment, dry_run=dry_run):
            order = self.registry.ordered_names()
            stages: list[dict[str, Any]] = []
            planned_outputs: dict[str, Any] = {}
            reasoning = [
                "Discover stacks and build a dependency DAG.",
                f"Topological order: {' -> '.join(order)}.",
                "Assign one subagent per stack to produce actions, risks, and rollback notes.",
            ]
            for index, name in enumerate(order, start=1):
                manifest = self.registry.get(name)
                agent = StackAgent(manifest, self.runner)
                upstream = {dep: planned_outputs[dep] for dep in manifest.depends_on}
                stack_plan = agent.plan(upstream)
                planned_outputs[name] = stack_plan["outputs"]
                stages.append(
                    {
                        "stage": index,
                        "stack": name,
                        "subagent": f"stack-agent:{name}",
                        "depends_on": list(manifest.depends_on),
                        "plan": stack_plan,
                    }
                )
                reasoning.append(f"Stage {index}: {name} subagent planned {len(stack_plan['actions'])} actions.")
            return {
                "environment": environment,
                "dry_run": dry_run,
                "order": order,
                "stages": stages,
                "reasoning": reasoning,
                "summary": (
                    f"{len(order)} stacks will be applied in order {', '.join(order)} "
                    f"using the {type(self.runner).__name__} runner."
                ),
            }
