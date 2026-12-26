from __future__ import annotations

from pathlib import Path

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from iac_deepagent.config import Settings
from iac_deepagent.runtime import DeepAgentRuntime
from iac_deepagent.telemetry import configure_telemetry

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def span_exporter() -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    configure_telemetry(exporter=exporter, enable_console=False, reset=True)
    return exporter


@pytest.fixture
def settings(tmp_path: Path, repo_root: Path, span_exporter: InMemorySpanExporter) -> Settings:
    return Settings(
        project_root=repo_root,
        work_dir=tmp_path / "work",
        enable_trace=False,
        dry_run=False,
        auto_approve=False,
    )


@pytest.fixture
def runtime(settings: Settings) -> DeepAgentRuntime:
    return DeepAgentRuntime(settings)
