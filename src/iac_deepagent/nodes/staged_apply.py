"""Staged apply node: apply stacks in dependency order with an idempotent ledger."""

from __future__ import annotations

from iac_deepagent.exceptions import SimulatedCrash
from iac_deepagent.nodes.context import (
    agents_for,
    catalog_for,
    history_with,
    registry_for,
    upstream_outputs,
)
from iac_deepagent.state import GraphState
from iac_deepagent.telemetry import traced_span


def staged_apply_node(state: GraphState) -> GraphState:
    with traced_span("iac.graph.staged_apply", run_id=state["run_id"]):
        catalog = catalog_for(state)
        registry = registry_for(state)
        agents = agents_for(state)
        plan = state.get("plan") or {}
        order = list(plan.get("order") or registry.ordered_names())
        apply_results: dict[str, dict] = dict(state.get("apply_results") or {})
        applied = list(catalog.applied_stacks(state["run_id"]))

        catalog.update_run(state["run_id"], status="applying")

        for stack_name in order:
            if stack_name in applied:
                cached = catalog.applied_result(state["run_id"], stack_name)
                if cached is not None:
                    apply_results[stack_name] = cached
                continue

            stage = next(
                (item for item in plan.get("stages") or [] if item.get("stack") == stack_name),
                None,
            )
            stack_plan = (stage or {}).get("plan") or {"stack": stack_name}
            manifest = registry.get(stack_name)
            upstream = upstream_outputs(apply_results, manifest.depends_on)
            result = agents[stack_name].apply(stack_plan, upstream)
            apply_results[stack_name] = result
            catalog.mark_applied(state["run_id"], stack_name, result)
            applied.append(stack_name)

            run = catalog.get_run(state["run_id"])
            if state.get("crash_after") == stack_name and run is not None and run["crash_armed"]:
                catalog.update_run(
                    state["run_id"],
                    status="crashed",
                    crash_armed=False,
                    payload={"applied_stacks": applied, "crash_after": stack_name},
                )
                raise SimulatedCrash(f"simulated crash after applying stack '{stack_name}'")

        catalog.update_run(
            state["run_id"],
            status="applied",
            payload={"applied_stacks": applied},
        )
        return {
            "apply_results": apply_results,
            "applied_stacks": applied,
            "status": "applied",
            "history": history_with(state, "staged_apply"),
            "error": None,
        }
