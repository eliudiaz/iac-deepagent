"""Plan node: run the deep planner and persist the staged plan."""

from __future__ import annotations

from iac_deepagent.agents.planner import DeepPlanner
from iac_deepagent.nodes.context import catalog_for, history_with, registry_for, runner_for
from iac_deepagent.state import GraphState
from iac_deepagent.telemetry import traced_span


def plan_node(state: GraphState) -> GraphState:
    with traced_span("iac.graph.plan", run_id=state["run_id"]):
        planner = DeepPlanner(registry_for(state), runner_for(state))
        plan = planner.plan(
            environment=state.get("environment") or "demo",
            dry_run=bool(state.get("dry_run")),
        )
        catalog_for(state).update_run(
            state["run_id"],
            status="planned",
            payload={"plan_summary": plan["summary"], "order": plan["order"]},
        )
        return {
            "plan": plan,
            "status": "planned",
            "history": history_with(state, "plan"),
            "error": None,
        }
