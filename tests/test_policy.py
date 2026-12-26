from pathlib import Path

from iac_deepagent.policy.engine import PolicyEngine
from iac_deepagent.runtime import DeepAgentRuntime
from iac_deepagent.stacks.registry import StackRegistry


def test_policy_passes_default_and_passing_fixture(repo_root: Path) -> None:
    engine = PolicyEngine(repo_root / "policies" / "rules.yaml")
    default_result = engine.review(StackRegistry(repo_root / "stacks"))
    passing_result = engine.review(StackRegistry(repo_root / "fixtures" / "passing"))
    assert default_result.passed
    assert passing_result.passed
    assert "CKV_IAC_001" in default_result.checked_rules


def test_policy_blocks_failing_fixture(repo_root: Path) -> None:
    engine = PolicyEngine(repo_root / "policies" / "rules.yaml")
    result = engine.review(StackRegistry(repo_root / "fixtures" / "failing"))
    rule_ids = {finding.rule_id for finding in result.findings}
    assert result.passed is False
    assert "CKV_IAC_001" in rule_ids
    assert "CKV_IAC_002" in rule_ids
    assert "CKV_IAC_003" in rule_ids
    assert "CKV_IAC_004" in rule_ids
    assert "CKV_IAC_005" in rule_ids
    assert "CKV_IAC_006" in rule_ids
    assert "CKV_IAC_007" in rule_ids


def test_graph_stops_on_policy_failure(runtime: DeepAgentRuntime, repo_root: Path) -> None:
    runtime.settings.stacks_dir = repo_root / "fixtures" / "failing"
    runtime.settings.policy_fixture = "failing"
    outcome = runtime.start(auto_approve=True, dry_run=True)
    assert outcome.status == "policy_blocked"
    assert outcome.state["history"] == ["plan", "policy_review"]
    assert outcome.state["policy_result"]["passed"] is False
    assert "human_approval" not in outcome.state["history"]
