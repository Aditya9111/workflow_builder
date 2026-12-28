"""Lightweight guardrail evaluation (YAML-configurable)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from models.workflow_schema import GuardrailRules, NodeGuardrailsConfig

logger = logging.getLogger(__name__)


class GuardrailViolation(Exception):
    """Raised when a guardrail action is ``block``."""

    def __init__(self, message: str, rule_id: str = "") -> None:
        super().__init__(message)
        self.rule_id = rule_id


@dataclass
class GuardrailResult:
    text: str
    blocked: bool = False
    events: list[dict[str, Any]] = field(default_factory=list)


def _compile_patterns(patterns: list[str]) -> list[tuple[str, re.Pattern[str]]]:
    out: list[tuple[str, re.Pattern[str]]] = []
    for i, p in enumerate(patterns):
        if not p or not str(p).strip():
            continue
        rid = f"pattern_{i}"
        try:
            out.append((rid, re.compile(str(p), re.IGNORECASE)))
        except re.error as e:
            logger.warning("Invalid guardrail regex %r: %s", p, e)
    return out


def evaluate_combined_input(
    text: str,
    rules: GuardrailRules | None,
    *,
    policy_id: str = "input",
) -> GuardrailResult:
    """Apply input rules to the text that will be sent to the LLM (e.g. agent context)."""
    if not rules:
        return GuardrailResult(text=text)

    events: list[dict[str, Any]] = []
    t = text
    max_b = rules.maxInputBytes
    if max_b is not None and max_b > 0:
        raw = t.encode("utf-8", errors="replace")
        if len(raw) > max_b:
            if rules.onInputTooLarge == "block":
                events.append(
                    {
                        "rule_id": "max_input_bytes",
                        "action": "block",
                        "policy_id": policy_id,
                        "detail": f"input bytes {len(raw)} > {max_b}",
                    }
                )
                return GuardrailResult(text=t, blocked=True, events=events)
            t = raw[:max_b].decode("utf-8", errors="replace") + "\n\n[truncated: maxInputBytes]"
            events.append(
                {
                    "rule_id": "max_input_bytes",
                    "action": "truncate",
                    "policy_id": policy_id,
                }
            )

    for rid, rx in _compile_patterns(rules.blockPatterns):
        if rx.search(t):
            action = rules.patternAction
            events.append(
                {
                    "rule_id": rid,
                    "action": action,
                    "policy_id": policy_id,
                }
            )
            if action == "block":
                return GuardrailResult(text=t, blocked=True, events=events)
            if action == "redact":
                t = rx.sub("[REDACTED]", t)
            elif action == "warn":
                logger.warning(
                    "Guardrail warn: matched %s policy=%s", rid, policy_id
                )

    for rid, rx in _compile_patterns(rules.piiRedactPatterns):
        if rx.search(t):
            t = rx.sub("[REDACTED]", t)
            events.append(
                {"rule_id": rid, "action": "redact", "policy_id": policy_id}
            )

    return GuardrailResult(text=t, blocked=False, events=events)


def evaluate_node_output(
    text: str,
    rules: GuardrailRules | None,
    *,
    policy_id: str = "output",
) -> GuardrailResult:
    if not rules:
        return GuardrailResult(text=text)

    events: list[dict[str, Any]] = []
    t = text
    max_c = rules.maxOutputChars
    if max_c is not None and max_c > 0 and len(t) > max_c:
        if rules.onOutputTooLarge == "block":
            events.append(
                {
                    "rule_id": "max_output_chars",
                    "action": "block",
                    "policy_id": policy_id,
                }
            )
            return GuardrailResult(text=t, blocked=True, events=events)
        t = t[:max_c] + "\n\n[truncated: maxOutputChars]"
        events.append(
            {
                "rule_id": "max_output_chars",
                "action": "truncate",
                "policy_id": policy_id,
            }
        )

    for rid, rx in _compile_patterns(rules.blockPatterns):
        if rx.search(t):
            action = rules.patternAction
            events.append(
                {
                    "rule_id": rid,
                    "action": action,
                    "policy_id": policy_id,
                }
            )
            if action == "block":
                return GuardrailResult(text=t, blocked=True, events=events)
            if action == "redact":
                t = rx.sub("[REDACTED]", t)
            elif action == "warn":
                logger.warning(
                    "Guardrail output warn: matched %s policy=%s", rid, policy_id
                )

    return GuardrailResult(text=t, blocked=False, events=events)


def merge_guardrails(
    node_cfg: NodeGuardrailsConfig | None,
    profile: str | None,
) -> NodeGuardrailsConfig | None:
    """Placeholder for future profile merge; returns node config as-is."""
    _ = profile
    return node_cfg
