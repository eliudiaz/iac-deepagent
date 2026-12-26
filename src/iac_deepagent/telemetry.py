"""OpenTelemetry setup and helpers for graph nodes and stack steps."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace import Span, Status, StatusCode, Tracer

_PROVIDER: TracerProvider | None = None
_CONFIGURED = False
_TRACER_NAME = "iac_deepagent"


def configure_telemetry(
    *,
    service_name: str = "iac-deepagent",
    enable_console: bool = True,
    exporter: SpanExporter | None = None,
    reset: bool = False,
) -> Tracer:
    """Install a process-local tracer provider with console and/or OTLP exporters.

    The agent owns its provider instead of overriding the global OpenTelemetry
    provider, which can only be set once per process. Tests pass an in-memory
    exporter and ``reset=True``.
    """
    global _PROVIDER, _CONFIGURED
    if reset and _PROVIDER is not None:
        _PROVIDER.shutdown()
        _PROVIDER = None
        _CONFIGURED = False

    if _PROVIDER is None:
        resource = Resource.create({"service.name": service_name})
        _PROVIDER = TracerProvider(resource=resource)

    if _CONFIGURED and exporter is None and not reset:
        return _PROVIDER.get_tracer(_TRACER_NAME)

    if exporter is not None:
        _PROVIDER.add_span_processor(SimpleSpanProcessor(exporter))
    else:
        endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
        if endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            _PROVIDER.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        elif enable_console:
            _PROVIDER.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    _CONFIGURED = True
    return _PROVIDER.get_tracer(_TRACER_NAME)


def get_tracer() -> Tracer:
    if _PROVIDER is None:
        configure_telemetry(enable_console=False)
    assert _PROVIDER is not None
    return _PROVIDER.get_tracer(_TRACER_NAME)


@contextmanager
def traced_span(name: str, **attributes: Any) -> Iterator[Span]:
    """Start a span, record exceptions, and always close the span."""
    tracer = get_tracer()
    with tracer.start_as_current_span(name) as span:
        for key, value in attributes.items():
            if value is None:
                continue
            span.set_attribute(key, value if isinstance(value, (bool, int, float, str)) else str(value))
        try:
            yield span
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            raise
