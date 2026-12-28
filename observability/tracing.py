"""OpenTelemetry tracing (optional)."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

try:
    from opentelemetry import trace
    from opentelemetry.trace import Status, StatusCode

    _TRACER = trace.get_tracer("workflow-engine")
    _ENABLED = True
except ImportError:
    _TRACER = None
    _ENABLED = False


@contextmanager
def workflow_run_span(
    workflow_id: str,
    run_id: str,
    trace_id_str: str | None,
) -> Iterator[Any]:
    if not _ENABLED or _TRACER is None:
        yield None
        return
    with _TRACER.start_as_current_span(
        "workflow.run",
        attributes={
            "workflow.id": workflow_id,
            "workflow.run_id": run_id,
            "workflow.trace_id": trace_id_str or "",
        },
    ) as span:
        yield span


@contextmanager
def node_execute_span(
    node_id: str,
    node_type: str,
) -> Iterator[Any]:
    if not _ENABLED or _TRACER is None:
        yield None
        return
    with _TRACER.start_as_current_span(
        "node.execute",
        attributes={
            "workflow.node_id": node_id,
            "workflow.node_type": node_type,
        },
    ) as span:
        yield span


@contextmanager
def llm_chat_span(model: str) -> Iterator[Any]:
    if not _ENABLED or _TRACER is None:
        yield None
        return
    with _TRACER.start_as_current_span(
        "llm.chat",
        attributes={"llm.model": model or "unknown"},
    ) as span:
        yield span


def record_span_error(span: Any, exc: BaseException) -> None:
    if span is None or not _ENABLED:
        return
    span.record_exception(exc)
    span.set_status(Status(StatusCode.ERROR, str(exc)))
