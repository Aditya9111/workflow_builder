"""Structured workflow/run logs (JSON when OBS_LOG_JSON=1)."""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

from observability.context import get_run_context_dict

logger = logging.getLogger("workflow.obs")


def _json_enabled() -> bool:
    return os.environ.get("OBS_LOG_JSON", "").strip().lower() in ("1", "true", "yes")


def workflow_event(event: str, **fields: Any) -> None:
    """Emit a structured workflow event (JSON or key=value)."""
    ctx = get_run_context_dict()
    payload: dict[str, Any] = {
        "event": event,
        **{k: v for k, v in ctx.items() if v is not None},
        **fields,
    }
    if _json_enabled():
        logger.info("%s", json.dumps(payload, default=str))
    else:
        parts = [f"{event}"]
        for k, v in payload.items():
            if k == "event":
                continue
            if v is not None:
                parts.append(f"{k}={v}")
        logger.info(" | ".join(parts))


class NodeTimer:
    """Context manager recording duration_ms (caller logs with workflow_event)."""

    def __init__(self) -> None:
        self._t0: float = 0.0
        self.duration_ms: float = 0.0

    def __enter__(self) -> NodeTimer:
        self._t0 = time.perf_counter()
        return self

    def __exit__(self, *args: Any) -> None:
        self.duration_ms = (time.perf_counter() - self._t0) * 1000.0
