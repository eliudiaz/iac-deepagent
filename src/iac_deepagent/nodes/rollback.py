"""Rollback node: destroy applied stacks in reverse dependency order."""

from __future__ import annotations

from iac_deepagent.nodes.context import agents_for, catalog_for, history_with
from iac_deepagent.state import GraphState
from iac_deepagent.telemetry import traced_span


def rollback_node(state: GraphState) -> GraphState:
    with traced_span("iac.graph.rollback", run_id=state["run_id"]):
        catalog = catalog_for(state)
        agents = agents_for(state)
        applied = list(state.get("applied_stacks") or catalog.applied_stacks(state["run_id"]))
        results: dict[str, dict] = {}
        catalog.update_run(state["run_id"], status="rolling_back")

        for stack_name in reversed(applied):
            results[stack_name] = agents[stack_name].rollback()
            catalog.clear_stack(state["run_id"], stack_name)

        catalog.update_run(
            state["run_id"],
            status="rolled_back",
            payload={"rolled_back": list(reversed(applied)), "reason": state.get("error")},
        )
        return {
            "rollback_results": {
                "stacks": results,
                "order": list(reversed(applied)),
            },
            "applied_stacks": [],
            "status": "rolled_back",
            "history": history_with(state, "rollback"),
        }
