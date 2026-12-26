"""Command-line interface for the IaC deep agent."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from iac_deepagent.config import Settings
from iac_deepagent.paths import default_work_dir, find_project_root
from iac_deepagent.policy.engine import PolicyEngine
from iac_deepagent.policy.report import render
from iac_deepagent.runtime import DeepAgentRuntime, RunOutcome

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Plan, policy-check, approve, apply, verify, and roll back multi-stack IaC.",
)
console = Console()


def _settings(
    *,
    work_dir: Path | None,
    stacks_dir: Path | None,
    policy_fixture: str | None,
    runner: str,
    dry_run: bool,
    auto_approve: bool,
    fail_verify: str | None,
    crash_after: str | None,
    trace: bool,
    checkpoint_backend: str,
) -> Settings:
    root = find_project_root()
    return Settings(
        project_root=root,
        work_dir=work_dir or default_work_dir(root),
        stacks_dir=stacks_dir,
        policy_fixture=policy_fixture,
        runner=runner,
        dry_run=dry_run,
        auto_approve=auto_approve,
        fail_verify=fail_verify,
        crash_after=crash_after,
        enable_trace=trace,
        checkpoint_backend=checkpoint_backend,
    )


def _print_outcome(outcome: RunOutcome) -> None:
    table = Table(title=f"Run {outcome.run_id}")
    table.add_column("Field")
    table.add_column("Value")
    table.add_row("run_id", outcome.run_id)
    table.add_row("status", outcome.status)
    table.add_row("interrupted", str(outcome.interrupted))
    if outcome.error:
        table.add_row("error", outcome.error)
    history = outcome.state.get("history") or []
    if history:
        table.add_row("history", " -> ".join(history))
    console.print(table)
    # Machine-readable line used by CI and scripts.
    console.print(f"run_id: {outcome.run_id}")
    console.print(f"status: {outcome.status}")
    if outcome.interrupted:
        payload = outcome.interrupt_payload or {}
        console.print(
            Panel(
                json.dumps(payload, indent=2, default=str),
                title="Waiting for human approval",
            )
        )
        console.print(f"Resume with: iac-deepagent resume {outcome.run_id} --approve")


@app.command()
def run(
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan and simulate without writing stack state."),
    auto_approve: bool = typer.Option(False, "--auto-approve", help="Skip the human approval interrupt."),
    runner: str = typer.Option("simulate", "--runner", help="simulate or terraform"),
    policy_fixture: str | None = typer.Option(None, "--policy-fixture", help="passing or failing"),
    fail_verify: str | None = typer.Option(None, "--fail-verify", help="Inject a verify failure for a stack."),
    crash_after: str | None = typer.Option(None, "--crash-after", help="Simulate a crash after a stack apply."),
    run_id: str | None = typer.Option(None, "--run-id", help="Optional stable run ID."),
    work_dir: Path | None = typer.Option(None, "--work-dir"),
    stacks_dir: Path | None = typer.Option(None, "--stacks-dir"),
    trace: bool = typer.Option(True, "--trace/--no-trace"),
    checkpoint_backend: str = typer.Option("sqlite", "--checkpoint-backend"),
) -> None:
    """Start a new deployment run."""
    runtime = DeepAgentRuntime(
        _settings(
            work_dir=work_dir,
            stacks_dir=stacks_dir,
            policy_fixture=policy_fixture,
            runner=runner,
            dry_run=dry_run,
            auto_approve=auto_approve,
            fail_verify=fail_verify,
            crash_after=crash_after,
            trace=trace,
            checkpoint_backend=checkpoint_backend,
        )
    )
    outcome = runtime.start(run_id=run_id)
    _print_outcome(outcome)
    if outcome.status in {"policy_blocked", "rejected", "rolled_back", "failed", "crashed"}:
        raise typer.Exit(code=2)
    if outcome.interrupted:
        raise typer.Exit(code=0)


@app.command()
def resume(
    run_id: str = typer.Argument(..., help="Run ID / LangGraph thread ID."),
    approve: bool = typer.Option(False, "--approve", help="Approve the pending plan."),
    reject: bool = typer.Option(False, "--reject", help="Reject the pending plan."),
    comment: str | None = typer.Option(None, "--comment"),
    work_dir: Path | None = typer.Option(None, "--work-dir"),
    trace: bool = typer.Option(True, "--trace/--no-trace"),
    checkpoint_backend: str = typer.Option("sqlite", "--checkpoint-backend"),
) -> None:
    """Resume an interrupted or crashed run."""
    if approve and reject:
        raise typer.BadParameter("choose either --approve or --reject")
    approved: bool | None
    if approve:
        approved = True
    elif reject:
        approved = False
    else:
        approved = None
    runtime = DeepAgentRuntime(
        _settings(
            work_dir=work_dir,
            stacks_dir=None,
            policy_fixture=None,
            runner="simulate",
            dry_run=False,
            auto_approve=False,
            fail_verify=None,
            crash_after=None,
            trace=trace,
            checkpoint_backend=checkpoint_backend,
        )
    )
    outcome = runtime.resume(run_id, approved=approved, comment=comment)
    _print_outcome(outcome)
    if outcome.status in {"policy_blocked", "rejected", "rolled_back", "failed", "crashed"}:
        raise typer.Exit(code=2)


@app.command()
def status(
    run_id: str = typer.Argument(...),
    work_dir: Path | None = typer.Option(None, "--work-dir"),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Show the checkpointed status of a run."""
    runtime = DeepAgentRuntime(
        _settings(
            work_dir=work_dir,
            stacks_dir=None,
            policy_fixture=None,
            runner="simulate",
            dry_run=False,
            auto_approve=False,
            fail_verify=None,
            crash_after=None,
            trace=False,
            checkpoint_backend="sqlite",
        )
    )
    outcome = runtime.status(run_id)
    if json_output:
        console.print_json(data=outcome.as_dict())
        return
    _print_outcome(outcome)


