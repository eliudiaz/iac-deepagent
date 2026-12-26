from iac_deepagent.runtime import DeepAgentRuntime


def test_happy_path_graph_transitions(runtime: DeepAgentRuntime) -> None:
    outcome = runtime.start(auto_approve=True, dry_run=True)
    assert outcome.status == "succeeded"
    assert outcome.state["history"] == [
        "plan",
        "policy_review",
        "human_approval",
        "staged_apply",
        "verify",
    ]
    assert outcome.state["plan"]["order"] == ["network", "cluster", "app"]
    assert outcome.state["verify_results"]["passed"] is True


def test_reject_approval_skips_apply(runtime: DeepAgentRuntime) -> None:
    started = runtime.start(auto_approve=False, dry_run=True)
    assert started.interrupted
    rejected = runtime.resume(started.run_id, approved=False, comment="too risky")
    assert rejected.status == "rejected"
    assert rejected.state["history"] == ["plan", "policy_review", "human_approval"]
    assert not rejected.state.get("apply_results")
