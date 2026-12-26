from pathlib import Path

from typer.testing import CliRunner

from iac_deepagent.cli import app
from iac_deepagent.policy.engine import PolicyEngine
from iac_deepagent.policy.report import render_sarif
from iac_deepagent.runtime import DeepAgentRuntime
from iac_deepagent.stacks.registry import StackRegistry

runner = CliRunner()
ALL_RULES = {f"CKV_IAC_{index:03d}" for index in range(1, 15)}


def test_policy_passes_default_and_passing_fixture(repo_root: Path) -> None:
    engine = PolicyEngine(repo_root / "policies" / "rules.yaml")
    default_result = engine.review(StackRegistry(repo_root / "stacks"))
    passing_result = engine.review(StackRegistry(repo_root / "fixtures" / "passing"))
    assert default_result.passed
    assert passing_result.passed
    assert ALL_RULES.issubset(set(default_result.checked_rules))


def test_policy_blocks_failing_fixture(repo_root: Path) -> None:
    engine = PolicyEngine(repo_root / "policies" / "rules.yaml")
    result = engine.review(StackRegistry(repo_root / "fixtures" / "failing"))
    rule_ids = {finding.rule_id for finding in result.findings}
    assert result.passed is False
    assert ALL_RULES.issubset(rule_ids)


def test_graph_stops_on_policy_failure(runtime: DeepAgentRuntime, repo_root: Path) -> None:
    runtime.settings.stacks_dir = repo_root / "fixtures" / "failing"
    runtime.settings.policy_fixture = "failing"
    outcome = runtime.start(auto_approve=True, dry_run=True)
    assert outcome.status == "policy_blocked"
    assert outcome.state["history"] == ["plan", "policy_review"]
    assert outcome.state["policy_result"]["passed"] is False
    assert "human_approval" not in outcome.state["history"]


def test_plan_json_passing_and_failing(repo_root: Path) -> None:
    engine = PolicyEngine(repo_root / "policies" / "rules.yaml")
    passing = engine.review_target(repo_root / "fixtures" / "passing" / "plan.json")
    failing = engine.review_target(repo_root / "fixtures" / "failing" / "plan.json")
    assert passing.passed
    assert failing.passed is False
    failing_ids = {finding.rule_id for finding in failing.findings}
    assert "CKV_IAC_008" in failing_ids
    assert "CKV_IAC_009" in failing_ids
    assert "CKV_IAC_010" in failing_ids
    assert "CKV_IAC_011" in failing_ids
    assert "CKV_IAC_012" in failing_ids
    assert "CKV_IAC_013" in failing_ids
    assert "CKV_IAC_014" in failing_ids


def test_sarif_output_is_valid_2_1_0(repo_root: Path) -> None:
    engine = PolicyEngine(repo_root / "policies" / "rules.yaml")
    result = engine.review_target(repo_root / "fixtures" / "failing" / "plan.json")
    document = __import__("json").loads(render_sarif(result))
    assert document["version"] == "2.1.0"
    assert document["runs"][0]["tool"]["driver"]["name"] == "iac-deepagent"
    assert document["runs"][0]["results"]
    assert document["runs"][0]["results"][0]["ruleId"].startswith("CKV_IAC_")


def test_cli_policy_formats_and_exit_codes(repo_root: Path, monkeypatch) -> None:
    monkeypatch.setenv("IAC_DEEPAGENT_ROOT", str(repo_root))
    passing = runner.invoke(app, ["policy", str(repo_root / "fixtures" / "passing"), "--format", "json"])
    failing = runner.invoke(app, ["policy", str(repo_root / "fixtures" / "failing" / "plan.json"), "--format", "sarif"])
    assert passing.exit_code == 0, passing.output
    assert '"passed": true' in passing.output
    assert failing.exit_code == 2, failing.output
    assert '"version": "2.1.0"' in failing.output
