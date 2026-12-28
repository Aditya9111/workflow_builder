"""Tests for agent system prompt construction and prompt validation warnings."""

from __future__ import annotations

import sys
from pathlib import Path

_root = Path(__file__).resolve().parents[1]
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from models.workflow_schema import AgentConfig, NodeConfig
from nodes.agent_node import build_system_prompt
from parser.prompt_validation import collect_agent_prompt_warnings


def test_build_system_prompt_sectioned() -> None:
    cfg = AgentConfig(
        role="Assistant",
        goal="Help",
        taskDescription="Do the thing.",
        expectedOutput="Text.",
        sectionedSystemPrompt=True,
        systemPromptPrefix="PREFIX",
        systemPromptSuffix="SUFFIX",
    )
    text = build_system_prompt(cfg.model_dump())
    assert "## Role" in text
    assert "## Task" in text
    assert "PREFIX" in text
    assert "SUFFIX" in text


def test_build_system_prompt_legacy_flat() -> None:
    cfg = AgentConfig(
        role="A",
        goal="B",
        taskDescription="C",
        expectedOutput="D",
        sectionedSystemPrompt=False,
    )
    text = build_system_prompt(cfg.model_dump())
    assert "You are: A" in text
    assert "## Role" not in text


def test_collect_warnings_short_task() -> None:
    n = NodeConfig(
        id="n1",
        type="agentNode",
        customAgentConfig=AgentConfig(
            role="",
            goal="",
            taskDescription="short",
            expectedOutput="also short",
        ),
    )
    w = collect_agent_prompt_warnings([n])
    assert any("taskDescription" in x for x in w)
    assert any("expectedOutput" in x for x in w)
    assert any("role and goal" in x for x in w)
