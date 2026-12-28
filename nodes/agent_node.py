from __future__ import annotations

import logging

from llm import ainvoke_chat_with_usage
from llm.router import ainvoke_router_decision_with_usage
from models.workflow_schema import NodeConfig
from vector_client import retrieve_texts

from . import register_node
from .base import BaseNodeExecutor
from .context_prep import prepare_agent_context

logger = logging.getLogger(__name__)

FIELD_LABELS: dict[str, str] = {
    "role": "You are",
    "goal": "Your goal",
    "taskDescription": "Your task",
    "expectedOutput": "Expected output format",
}

# Markdown section titles when sectionedSystemPrompt is True.
SECTION_TITLES: dict[str, str] = {
    "role": "Role",
    "goal": "Goal",
    "taskDescription": "Task",
    "expectedOutput": "Expected output",
}

SKIP_FIELDS = frozenset({"verbose", "sectionedSystemPrompt"})
META_KEYS = frozenset({"systemPromptPrefix", "systemPromptSuffix"})


def build_system_prompt(config_dict: dict) -> str:
    """Build a system prompt dynamically from all YAML agent config fields.

    When ``sectionedSystemPrompt`` is True (default), each field is emitted under
    a ``##`` heading for readability. ``systemPromptPrefix`` / ``systemPromptSuffix``
    wrap the whole block. Unknown extra fields still appear as ``## key`` or
    ``Label: value`` depending on mode.
    """
    sectioned = bool(config_dict.get("sectionedSystemPrompt", True))
    prefix = (config_dict.get("systemPromptPrefix") or "").strip()
    suffix = (config_dict.get("systemPromptSuffix") or "").strip()

    parts: list[str] = []
    for key, value in config_dict.items():
        if key in SKIP_FIELDS or key in META_KEYS:
            continue
        if not value:
            continue
        if sectioned:
            title = SECTION_TITLES.get(key)
            if title:
                parts.append(f"## {title}\n{value}")
            else:
                parts.append(f"## {key}\n{value}")
        else:
            label = FIELD_LABELS.get(key, key)
            parts.append(f"{label}: {value}")

    body = "\n\n".join(parts)
    if prefix:
        body = f"{prefix}\n\n{body}" if body else prefix
    if suffix:
        body = f"{body}\n\n{suffix}" if body else suffix
    return body


def _build_context(node: NodeConfig, upstream_outputs: dict[str, str]) -> str:
    """Assemble input text from upstream outputs, respecting csvContextConfig."""
    parts = list(upstream_outputs.values())

    ctx_cfg = node.csvContextConfig
    if ctx_cfg:
        if ctx_cfg.maxContextRows and parts:
            lines = parts[0].splitlines()
            if len(lines) > ctx_cfg.maxContextRows:
                parts[0] = "\n".join(lines[: ctx_cfg.maxContextRows])

        if ctx_cfg.useCSVContext and ctx_cfg.customContextPrompt:
            parts.append(ctx_cfg.customContextPrompt)

    return "\n\n".join(parts)


