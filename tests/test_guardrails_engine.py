"""Tests for guardrails policy engine.

Prefer: ``pytest test_guardrails_engine.py`` (from ``tests/``) or
``python -m pytest tests/test_guardrails_engine.py`` (from repo root).
``conftest.py`` adds the project root to ``sys.path``.

If you run ``python test_guardrails_engine.py`` directly, the block below is
needed because Python does not load ``conftest.py`` for plain script execution.
"""

from __future__ import annotations

import sys
from pathlib import Path

_root = Path(__file__).resolve().parents[1]
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from guardrails.engine import evaluate_combined_input, evaluate_node_output
from models.workflow_schema import GuardrailRules


def test_input_truncate() -> None:
    rules = GuardrailRules(maxInputBytes=10, onInputTooLarge="truncate")
    r = evaluate_combined_input("hello world this is long", rules)
    assert not r.blocked
    assert "[truncated" in r.text.lower()


def test_input_block_too_large() -> None:
    rules = GuardrailRules(maxInputBytes=5, onInputTooLarge="block")
    r = evaluate_combined_input("hello world", rules)
    assert r.blocked


def test_output_block_pattern() -> None:
    rules = GuardrailRules(blockPatterns=[r"SECRET_\d+"], patternAction="block")
    r = evaluate_node_output("ok SECRET_99 here", rules)
    assert r.blocked


def test_output_warn_pattern() -> None:
    rules = GuardrailRules(blockPatterns=[r"badword"], patternAction="warn")
    r = evaluate_node_output("has badword in it", rules)
    assert not r.blocked
    assert "badword" in r.text


def test_output_max_chars_truncate() -> None:
    rules = GuardrailRules(maxOutputChars=5, onOutputTooLarge="truncate")
    r = evaluate_node_output("123456789", rules)
    assert not r.blocked
    assert r.text.startswith("12345")
    assert "[truncated" in r.text.lower()


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-v"]))
