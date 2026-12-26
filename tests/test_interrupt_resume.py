from pathlib import Path

from iac_deepagent.runtime import DeepAgentRuntime
from iac_deepagent.store import RunCatalog


def test_human_approval_interrupt_and_resume(runtime: DeepAgentRuntime) -> None:
    started = runtime.start(auto_approve=False, dry_run=True)
    assert started.status == "awaiting_approval"
    assert started.interrupted
    assert started.interrupt_payload is not None
    assert started.interrupt_payload["type"] == "human_approval"
    assert started.run_id

    resumed = runtime.resume(started.run_id, approved=True, comment="ship it")
    assert resumed.status == "succeeded"
    assert resumed.state["approval"]["approved"] is True
    assert resumed.state["approval"]["comment"] == "ship it"
    assert "staged_apply" in resumed.state["history"]


def test_status_survives_new_runtime_instance(runtime: DeepAgentRuntime, settings) -> None:
    started = runtime.start(auto_approve=False, dry_run=True)
    other = DeepAgentRuntime(settings)
    status = other.status(started.run_id)
    assert status.interrupted
    assert status.status == "awaiting_approval"


def test_crash_during_apply_and_resume(runtime: DeepAgentRuntime, settings) -> None:
    crashed = runtime.start(
        auto_approve=True,
        dry_run=False,
        crash_after="network",
        run_id="crash-resume-1",
    )
    assert crashed.status == "crashed"
    catalog = RunCatalog(settings.catalog_path)
    assert catalog.applied_stacks("crash-resume-1") == ["network"]
    state_file = Path(settings.work_dir) / "runs" / "crash-resume-1" / "state" / "network.json"
    assert state_file.is_file()

    resumed = runtime.resume("crash-resume-1")
    assert resumed.status == "succeeded"
    assert resumed.state["applied_stacks"] == ["network", "cluster", "app"]
    assert catalog.applied_stacks("crash-resume-1") == ["network", "cluster", "app"]
    # Network was not recreated from scratch as a second independent apply:
    # the ledger still contains a single network record.
    assert catalog.applied_result("crash-resume-1", "network") is not None
