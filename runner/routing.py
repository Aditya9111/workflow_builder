"""Normalize router agent output and evaluate conditional edges."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from models.workflow_schema import AgentRouterConfig

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NormalizedRoute:
    """Parsed routing state used for edge matching."""

    mode: str  # "legacy" | "structured"
    raw: str
    legacy_lower: str
    active_branches: frozenset[str]


def _parse_json_router_output(raw: str) -> Optional[dict[str, object]]:
    text = raw.strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(data, dict):
        return data
    return None


def parse_router_output(
    raw: str,
    router_cfg: Optional["AgentRouterConfig"] = None,
) -> NormalizedRoute:
    """Parse stored router node output into a normalized route.

    If ``router_cfg`` is enabled with structured mode, prefer JSON
    ``{"branch": "..."}`` or ``{"branches": [...]}``. Otherwise use legacy
    substring matching on the full text.
    """
    use_structured = (
        router_cfg is not None
        and router_cfg.enabled
        and getattr(router_cfg, "outputMode", "structured") == "structured"
    )

    if use_structured:
        parsed = _parse_json_router_output(raw)
        if parsed is not None:
            active: set[str] = set()
            b_one = parsed.get("branch")
            b_many = parsed.get("branches")
            if isinstance(b_one, str) and b_one.strip():
                active.add(b_one.strip().lower())
            if isinstance(b_many, list):
                for item in b_many:
                    if isinstance(item, str) and item.strip():
                        active.add(item.strip().lower())
            return NormalizedRoute(
                mode="structured",
                raw=raw,
                legacy_lower=raw.strip().lower(),
                active_branches=frozenset(active),
            )
        logger.warning(
            "Structured router output was not valid JSON; falling back to legacy matching"
        )

    lower = raw.strip().lower()
    return NormalizedRoute(
        mode="legacy",
        raw=raw,
        legacy_lower=lower,
        active_branches=frozenset(),
    )


def edge_matches(
    normalized: NormalizedRoute,
    condition: str,
    router_cfg: Optional["AgentRouterConfig"] = None,
) -> bool:
    """Return True if the edge condition is satisfied by the router output."""
    cond = condition.strip().lower()
    if not cond:
        return True

    use_structured = (
        router_cfg is not None
        and router_cfg.enabled
        and getattr(router_cfg, "outputMode", "structured") == "structured"
        and normalized.mode == "structured"
    )

    if use_structured:
        if not normalized.active_branches:
            return False
        return _structured_match(normalized, cond, router_cfg)
    return _legacy_match(normalized.legacy_lower, cond)


def _legacy_match(legacy_lower: str, cond: str) -> bool:
    """Original behavior: substring on full output, plus special-case *both*."""
    if cond in legacy_lower:
        return True
    if "both" in legacy_lower:
        return True
    return False


def _structured_match(
    normalized: NormalizedRoute,
    cond: str,
    router_cfg: "AgentRouterConfig",
) -> bool:
    active = normalized.active_branches
    multi = router_cfg.multiSelectToken.strip().lower()
    if multi and multi in active:
        allowed = {b.strip().lower() for b in router_cfg.branches if b.strip()}
        return cond in allowed
    return cond in active


def router_config_from_node_dict(node_dict: dict | None) -> Optional["AgentRouterConfig"]:
    """Build AgentRouterConfig from a serialized node dict (e.g. from execution order)."""
    if not node_dict:
        return None
    raw = node_dict.get("agentRouterConfig")
    if not raw:
        return None
    from models.workflow_schema import AgentRouterConfig

    if isinstance(raw, AgentRouterConfig):
        return raw
    if isinstance(raw, dict):
        return AgentRouterConfig(**raw)
    return None
