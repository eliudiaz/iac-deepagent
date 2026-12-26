"""High-level runtime for starting, interrupting, and resuming runs."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from langgraph.types import Command

from iac_deepagent.checkpoint import open_checkpointer
from iac_deepagent.config import Settings
from iac_deepagent.exceptions import SimulatedCrash
from iac_deepagent.graph import build_graph
from iac_deepagent.state import GraphState
from iac_deepagent.store import RunCatalog
from iac_deepagent.telemetry import configure_telemetry, traced_span


@dataclass(slots=True)
class RunOutcome:
    run_id: str
    status: str
    interrupted: bool = False
    interrupt_payload: dict[str, Any] | None = None
    state: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "interrupted": self.interrupted,
            "interrupt_payload": self.interrupt_payload,
            "error": self.error,
            "state": self.state,
        }


class DeepAgentRuntime:
    """Start and resume checkpointed deployment runs."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self.catalog = RunCatalog(self.settings.catalog_path)
        configure_telemetry(
            service_name=self.settings.service_name,
            enable_console=self.settings.enable_trace,
        )

    def start(
        self,
        *,
        run_id: str | None = None,
        dry_run: bool | None = None,
        auto_approve: bool | None = None,
        runner: str | None = None,
        fail_verify: str | None = None,
        crash_after: str | None = None,
    ) -> RunOutcome:
        run_id = run_id or uuid.uuid4().hex[:12]
        dry_run = self.settings.dry_run if dry_run is None else dry_run
        auto_approve = self.settings.auto_approve if auto_approve is None else auto_approve
        runner = runner or self.settings.runner
        fail_verify = self.settings.fail_verify if fail_verify is None else fail_verify
        crash_after = self.settings.crash_after if crash_after is None else crash_after

        initial: GraphState = {
            "run_id": run_id,
            "environment": self.settings.environment,
            "dry_run": dry_run,
            "auto_approve": auto_approve,
            "runner": runner,
            "stacks_dir": str(self.settings.stacks_dir),
            "work_dir": str(self.settings.work_dir),
            "policies_path": str(self.settings.policies_path),
            "fail_verify": fail_verify,
            "crash_after": crash_after,
            "status": "created",
            "history": [],
            "applied_stacks": [],
            "apply_results": {},
        }
        self.catalog.create_run(
            run_id,
            status="created",
            dry_run=dry_run,
            auto_approve=auto_approve,
            runner=runner,
            crash_armed=bool(crash_after),
            payload={"initial": True},
        )
        return self._invoke(run_id, initial)

    def resume(
        self,
        run_id: str,
        *,
        approved: bool | None = None,
        comment: str | None = None,
        actor: str = "operator",
    ) -> RunOutcome:
        record = self.catalog.get_run(run_id)
        if record is None:
            raise KeyError(f"unknown run_id: {run_id}")
        if record["status"] in {"succeeded", "rolled_back", "rejected", "policy_blocked"}:
            return self.status(run_id)

        resume_value = None
        if approved is not None:
            resume_value = {"approved": approved, "comment": comment, "actor": actor}

        with open_checkpointer(self.settings) as checkpointer:
            graph = build_graph(checkpointer)
            config = {"configurable": {"thread_id": run_id}}
            snapshot = graph.get_state(config)
            pending_interrupt = _snapshot_interrupt(snapshot)
            if pending_interrupt is not None:
                if resume_value is None:
                    return RunOutcome(
                        run_id=run_id,
                        status="awaiting_approval",
                        interrupted=True,
                        interrupt_payload=_interrupt_value(pending_interrupt),
                        state=dict(snapshot.values or {}),
                    )
                return self._invoke(run_id, Command(resume=resume_value), graph=graph, checkpointer=checkpointer)
            return self._invoke(run_id, None, graph=graph, checkpointer=checkpointer)

    def status(self, run_id: str) -> RunOutcome:
        record = self.catalog.get_run(run_id)
        if record is None:
            raise KeyError(f"unknown run_id: {run_id}")
        with open_checkpointer(self.settings) as checkpointer:
            graph = build_graph(checkpointer)
            snapshot = graph.get_state({"configurable": {"thread_id": run_id}})
            values = dict(snapshot.values or {})
            pending = _snapshot_interrupt(snapshot)
            if pending is not None:
                status = "awaiting_approval"
                values["status"] = status
            else:
                status = str(values.get("status") or record["status"])
            return RunOutcome(
                run_id=run_id,
                status=status,
                interrupted=pending is not None,
                interrupt_payload=_interrupt_value(pending) if pending is not None else None,
                state=values,
                error=values.get("error"),
            )

    def list_runs(self) -> list[dict[str, Any]]:
        return self.catalog.list_runs()

    def _invoke(
        self,
        run_id: str,
        payload: GraphState | Command | None,
        *,
        graph: Any | None = None,
        checkpointer: Any | None = None,
    ) -> RunOutcome:
        def _run(active_graph: Any) -> RunOutcome:
            config = {"configurable": {"thread_id": run_id}}
            with traced_span("iac.run", run_id=run_id):
                try:
                    result = active_graph.invoke(payload, config=config)
                except SimulatedCrash as exc:
                    self.catalog.update_run(run_id, status="crashed")
                    snapshot = active_graph.get_state(config)
                    values = dict(snapshot.values or {})
                    values["status"] = "crashed"
                    values["error"] = str(exc)
                    return RunOutcome(
                        run_id=run_id,
                        status="crashed",
                        state=values,
                        error=str(exc),
                    )
            return self._outcome_from_result(run_id, result, active_graph, config)

        if graph is not None:
            return _run(graph)

        with open_checkpointer(self.settings) as opened:
            compiled = build_graph(opened)
            return _run(compiled)

    def _outcome_from_result(
        self,
        run_id: str,
        result: Any,
        graph: Any,
        config: dict[str, Any],
    ) -> RunOutcome:
        interrupts = _extract_interrupts(result)
        snapshot = graph.get_state(config)
        values = dict(snapshot.values or {})
        if isinstance(result, dict):
            values = {**values, **{k: v for k, v in result.items() if k != "__interrupt__"}}
        if interrupts:
            payload = _interrupt_value(interrupts[0])
            self.catalog.update_run(run_id, status="awaiting_approval")
            values["status"] = "awaiting_approval"
            return RunOutcome(
                run_id=run_id,
                status="awaiting_approval",
                interrupted=True,
                interrupt_payload=payload if isinstance(payload, dict) else {"value": payload},
                state=values,
            )
        status = str(values.get("status") or "failed")
        self.catalog.update_run(run_id, status=status, payload={"status": status})
        return RunOutcome(
            run_id=run_id,
            status=status,
            state=values,
            error=values.get("error"),
        )


def _extract_interrupts(result: Any) -> list[Any]:
    if result is None:
        return []
    if hasattr(result, "interrupts") and result.interrupts:
        return list(result.interrupts)
    if isinstance(result, dict) and result.get("__interrupt__"):
        raw = result["__interrupt__"]
        return list(raw) if isinstance(raw, (list, tuple)) else [raw]
    return []


def _snapshot_interrupt(snapshot: Any) -> Any | None:
    tasks = getattr(snapshot, "tasks", None) or ()
    for task in tasks:
        interrupts = getattr(task, "interrupts", None) or ()
        if interrupts:
            return interrupts[0]
    values = getattr(snapshot, "values", None) or {}
    if isinstance(values, dict) and values.get("__interrupt__"):
        return values["__interrupt__"]
    return None


def _interrupt_value(interrupt_obj: Any) -> Any:
    if interrupt_obj is None:
        return None
    if hasattr(interrupt_obj, "value"):
        return interrupt_obj.value
    if isinstance(interrupt_obj, dict) and "value" in interrupt_obj:
        return interrupt_obj["value"]
    return interrupt_obj
