"""Resolve repository and runtime directories."""

from __future__ import annotations

import os
from pathlib import Path


def find_project_root(start: Path | None = None) -> Path:
    """Locate the project root that contains the sample stacks."""
    env_root = os.getenv("IAC_DEEPAGENT_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()

    candidates: list[Path] = []
    if start is not None:
        candidates.append(start.resolve())
    candidates.append(Path.cwd().resolve())
    candidates.extend(Path(__file__).resolve().parents)

    for candidate in candidates:
        if (candidate / "stacks").is_dir() and (candidate / "policies").is_dir():
            return candidate
    return Path.cwd().resolve()


def default_work_dir(root: Path | None = None) -> Path:
    env_dir = os.getenv("IAC_DEEPAGENT_HOME")
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return (root or find_project_root()) / ".iac-deepagent"
