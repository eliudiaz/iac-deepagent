"""Shared LangGraph state for a deployment run."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

RunStatus = Literal[
    "created",
    "planning",
    "planned",
    "policy_review",
    "policy_blocked",
    "awaiting_approval",
    "rejected",
    "applying",
    "applied",
    "verifying",
    "verified",
    "rolling_back",
    "rolled_back",
    "crashed",
    "failed",
    "succeeded",
]


class GraphState(TypedDict, total=False):
    """Checkpointed state passed between graph nodes."""

    run_id: str
    environment: str
    dry_run: bool
    auto_approve: bool
    runner: str
    stacks_dir: str
    work_dir: str
    policies_path: str
    fail_verify: str | None
    crash_after: str | None
    plan: dict[str, Any]
    policy_result: dict[str, Any]
    approval: dict[str, Any] | None
    apply_results: dict[str, Any]
    applied_stacks: list[str]
    verify_results: dict[str, Any]
    rollback_results: dict[str, Any] | None
    status: str
    error: str | None
    history: list[str]
