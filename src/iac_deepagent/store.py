"""SQLite catalog for run metadata and per-stack apply ledgers.

LangGraph checkpoints store graph channels. This catalog stores operator-facing
run records and an idempotent apply ledger so a crashed ``staged_apply`` node
can resume without recreating finished stacks.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _utcnow() -> str:
    return datetime.now(UTC).isoformat()


class RunCatalog:
    """Durable run index keyed by run ID (LangGraph thread ID)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    dry_run INTEGER NOT NULL,
                    auto_approve INTEGER NOT NULL,
                    runner TEXT NOT NULL,
                    crash_armed INTEGER NOT NULL DEFAULT 0,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS apply_ledger (
                    run_id TEXT NOT NULL,
                    stack TEXT NOT NULL,
                    result TEXT NOT NULL,
                    applied_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, stack)
                );
                """
            )

    def create_run(
        self,
        run_id: str,
        *,
        status: str,
        dry_run: bool,
        auto_approve: bool,
        runner: str,
        crash_armed: bool,
        payload: dict[str, Any],
    ) -> None:
        now = _utcnow()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    run_id, status, dry_run, auto_approve, runner, crash_armed,
                    payload, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    status,
                    int(dry_run),
                    int(auto_approve),
                    runner,
                    int(crash_armed),
                    json.dumps(payload),
                    now,
                    now,
                ),
            )

    def update_run(
        self,
        run_id: str,
        *,
        status: str | None = None,
        payload: dict[str, Any] | None = None,
        crash_armed: bool | None = None,
    ) -> None:
        current = self.get_run(run_id)
        if current is None:
            raise KeyError(f"unknown run_id: {run_id}")
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE runs
                SET status = ?, payload = ?, crash_armed = ?, updated_at = ?
                WHERE run_id = ?
                """,
                (
                    status or current["status"],
                    json.dumps(payload if payload is not None else current["payload"]),
                    int(current["crash_armed"] if crash_armed is None else crash_armed),
                    _utcnow(),
                    run_id,
                ),
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        return {
            "run_id": row["run_id"],
            "status": row["status"],
            "dry_run": bool(row["dry_run"]),
            "auto_approve": bool(row["auto_approve"]),
            "runner": row["runner"],
            "crash_armed": bool(row["crash_armed"]),
            "payload": json.loads(row["payload"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_runs(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT run_id FROM runs ORDER BY created_at DESC").fetchall()
        return [run for row in rows if (run := self.get_run(row["run_id"])) is not None]

    def mark_applied(self, run_id: str, stack: str, result: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO apply_ledger (run_id, stack, result, applied_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(run_id, stack) DO UPDATE SET
                    result = excluded.result,
                    applied_at = excluded.applied_at
                """,
                (run_id, stack, json.dumps(result), _utcnow()),
            )

    def applied_stacks(self, run_id: str) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT stack FROM apply_ledger WHERE run_id = ? ORDER BY applied_at ASC",
                (run_id,),
            ).fetchall()
        return [row["stack"] for row in rows]

    def applied_result(self, run_id: str, stack: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT result FROM apply_ledger WHERE run_id = ? AND stack = ?",
                (run_id, stack),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["result"])

    def clear_stack(self, run_id: str, stack: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM apply_ledger WHERE run_id = ? AND stack = ?",
                (run_id, stack),
            )
