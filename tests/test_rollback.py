from pathlib import Path

from iac_deepagent.runtime import DeepAgentRuntime
from iac_deepagent.store import RunCatalog


def test_rollback_on_verify_failure(runtime: DeepAgentRuntime, settings) -> None:
    outcome = runtime.start(
        auto_approve=True,
        dry_run=False,
        fail_verify="app",
        run_id="rollback-1",
    )
    assert outcome.status == "rolled_back"
    assert outcome.state["history"][-2:] == ["verify", "rollback"]
    assert outcome.state["verify_results"]["passed"] is False
    catalog = RunCatalog(settings.catalog_path)
    assert catalog.applied_stacks("rollback-1") == []
    state_dir = Path(settings.work_dir) / "runs" / "rollback-1" / "state"
    remaining = list(state_dir.glob("*.json")) if state_dir.exists() else []
    assert remaining == []
    rollback_order = outcome.state["rollback_results"]["order"]
    assert rollback_order == ["app", "cluster", "network"]


def test_successful_apply_writes_local_state(runtime: DeepAgentRuntime, settings) -> None:
    outcome = runtime.start(auto_approve=True, dry_run=False, run_id="apply-1")
    assert outcome.status == "succeeded"
    state_dir = Path(settings.work_dir) / "runs" / "apply-1" / "state"
    assert (state_dir / "network.json").is_file()
    assert (state_dir / "cluster.json").is_file()
    assert (state_dir / "app.json").is_file()
