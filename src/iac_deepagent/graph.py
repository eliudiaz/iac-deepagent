"""LangGraph workflow for policy-gated, resumable IaC deployments."""

from __future__ import annotations

from typing import Any, Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from iac_deepagent.nodes.human_approval import human_approval_node
from iac_deepagent.nodes.plan import plan_node
from iac_deepagent.nodes.policy_review import policy_review_node
from iac_deepagent.nodes.rollback import rollback_node
from iac_deepagent.nodes.staged_apply import staged_apply_node
from iac_deepagent.nodes.verify import verify_node
from iac_deepagent.state import GraphState


def route_after_policy(state: GraphState) -> Literal["human_approval", "__end__"]:
    if (state.get("policy_result") or {}).get("passed"):
        return "human_approval"
    return END


def route_after_approval(state: GraphState) -> Literal["staged_apply", "__end__"]:
    if (state.get("approval") or {}).get("approved"):
        return "staged_apply"
    return END


def route_after_verify(state: GraphState) -> Literal["rollback", "__end__"]:
    if (state.get("verify_results") or {}).get("passed"):
        return END
    return "rollback"


def build_graph(checkpointer: BaseCheckpointSaver[Any] | None = None):
    """Compile the deployment graph.

    Flow:
        plan -> policy_review -> human_approval -> staged_apply -> verify
        verify failure routes to rollback.
    """
    builder = StateGraph(GraphState)
    builder.add_node("plan", plan_node)
    builder.add_node("policy_review", policy_review_node)
    builder.add_node("human_approval", human_approval_node)
    builder.add_node("staged_apply", staged_apply_node)
    builder.add_node("verify", verify_node)
    builder.add_node("rollback", rollback_node)

    builder.add_edge(START, "plan")
    builder.add_edge("plan", "policy_review")
    builder.add_conditional_edges(
        "policy_review",
        route_after_policy,
        {"human_approval": "human_approval", END: END},
    )
    builder.add_conditional_edges(
        "human_approval",
        route_after_approval,
        {"staged_apply": "staged_apply", END: END},
    )
    builder.add_edge("staged_apply", "verify")
    builder.add_conditional_edges(
        "verify",
        route_after_verify,
        {"rollback": "rollback", END: END},
    )
    builder.add_edge("rollback", END)
    return builder.compile(checkpointer=checkpointer)
