from pathlib import Path

from typer.testing import CliRunner

from iac_deepagent.cli import app

runner = CliRunner()


def test_cli_dry_run_auto_approve(tmp_path: Path, repo_root: Path, monkeypatch) -> None:
    monkeypatch.setenv("IAC_DEEPAGENT_ROOT", str(repo_root))
    result = runner.invoke(
        app,
        ["run", "--dry-run", "--auto-approve", "--no-trace", "--work-dir", str(tmp_path / "cli")],
    )
    assert result.exit_code == 0, result.output
    assert "status: succeeded" in result.output
    assert "run_id:" in result.output


def test_cli_interrupt_and_resume(tmp_path: Path, repo_root: Path, monkeypatch) -> None:
    monkeypatch.setenv("IAC_DEEPAGENT_ROOT", str(repo_root))
    work_dir = tmp_path / "cli-resume"
    started = runner.invoke(
        app,
        ["run", "--dry-run", "--no-trace", "--work-dir", str(work_dir), "--run-id", "cli-hitl"],
    )
    assert started.exit_code == 0, started.output
    assert "status: awaiting_approval" in started.output
    resumed = runner.invoke(
        app,
        ["resume", "cli-hitl", "--approve", "--no-trace", "--work-dir", str(work_dir)],
    )
    assert resumed.exit_code == 0, resumed.output
    assert "status: succeeded" in resumed.output
