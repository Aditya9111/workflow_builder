"""Tests for agent context sizing (agentContextConfig / context_prep)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

_root = Path(__file__).resolve().parents[1]
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from models.workflow_schema import AgentContextConfig, NodeConfig
from nodes.context_prep import prepare_agent_context


def _agent_node(**kwargs: object) -> NodeConfig:
    base = {
        "id": "agent-1",
        "type": "agentNode",
        "customAgentConfig": {
            "role": "r",
            "goal": "g",
            "taskDescription": "t",
            "expectedOutput": "e",
        },
    }
    base.update(kwargs)
    return NodeConfig(**base)


def test_direct_no_cap_unchanged() -> None:
    async def _run() -> None:
        node = _agent_node()
        raw = "hello " * 100
        text, meta, rq = await prepare_agent_context(
            node, raw, {"n1": raw}, rag_enabled=False
        )
        assert text == raw
        assert meta["context_strategy"] == "direct"
        assert meta["context_original_chars"] == len(raw)
        assert meta["context_final_chars"] == len(raw)
        assert rq is None

    asyncio.run(_run())


def test_direct_soft_truncate() -> None:
    async def _run() -> None:
        node = _agent_node(
            agentContextConfig=AgentContextConfig(
                contextStrategy="direct",
                contextMaxChars=20,
            )
        )
        raw = "x" * 100
        text, meta, rq = await prepare_agent_context(
            node, raw, {"n1": raw}, rag_enabled=False
        )
        assert len(text) <= 120
        assert meta["context_truncated"] is True
        assert "[truncated" in text.lower()
        assert rq is None

    asyncio.run(_run())


def test_truncate_strategy() -> None:
    async def _run() -> None:
        node = _agent_node(
            agentContextConfig=AgentContextConfig(
                contextStrategy="truncate",
                contextMaxChars=10,
            )
        )
        raw = "abcdefghijklmnop"
        text, meta, rq = await prepare_agent_context(
            node, raw, {"n1": raw}, rag_enabled=False
        )
        assert text.startswith("abcdefghij")
        assert meta["context_truncated"] is True
        assert rq is None

    asyncio.run(_run())


def test_summarize_then_pass_calls_llm() -> None:
    async def _run() -> None:
        node = _agent_node(
            agentContextConfig=AgentContextConfig(
                contextStrategy="summarize_then_pass",
                contextMaxChars=50,
            )
        )
        raw = "word " * 30  # > 50 chars
        with patch(
            "nodes.context_prep.ainvoke_chat_with_usage",
            new_callable=AsyncMock,
        ) as mock_llm:
            mock_llm.return_value = ("short summary", None)
            text, meta, rq = await prepare_agent_context(
                node, raw, {"n1": raw}, rag_enabled=False
            )
        mock_llm.assert_called_once()
        assert text == "short summary"
        assert meta["context_summarized"] is True
        assert rq is None

    asyncio.run(_run())


def test_retrieve_topk_sets_query_and_excerpt() -> None:
    async def _run() -> None:
        node = _agent_node(
            agentContextConfig=AgentContextConfig(
                contextStrategy="retrieve_topk",
                contextMaxChars=100,
            )
        )
        raw = "upstream context body " * 20
        up = {"input": "q1", "extra": "q2"}
        text, meta, rq = await prepare_agent_context(
            node, raw, up, rag_enabled=True
        )
        assert rq is not None
        assert "q1" in rq and "q2" in rq
        assert "[Context strategy: retrieve_topk]" in text
        assert meta["context_rag_query_chars"] == len(rq)
        assert meta["context_truncated"] is True

    asyncio.run(_run())


def test_retrieve_topk_fallback_without_rag() -> None:
    async def _run() -> None:
        node = _agent_node(
            agentContextConfig=AgentContextConfig(
                contextStrategy="retrieve_topk",
                contextMaxChars=50,
            )
        )
        raw = "z" * 200
        text, meta, rq = await prepare_agent_context(
            node, raw, {"n1": raw}, rag_enabled=False
        )
        assert rq is None
        assert meta["context_rag_query_chars"] is None
        assert len(text) < len(raw)
        assert meta["context_truncated"] is True

    asyncio.run(_run())