@register_node("agentNode")
class AgentNodeExecutor(BaseNodeExecutor):
    """Runs a LangChain chain built from YAML agent configuration."""

    async def execute(
        self,
        node: NodeConfig,
        upstream_outputs: dict[str, str],
    ) -> str:
        agent_cfg = node.customAgentConfig
        if agent_cfg is None:
            raise ValueError(
                f"agentNode {node.id}: missing customAgentConfig"
            )

        system_prompt = build_system_prompt(agent_cfg.model_dump())
        raw_context = _build_context(node, upstream_outputs)
        verbose = agent_cfg.verbose

        logger.info("Running agent %s (role=%s)", node.id, agent_cfg.role)

        # Optional RAG retrieval
        rag_cfg = getattr(node, "agentRagConfig", None)
        rag_enabled = bool(rag_cfg and rag_cfg.enabled)
        context, _ctx_meta, rag_query_override = await prepare_agent_context(
            node,
            raw_context,
            upstream_outputs,
            rag_enabled=rag_enabled,
        )

        if rag_cfg and rag_cfg.enabled:
            collection = rag_cfg.collection or "default"
            top_k = rag_cfg.topK or 4
            source = (rag_cfg.querySource or "upstream").lower()

            if rag_query_override is not None:
                query = rag_query_override
            elif source == "static":
                query = rag_cfg.staticQuery or ""
            elif source == "agentfield" or source == "agent_field":
                field_name = rag_cfg.agentField or "goal"
                query = getattr(agent_cfg, field_name, "") or ""
            else:  # default: upstream
                query = "\n\n".join(upstream_outputs.values())

            if query:
                try:
                    docs = await retrieve_texts(
                        collection=collection,
                        query=query,
                        top_k=top_k,
                        min_score=getattr(rag_cfg, "minScore", 0.0),
                        max_per_source=getattr(rag_cfg, "maxPerSource", 0),
                        dedupe_exact=getattr(rag_cfg, "dedupeExact", True),
                        hybrid_lexical=getattr(rag_cfg, "hybridLexical", False),
                        rerank_enabled=getattr(rag_cfg, "rerankEnabled", False),
                        mmr_enabled=getattr(rag_cfg, "mmrEnabled", False),
                        mmr_lambda=getattr(rag_cfg, "mmrLambda", 0.7),
                        rrf_k=getattr(rag_cfg, "rrfK", 60),
                        max_context_chars=getattr(rag_cfg, "maxContextChars", 0),
                        fetch_k=getattr(rag_cfg, "fetchK", 0),
                    )
                except Exception as exc:  # pragma: no cover - defensive
                    logger.warning(
                        "agentNode %s: RAG retrieval failed: %s", node.id, exc
                    )
                    docs = []

                if docs:
                    max_doc_score = max(float(d.get("score", 0.0)) for d in docs)
                    require_citations = bool(getattr(rag_cfg, "requireCitations", True))
                    abstain_threshold = float(getattr(rag_cfg, "abstainThreshold", 0.25))
                    parts: list[str] = []
                    parts.append("[RAG CONTRACT]")
                    if require_citations:
                        parts.append(
                            "Use citation IDs from headers (citation=doc_n) in your answer when making claims."
                        )
                    parts.append(
                        "If evidence is weak or conflicting, state: insufficient evidence."
                    )
                    parts.append("")
                    for i, doc in enumerate(docs, start=1):
                        meta = doc.get("metadata", {}) or {}
                        source_id = (
                            meta.get("source_path")
                            or meta.get("source_node_id")
                            or meta.get(
                            "workflow_node_id"
                            )
                            or "unknown"
                        )
                        score = doc.get("score")
                        citation = doc.get("citation_id") or f"doc_{i}"
                        reason = doc.get("reason") or "semantic"
                        if score is None:
                            header = f"[RAG DOC {i}] source={source_id} citation={citation} reason={reason}"
                        else:
                            header = (
                                f"[RAG DOC {i}] source={source_id} "
                                f"score={float(score):.3f} citation={citation} reason={reason}"
                            )
                        parts.append(header)
                        parts.append(doc.get("text", ""))
                        parts.append("")
                    rag_block = "\n".join(parts).rstrip()
                    context = context + "\n\n" + rag_block
                    if max_doc_score < abstain_threshold:
                        context += (
                            "\n\n[RAG CONFIDENCE]\n"
                            f"Max retrieval score is {max_doc_score:.3f}, below threshold "
                            f"{abstain_threshold:.3f}. Prefer 'insufficient evidence' unless grounded."
                        )

        router_cfg = getattr(node, "agentRouterConfig", None)
        if (
            router_cfg
            and router_cfg.enabled
            and getattr(router_cfg, "outputMode", "structured") == "structured"
            and router_cfg.branches
        ):
            result, _u = await ainvoke_router_decision_with_usage(
                system_prompt,
                context,
                list(router_cfg.branches),
                router_cfg.multiSelectToken or "both",
            )
        else:
            result, _u = await ainvoke_chat_with_usage(system_prompt, context)

        if verbose:
            logger.info("Agent %s output (%d chars): %s…", node.id, len(result), result[:200])

        return result
