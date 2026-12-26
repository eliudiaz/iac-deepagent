"""Checkpoint backend factory: SQLite by default, Postgres-ready."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver

from iac_deepagent.config import Settings
from iac_deepagent.exceptions import CheckpointBackendError


@contextmanager
def open_checkpointer(settings: Settings) -> Iterator[BaseCheckpointSaver[Any]]:
    """Yield a durable checkpointer for the configured backend.

    SQLite is the default for local demos. Set
    ``checkpoint_backend=postgres`` and ``IAC_DEEPAGENT_POSTGRES_URI``
    (or ``checkpoint_postgres_uri``) to use Postgres. The Postgres extra
    must be installed: ``pip install 'iac-deepagent[postgres]'``.
    """
    backend = settings.checkpoint_backend.lower()
    if backend == "sqlite":
        path = settings.checkpoint_sqlite_path
        assert path is not None
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, check_same_thread=False)
        try:
            saver = SqliteSaver(conn)
            saver.setup()
            yield saver
        finally:
            conn.close()
        return

    if backend == "postgres":
        uri = settings.checkpoint_postgres_uri
        if not uri:
            raise CheckpointBackendError(
                "Postgres checkpointing requires IAC_DEEPAGENT_POSTGRES_URI or Settings.checkpoint_postgres_uri."
            )
        try:
            from langgraph.checkpoint.postgres import PostgresSaver
        except ImportError as exc:
            raise CheckpointBackendError("Install the postgres extra: pip install 'iac-deepagent[postgres]'") from exc
        with PostgresSaver.from_conn_string(uri) as saver:
            saver.setup()
            yield saver
        return

    raise CheckpointBackendError(f"unsupported checkpoint backend: {backend}")
