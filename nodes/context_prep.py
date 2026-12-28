"""Agent context sizing strategies (soft budget before RAG / LLM)."""

from __future__ import annotations

import logging
from typing import Any

from llm import ainvoke_chat_with_usage
from models.workflow_schema import NodeConfig
from observability.context import set_context_prep_meta
from observability.structured_log import workflow_event

logger = logging.getLogger(__name__)

DEFAULT_SUMMARIZE_BUDGET = 8000
MAX_RETRIEVAL_QUERY_CHARS = 32000
MAX_INPUT_TO_SUMMARIZER = 400_000

_SUMMARY_SYSTEM = (
    "You compress long documents into a concise factual summary for downstream agents. "
    "Preserve numbers, names, entities, dates, and critical constraints. "
    "Target: at most 4000 characters. Use bullet points. Do not invent facts."
)


def _truncate_soft(text: str, max_chars: int) -> tuple[str, bool]:
    if max_chars <= 0 or len(text) <= max_chars:
        return text, False
    return text[:max_chars] + "\n\n[truncated: contextMaxChars]", True


def _get_strategy_and_budget(node: NodeConfig) -> tuple[str, int]:
    cfg = getattr(node, "agentContextConfig", None)
    if cfg is None:
        return "direct", 0
    strategy = getattr(cfg, "contextStrategy", "direct") or "direct"
    max_c = int(getattr(cfg, "contextMaxChars", 0) or 0)
    return strategy, max_c


async def prepare_agent_context(
    node: NodeConfig,
    raw_context: str,
    upstream_outputs: dict[str, str],
    *,
    rag_enabled: bool,
) -> tuple[str, dict[str, Any], str | None]:
    """Return (context_for_llm, meta, optional_rag_query_override).

    ``optional_rag_query_override`` is set for ``retrieve_topk`` when RAG is enabled
    so retrieval uses the full upstream text (capped) while the base prompt stays small.
    """
    set_context_prep_meta(None)
    strategy, max_c = _get_strategy_and_budget(node)

    meta: dict[str, Any] = {
        "context_strategy": strategy,
        "context_original_chars": len(raw_context),
        "context_truncated": False,
        "context_summarized": False,
        "context_rag_query_chars": None,
    }
    rag_query_override: str | None = None

    def _finish(text: str) -> tuple[str, dict[str, Any], str | None]:
        meta["context_final_chars"] = len(text)
        set_context_prep_meta(dict(meta))
        workflow_event("agent_context_prepared", node_id=node.id, **meta)
        return text, meta, rag_query_override

    if strategy == "direct":
        if max_c > 0:
            text, trunc = _truncate_soft(raw_context, max_c)
            meta["context_truncated"] = trunc
            return _finish(text)
        return _finish(raw_context)

    if strategy == "truncate":
        budget = max_c if max_c > 0 else 8000
        text, trunc = _truncate_soft(raw_context, budget)
        meta["context_truncated"] = trunc
        return _finish(text)

    if strategy == "summarize_then_pass":
        budget = max_c if max_c > 0 else DEFAULT_SUMMARIZE_BUDGET
        if len(raw_context) <= budget:
            return _finish(raw_context)
        chunk = raw_context[:MAX_INPUT_TO_SUMMARIZER]
        summary, _u = await ainvoke_chat_with_usage(_SUMMARY_SYSTEM, chunk)
        meta["context_summarized"] = True
        return _finish(summary)

    if strategy == "retrieve_topk":
        full_upstream = "\n\n".join(upstream_outputs.values())
        if len(full_upstream) > MAX_RETRIEVAL_QUERY_CHARS:
            rag_query_override = (
                full_upstream[:MAX_RETRIEVAL_QUERY_CHARS]
                + "\n\n[truncated: retrieval query]"
            )
        else:
            rag_query_override = full_upstream
        meta["context_rag_query_chars"] = len(rag_query_override)

        budget = max_c if max_c > 0 else 4000
        if rag_enabled:
            excerpt, trunc = _truncate_soft(raw_context, budget)
            meta["context_truncated"] = trunc
            header = (
                "[Context strategy: retrieve_topk]\n"
                "Upstream excerpt below; rely on RAG evidence appended by the system.\n\n"
            )
            text = header + excerpt
            return _finish(text)

        logger.warning(
            "agentNode %s: contextStrategy=retrieve_topk but agentRagConfig.enabled "
            "is false; falling back to truncate",
            node.id,
        )
        text, trunc = _truncate_soft(raw_context, budget if budget > 0 else 8000)
        meta["context_truncated"] = trunc
        rag_query_override = None
        meta["context_rag_query_chars"] = None
        return _finish(text)

    # Unknown strategy: behave as direct
    logger.warning(
        "agentNode %s: unknown contextStrategy %r; using direct",
        node.id,
        strategy,
    )
    return _finish(raw_context)
