"""Policy review node: block the run before a human is asked to approve."""

from __future__ import annotations

from pathlib import Path

from iac_deepagent.nodes.context import catalog_for, history_with, registry_for
from iac_deepagent.policy.engine import PolicyEngine
from iac_deepagent.state import GraphState
from iac_deepagent.telemetry import traced_span


def policy_review_node(state: GraphState) -> GraphState:
    with traced_span("iac.graph.policy_review", run_id=state["run_id"]):
        engine = PolicyEngine(Path(state["policies_path"]))
        result = engine.review(registry_for(state))
        status = "policy_review" if result.passed else "policy_blocked"
        catalog_for(state).update_run(
            state["run_id"],
            status=status,
            payload={
                "plan_summary": (state.get("plan") or {}).get("summary"),
                "policy_passed": result.passed,
                "finding_count": len(result.findings),
            },
        )
        update: GraphState = {
            "policy_result": result.as_dict(),
            "status": status,
            "history": history_with(state, "policy_review"),
        }
        if not result.passed:
            update["error"] = "policy review blocked the deployment"
        return update
