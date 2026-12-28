"""Prometheus metrics (optional: pip install prometheus-client)."""

from __future__ import annotations

from typing import Any

try:
    from prometheus_client import Counter, Histogram

    _WORKFLOW_RUNS = Counter(
        "workflow_runs_total",
        "Workflow runs by terminal status",
        ["status"],
    )
    _NODE_EXEC = Counter(
        "node_executions_total",
        "Node executions",
        ["node_type", "status"],
    )
    _NODE_DUR = Histogram(
        "node_duration_seconds",
        "Node execution duration",
        ["node_type"],
        buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300),
    )
    _LLM_TOKENS = Counter(
        "llm_tokens_total",
        "LLM tokens",
        ["model", "direction"],
    )
    _GUARD = Counter(
        "guardrail_violations_total",
        "Guardrail actions",
        ["policy_id", "action"],
    )
    _ENABLED = True
except ImportError:
    _ENABLED = False


def inc_workflow_run(status: str) -> None:
    if _ENABLED:
        _WORKFLOW_RUNS.labels(status=status).inc()


def inc_node_execution(node_type: str, status: str) -> None:
    if _ENABLED:
        _NODE_EXEC.labels(node_type=node_type, status=status).inc()


def observe_node_duration(node_type: str, seconds: float) -> None:
    if _ENABLED:
        _NODE_DUR.labels(node_type=node_type).observe(seconds)


def inc_llm_tokens(model: str, direction: str, amount: int) -> None:
    if _ENABLED and amount > 0:
        m = model or "unknown"
        _LLM_TOKENS.labels(model=m, direction=direction).inc(amount)


def inc_guardrail(policy_id: str, action: str) -> None:
    if _ENABLED:
        _GUARD.labels(policy_id=policy_id or "default", action=action).inc()


def metrics_enabled() -> bool:
    return _ENABLED


def metrics_response() -> Any:
    """Return (content, media_type) for GET /metrics."""
    from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

    return generate_latest(), CONTENT_TYPE_LATEST
