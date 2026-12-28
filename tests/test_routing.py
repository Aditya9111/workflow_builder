"""Tests for router output parsing and conditional edge matching."""

from __future__ import annotations

import pytest

from models.workflow_schema import AgentRouterConfig
from runner.routing import edge_matches, parse_router_output


def test_legacy_substring_match() -> None:
    raw = "The answer is SALES for this ticket."
    n = parse_router_output(raw, None)
    assert n.mode == "legacy"
    assert edge_matches(n, "sales", None)


def test_legacy_both_keyword() -> None:
    raw = "BOTH teams should review."
    n = parse_router_output(raw, None)
    assert edge_matches(n, "sales", None)
    assert edge_matches(n, "support", None)


def test_legacy_no_match() -> None:
    raw = "No routing here."
    n = parse_router_output(raw, None)
    assert not edge_matches(n, "sales", None)


def test_structured_single_branch() -> None:
    cfg = AgentRouterConfig(
        enabled=True,
        branches=["sales", "support"],
        multiSelectToken="both",
        outputMode="structured",
    )
    raw = '{"branch": "sales"}'
    n = parse_router_output(raw, cfg)
    assert n.mode == "structured"
    assert edge_matches(n, "sales", cfg)
    assert not edge_matches(n, "support", cfg)


def test_structured_branches_list() -> None:
    cfg = AgentRouterConfig(
        enabled=True,
        branches=["sales", "support"],
        multiSelectToken="both",
        outputMode="structured",
    )
    raw = '{"branches": ["sales", "support"]}'
    n = parse_router_output(raw, cfg)
    assert edge_matches(n, "sales", cfg)
    assert edge_matches(n, "support", cfg)


def test_structured_multi_token() -> None:
    cfg = AgentRouterConfig(
        enabled=True,
        branches=["sales", "support"],
        multiSelectToken="both",
        outputMode="structured",
    )
    raw = '{"branch": "both"}'
    n = parse_router_output(raw, cfg)
    assert edge_matches(n, "sales", cfg)
    assert edge_matches(n, "support", cfg)


def test_structured_empty_branches_no_match() -> None:
    cfg = AgentRouterConfig(
        enabled=True,
        branches=["sales", "support"],
        multiSelectToken="both",
        outputMode="structured",
    )
    raw = '{"branch": ""}'
    n = parse_router_output(raw, cfg)
    assert n.mode == "structured"
    assert not edge_matches(n, "sales", cfg)


def test_structured_fallback_to_legacy_when_invalid_json() -> None:
    cfg = AgentRouterConfig(
        enabled=True,
        branches=["sales", "support"],
        outputMode="structured",
    )
    raw = "not json but sales applies here"
    n = parse_router_output(raw, cfg)
    assert n.mode == "legacy"
    assert edge_matches(n, "sales", cfg)


def test_legacy_text_mode_uses_substring() -> None:
    cfg = AgentRouterConfig(
        enabled=True,
        branches=["sales", "support"],
        outputMode="legacy_text",
    )
    raw = "Please use the sales team."
    n = parse_router_output(raw, cfg)
    assert n.mode == "legacy"
    assert edge_matches(n, "sales", cfg)


def test_empty_condition_always_matches() -> None:
    n = parse_router_output("anything", None)
    assert edge_matches(n, "", None)
    assert edge_matches(n, "   ", None)
