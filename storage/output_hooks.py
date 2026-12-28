"""Optional agent output encryption and compliance helpers for StateStore."""

from __future__ import annotations

import importlib
import logging
from functools import lru_cache
from typing import Any, Callable

logger = logging.getLogger(__name__)

ENC_VERSIONED_PREFIX = "ENC:v1:"


@lru_cache(maxsize=8)
def load_callable(dotted: str) -> Callable[..., Any] | None:
    if not dotted or not str(dotted).strip():
        return None
    try:
        mod_name, _, attr = dotted.rpartition(":")
        if not mod_name or not attr:
            logger.warning(
                "Invalid callable path %r (expected 'module.path:func_name')", dotted
            )
            return None
        mod = importlib.import_module(mod_name)
        fn = getattr(mod, attr, None)
        if fn is None or not callable(fn):
            logger.warning("Not a callable: %s.%s", mod_name, attr)
            return None
        return fn
    except Exception as exc:
        logger.warning("Failed to load callable %r: %s", dotted, exc)
        return None


def wrap_encrypted_payload(inner: str) -> str:
    return f"{ENC_VERSIONED_PREFIX}{inner}"


def unwrap_encrypted_inner(stored: str) -> str | None:
    if stored.startswith(ENC_VERSIONED_PREFIX):
        return stored[len(ENC_VERSIONED_PREFIX) :]
    return None


def should_skip_input_node_blob(
    settings: Any,
    *,
    node_type: str | None,
    status: str,
    result: str | None,
) -> bool:
    return (
        not settings.persist_input_node_output_to_blob
        and node_type == "inputNode"
        and status == "completed"
        and result is not None
    )


def _invoke_kw(
    fn: Callable[..., Any],
    payload: str,
    *,
    workflow_id: str,
    run_id: str,
    node_id: str,
) -> str:
    try:
        out = fn(payload, workflow_id=workflow_id, run_id=run_id, node_id=node_id)
    except TypeError:
        out = fn(payload)
    if not isinstance(out, str):
        raise TypeError(f"encrypt/decrypt callable must return str, got {type(out)}")
    return out


def maybe_encrypt_agent_output_for_blob(
    settings: Any,
    *,
    plaintext: str,
    workflow_id: str,
    run_id: str,
    node_id: str,
    node_type: str | None,
    status: str,
) -> tuple[str, dict[str, Any]]:
    """Return (string to persist, extra telemetry). Plaintext unchanged if not applicable."""
    extra: dict[str, Any] = {}
    if (
        not settings.agent_output_encrypt_enabled
        or not settings.agent_output_encrypt_callable
        or node_type != "agentNode"
        or status != "completed"
        or not plaintext
    ):
        return plaintext, extra
    fn = load_callable(settings.agent_output_encrypt_callable)
    if fn is None:
        return plaintext, extra
    inner = _invoke_kw(
        fn, plaintext, workflow_id=workflow_id, run_id=run_id, node_id=node_id
    )
    extra["output_encrypted"] = True
    extra["output_encryption_handler"] = settings.agent_output_encrypt_callable
    return wrap_encrypted_payload(inner), extra


def maybe_decrypt_agent_output_from_blob(
    settings: Any,
    *,
    stored: str,
    workflow_id: str,
    run_id: str,
    node_id: str,
    node_type: str | None,
) -> str:
    inner = unwrap_encrypted_inner(stored)
    if inner is None:
        return stored
    if node_type != "agentNode":
        return stored
    dotted = settings.agent_output_decrypt_callable
    if not dotted:
        return stored
    fn = load_callable(dotted)
    if fn is None:
        return stored
    try:
        return _invoke_kw(fn, inner, workflow_id=workflow_id, run_id=run_id, node_id=node_id)
    except Exception as exc:
        logger.warning("Decrypt failed for node %s: %s", node_id, exc)
        return stored
