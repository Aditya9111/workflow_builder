"""Lightweight checks for agentNode prompts (warnings, not errors)."""

from __future__ import annotations

from typing import Any

# Minimum lengths below which we warn (characters after strip).
_MIN_TASK_DESCRIPTION = 20
_MIN_EXPECTED_OUTPUT = 15


def collect_agent_prompt_warnings(nodes: list[Any]) -> list[str]:
    """Return human-readable warnings for agentNodes with weak or empty prompts."""
    warnings: list[str] = []
    for node in nodes:
        if getattr(node, "type", None) != "agentNode":
            continue
        cfg = getattr(node, "customAgentConfig", None)
        if cfg is None:
            continue
        node_id = getattr(node, "id", "?")
        td = (getattr(cfg, "taskDescription", None) or "").strip()
        eo = (getattr(cfg, "expectedOutput", None) or "").strip()
        role = (getattr(cfg, "role", None) or "").strip()
        goal = (getattr(cfg, "goal", None) or "").strip()

        if len(td) < _MIN_TASK_DESCRIPTION:
            warnings.append(
                f"agentNode '{node_id}': taskDescription is short or empty "
                f"(<{_MIN_TASK_DESCRIPTION} chars); add step-by-step instructions."
            )
        if len(eo) < _MIN_EXPECTED_OUTPUT:
            warnings.append(
                f"agentNode '{node_id}': expectedOutput is short or empty "
                f"(<{_MIN_EXPECTED_OUTPUT} chars); specify format (bullets, sections, JSON)."
            )
        if not role and not goal:
            warnings.append(
                f"agentNode '{node_id}': role and goal are both empty; "
                "set at least one for clearer model behavior."
            )
    return warnings
