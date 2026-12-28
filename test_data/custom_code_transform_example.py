"""Example artifact for customCodeNode with mode=local and localPath in YAML."""

from __future__ import annotations

from typing import Any


def main(payload: dict[str, Any]) -> str:
    """Return concatenated upstream text (demo transform)."""
    parts: list[str] = []
    for _nid, text in (payload.get("upstream_outputs") or {}).items():
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
    if not parts:
        return "no upstream text"
    return "\n".join(parts)[:2000]
