"""Correlation IDs and per-node LLM usage accumulation (contextvars)."""

from __future__ import annotations

import uuid
from contextvars import ContextVar
from typing import Any

from llm.usage import LlmUsage

_workflow_id: ContextVar[str | None] = ContextVar("obs_workflow_id", default=None)
_run_id: ContextVar[str | None] = ContextVar("obs_run_id", default=None)
_trace_id: ContextVar[str | None] = ContextVar("obs_trace_id", default=None)
_node_id: ContextVar[str | None] = ContextVar("obs_node_id", default=None)
_node_type: ContextVar[str | None] = ContextVar("obs_node_type", default=None)
_owner_id: ContextVar[str | None] = ContextVar("obs_owner_id", default=None)
_node_llm_accumulator: ContextVar[LlmUsage | None] = ContextVar(
    "obs_node_llm_accumulator", default=None
)
_context_prep_meta: ContextVar[dict[str, Any] | None] = ContextVar(
    "obs_context_prep_meta", default=None
)


def new_trace_id() -> str:
    return uuid.uuid4().hex


def set_workflow_obs_context(
    *,
    workflow_id: str,
    run_id: str,
    trace_id: str | None = None,
    owner_id: str | None = None,
) -> None:
    _workflow_id.set(workflow_id)
    _run_id.set(run_id)
    _trace_id.set(trace_id or new_trace_id())
    _owner_id.set(owner_id)


def reset_workflow_obs_context() -> None:
    _workflow_id.set(None)
    _run_id.set(None)
    _trace_id.set(None)
    _owner_id.set(None)
    _node_id.set(None)
    _node_type.set(None)
    _node_llm_accumulator.set(None)
    _context_prep_meta.set(None)


def set_node_context(*, node_id: str, node_type: str) -> None:
    _node_id.set(node_id)
    _node_type.set(node_type)


def clear_node_context() -> None:
    """Clear node id/type and usage accumulator (after a node finishes)."""
    _node_id.set(None)
    _node_type.set(None)
    _node_llm_accumulator.set(None)
    _context_prep_meta.set(None)


def set_context_prep_meta(meta: dict[str, Any] | None) -> None:
    """Per-node agent context sizing metadata (see ``dag_runner`` telemetry)."""
    _context_prep_meta.set(meta)


def get_context_prep_meta() -> dict[str, Any] | None:
    return _context_prep_meta.get()


def reset_node_llm_accumulator() -> None:
    """Start a fresh per-node token sum (call at node start)."""
    _node_llm_accumulator.set(LlmUsage.zero())


def accumulate_llm_usage(usage: LlmUsage) -> None:
    acc = _node_llm_accumulator.get()
    if acc is not None:
        acc += usage


def consume_node_llm_usage() -> LlmUsage:
    """Return accumulated usage for the current node and clear accumulator."""
    acc = _node_llm_accumulator.get()
    _node_llm_accumulator.set(None)
    if acc is None:
        return LlmUsage.zero()
    return acc


def get_run_context_dict() -> dict[str, Any]:
    return {
        "workflow_id": _workflow_id.get(),
        "run_id": _run_id.get(),
        "trace_id": _trace_id.get(),
        "node_id": _node_id.get(),
        "node_type": _node_type.get(),
        "owner_id": _owner_id.get(),
    }
