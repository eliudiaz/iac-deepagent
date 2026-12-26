"""Runtime configuration loaded from CLI flags and environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from iac_deepagent.paths import default_work_dir, find_project_root


@dataclass(slots=True)
class Settings:
    """Process-wide settings for a single agent invocation."""

    project_root: Path = field(default_factory=find_project_root)
    work_dir: Path = field(default_factory=default_work_dir)
    stacks_dir: Path | None = None
    policies_path: Path | None = None
    checkpoint_backend: str = "sqlite"
    checkpoint_sqlite_path: Path | None = None
    checkpoint_postgres_uri: str | None = None
    runner: str = "simulate"
    dry_run: bool = False
    auto_approve: bool = False
    environment: str = "demo"
    policy_fixture: str | None = None
    fail_verify: str | None = None
    crash_after: str | None = None
    enable_trace: bool = True
    service_name: str = "iac-deepagent"

    def __post_init__(self) -> None:
        self.project_root = Path(self.project_root).resolve()
        self.work_dir = Path(self.work_dir).resolve()
        if self.stacks_dir is None:
            fixture = self.policy_fixture
            if fixture:
                self.stacks_dir = self.project_root / "fixtures" / fixture
            else:
                self.stacks_dir = self.project_root / "stacks"
        else:
            self.stacks_dir = Path(self.stacks_dir).resolve()
        if self.policies_path is None:
            self.policies_path = self.project_root / "policies" / "rules.yaml"
        else:
            self.policies_path = Path(self.policies_path).resolve()
        if self.checkpoint_sqlite_path is None:
            self.checkpoint_sqlite_path = self.work_dir / "checkpoints.sqlite"
        else:
            self.checkpoint_sqlite_path = Path(self.checkpoint_sqlite_path).resolve()
        if self.checkpoint_postgres_uri is None:
            self.checkpoint_postgres_uri = os.getenv("IAC_DEEPAGENT_POSTGRES_URI")
        backend = os.getenv("IAC_DEEPAGENT_CHECKPOINT_BACKEND")
        if backend:
            self.checkpoint_backend = backend
        self.work_dir.mkdir(parents=True, exist_ok=True)

    @property
    def catalog_path(self) -> Path:
        return self.work_dir / "runs.sqlite"

    @property
    def runs_dir(self) -> Path:
        path = self.work_dir / "runs"
        path.mkdir(parents=True, exist_ok=True)
        return path
