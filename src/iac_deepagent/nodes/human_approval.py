"""Human approval node that interrupts until an operator resumes the run."""

from __future__ import annotations

from typing import Any

from langgraph.types import interrupt
from pydantic import BaseModel, Field

from iac_deepagent.nodes.context import catalog_for, history_with
from iac_deepagent.state import GraphState
from iac_deepagent.telemetry import traced_span


class ApprovalDecision(BaseModel):
    approved: bool
    comment: str | None = Field(default=None)
    actor: str | None = Field(default="operator")


def human_approval_node(state: GraphState) -> GraphState:
    with traced_span("iac.graph.human_approval", run_id=state["run_id"]):
        if state.get("auto_approve"):
            decision = {
                "approved": True,
                "comment": "auto-approved",
                "actor": "auto",
            }
        else:
            catalog_for(state).update_run(
                state["run_id"],
                status="awaiting_approval",
                payload={
                    "plan_summary": (state.get("plan") or {}).get("summary"),
                    "policy_passed": (state.get("policy_result") or {}).get("passed"),
                },
            )
            raw = interrupt(
                {
                    "type": "human_approval",
                    "run_id": state["run_id"],
                    "summary": (state.get("plan") or {}).get("summary"),
                    "order": (state.get("plan") or {}).get("order"),
                    "policy": state.get("policy_result"),
                    "instructions": (f"Resume with: iac-deepagent resume {state['run_id']} --approve|--reject"),
                },
                response_schema=ApprovalDecision,
            )
            decision = _normalize_decision(raw)

        approved = bool(decision.get("approved"))
        status = "applying" if approved else "rejected"
        catalog_for(state).update_run(
            state["run_id"],
            status=status,
            payload={"approval": decision},
        )
        update: GraphState = {
            "approval": decision,
            "status": status,
            "history": history_with(state, "human_approval"),
        }
        if not approved:
            update["error"] = "human approval rejected the deployment"
        return update


def _normalize_decision(raw: Any) -> dict[str, Any]:
    if isinstance(raw, ApprovalDecision):
        return raw.model_dump()
    if isinstance(raw, bool):
        return {"approved": raw, "comment": None, "actor": "operator"}
    if isinstance(raw, str):
        approved = raw.strip().lower() in {"approve", "approved", "yes", "y", "true"}
        return {"approved": approved, "comment": raw, "actor": "operator"}
    if isinstance(raw, dict):
        if "approved" in raw:
            return {
                "approved": bool(raw["approved"]),
                "comment": raw.get("comment"),
                "actor": raw.get("actor") or "operator",
            }
        if "decision" in raw:
            return _normalize_decision(raw["decision"])
    raise ValueError(f"unsupported approval payload: {raw!r}")
