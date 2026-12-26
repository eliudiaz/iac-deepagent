from pathlib import Path

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from iac_deepagent.checkpoint import open_checkpointer
from iac_deepagent.runtime import DeepAgentRuntime


def test_sqlite_checkpoint_persists_run(runtime: DeepAgentRuntime, settings) -> None:
    outcome = runtime.start(auto_approve=True, dry_run=True, run_id="ckpt-1")
    assert outcome.status == "succeeded"
    assert Path(settings.checkpoint_sqlite_path).is_file()
    with open_checkpointer(settings) as checkpointer:
        saved = checkpointer.get({"configurable": {"thread_id": "ckpt-1"}})
    assert saved is not None


def test_graph_nodes_emit_otel_spans(runtime: DeepAgentRuntime, span_exporter: InMemorySpanExporter) -> None:
    outcome = runtime.start(auto_approve=True, dry_run=True)
    assert outcome.status == "succeeded"
    names = {span.name for span in span_exporter.get_finished_spans()}
    for expected in {
        "iac.graph.plan",
        "iac.graph.policy_review",
        "iac.graph.human_approval",
        "iac.graph.staged_apply",
        "iac.graph.verify",
        "iac.stack.plan",
        "iac.subagent.plan",
    }:
        assert expected in names