@app.command("list")
def list_runs(
    work_dir: Path | None = typer.Option(None, "--work-dir"),
) -> None:
    """List known runs."""
    runtime = DeepAgentRuntime(
        _settings(
            work_dir=work_dir,
            stacks_dir=None,
            policy_fixture=None,
            runner="simulate",
            dry_run=False,
            auto_approve=False,
            fail_verify=None,
            crash_after=None,
            trace=False,
            checkpoint_backend="sqlite",
        )
    )
    table = Table(title="Runs")
    table.add_column("run_id")
    table.add_column("status")
    table.add_column("dry_run")
    table.add_column("updated_at")
    for record in runtime.list_runs():
        table.add_row(
            record["run_id"],
            record["status"],
            str(record["dry_run"]),
            record["updated_at"],
        )
    console.print(table)


@app.command()
def policy(
    target: Path = typer.Argument(..., help="Directory, stack.yaml, .tf file, or plan JSON."),
    format: str = typer.Option("text", "--format", help="text, json, or sarif"),
    rules: Path | None = typer.Option(None, "--rules", help="Optional rules.yaml path."),
) -> None:
    """Evaluate IaC policy against stacks, Terraform, or plan JSON."""
    root = find_project_root()
    engine = PolicyEngine(rules or (root / "policies" / "rules.yaml"))
    result = engine.review_target(target)
    console.print(render(result, format))
    if not result.passed:
        raise typer.Exit(code=2)


@app.command()
def demo(
    work_dir: Path | None = typer.Option(None, "--work-dir"),
) -> None:
    """Run the local dry-run demo with auto-approval."""
    runtime = DeepAgentRuntime(
        _settings(
            work_dir=work_dir,
            stacks_dir=None,
            policy_fixture=None,
            runner="simulate",
            dry_run=True,
            auto_approve=True,
            fail_verify=None,
            crash_after=None,
            trace=True,
            checkpoint_backend="sqlite",
        )
    )
    outcome = runtime.start(dry_run=True, auto_approve=True)
    _print_outcome(outcome)
