"""Verify node: check each applied stack and optional failure injection."""

from __future__ import annotations

from iac_deepagent.nodes.context import (
    agents_for,
    catalog_for,
    history_with,
    registry_for,
    upstream_outputs,
)
from iac_deepagent.state import GraphState
from iac_deepagent.telemetry import traced_span


def verify_node(state: GraphState) -> GraphState:
    with traced_span("iac.graph.verify", run_id=state["run_id"]):
        registry = registry_for(state)
        agents = agents_for(state)
        apply_results = dict(state.get("apply_results") or {})
        order = list((state.get("plan") or {}).get("order") or registry.ordered_names())
        results: dict[str, dict] = {}
        errors: list[str] = []

        for stack_name in order:
            manifest = registry.get(stack_name)
            upstream = upstream_outputs(apply_results, manifest.depends_on)
            result = agents[stack_name].verify(apply_results.get(stack_name) or {}, upstream)
            if state.get("fail_verify") == stack_name:
                result = {
                    **result,
                    "passed": False,
                    "errors": [*list(result.get("errors") or []), f"injected verify failure for {stack_name}"],
                }
            results[stack_name] = result
            if not result.get("passed"):
                errors.extend(result.get("errors") or [f"{stack_name} failed verification"])

        passed = not errors
        status = "verified" if passed else "failed"
        catalog_for(state).update_run(
            state["run_id"],
            status="succeeded" if passed else "failed",
            payload={"verify_passed": passed, "errors": errors},
        )
        update: GraphState = {
            "verify_results": {"passed": passed, "stacks": results, "errors": errors},
            "status": "succeeded" if passed else status,
            "history": history_with(state, "verify"),
        }
        if not passed:
            update["error"] = "; ".join(errors)
        return update
