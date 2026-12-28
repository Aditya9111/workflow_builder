from __future__ import annotations

import re
from typing import Any, Dict, List

from config import get_settings
from vectorstore.factory import get_vector_store


async def ingest_texts(
    *,
    collection: str,
    texts: List[str],
    metadatas: List[Dict[str, Any]] | None = None,
) -> int:
    """Embed and store a batch of texts in the configured vector store.

    Returns the number of chunks ingested.
    """
    if not texts:
        return 0
    store = get_vector_store()
    await store.add_texts(texts=texts, metadatas=metadatas, collection=collection)
    return len(texts)


async def retrieve_texts(
    *,
    collection: str,
    query: str,
    top_k: int = 4,
    min_score: float | None = None,
    max_per_source: int | None = None,
    dedupe_exact: bool | None = None,
    hybrid_lexical: bool | None = None,
    rerank_enabled: bool | None = None,
    mmr_enabled: bool | None = None,
    mmr_lambda: float | None = None,
    rrf_k: int | None = None,
    max_context_chars: int | None = None,
    fetch_k: int | None = None,
) -> List[Dict[str, Any]]:
    """Retrieve top_k relevant documents for query from a collection.

    Each document has keys: {"text": str, "metadata": dict}.
    """
    if not query:
        return []
    settings = get_settings()
    effective_min_score = settings.rag_min_score if min_score is None else float(min_score)
    effective_max_per_source = (
        settings.rag_max_per_source if max_per_source is None else int(max_per_source)
    )
    effective_dedupe_exact = (
        settings.rag_dedupe_exact if dedupe_exact is None else bool(dedupe_exact)
    )
    effective_hybrid_lexical = (
        settings.rag_hybrid_lexical if hybrid_lexical is None else bool(hybrid_lexical)
    )
    effective_rerank_enabled = (
        settings.rag_rerank_enabled if rerank_enabled is None else bool(rerank_enabled)
    )
    effective_mmr_enabled = settings.rag_mmr_enabled if mmr_enabled is None else bool(mmr_enabled)
    effective_mmr_lambda = settings.rag_mmr_lambda if mmr_lambda is None else float(mmr_lambda)
    effective_rrf_k = settings.rag_rrf_k if rrf_k is None else int(rrf_k)
    effective_max_context_chars = (
        settings.rag_max_context_chars if max_context_chars is None else int(max_context_chars)
    )
    effective_fetch_k = int(fetch_k or 0)
    if effective_fetch_k <= 0:
        effective_fetch_k = max(int(top_k), int(top_k) * 3)

    store = get_vector_store()
    # Dense branch candidates (broader pull; apply post-fusion filtering downstream).
    dense_docs = await store.similarity_search(
        query,
        k=effective_fetch_k,
        collection=collection,
        min_score=0.0,
        max_per_source=0,
        dedupe_exact=False,
        fetch_k=effective_fetch_k,
    )
    candidate_count = len(dense_docs)
    docs = dense_docs

    # Phase 2: hybrid lexical + RRF fusion over same candidate pool.
    if effective_hybrid_lexical and docs:
        q_tokens = _tokenize(query)
        lexical_ranked: list[dict[str, Any]] = []
        for d in dense_docs:
            dt = str(d.get("text", ""))
            overlap = _jaccard(q_tokens, _tokenize(dt))
            nd = dict(d)
            nd["lexical_overlap"] = overlap
            lexical_ranked.append(nd)
        lexical_ranked.sort(key=lambda x: float(x.get("lexical_overlap", 0.0)), reverse=True)
        docs = _rrf_fuse(dense_docs, lexical_ranked, k=effective_rrf_k)

    docs = _post_filter_docs(
        docs,
        min_score=effective_min_score,
        max_per_source=effective_max_per_source,
        dedupe_exact=effective_dedupe_exact,
        top_k=effective_fetch_k,
    )

    if effective_mmr_enabled and docs:
        docs = _mmr_select(
            query=query,
            docs=docs,
            top_k=min(top_k, len(docs)),
            lambda_mult=effective_mmr_lambda,
        )
    else:
        docs = docs[:top_k]

    if effective_rerank_enabled and docs:
        docs = _maybe_rerank(query=query, docs=docs, top_k=top_k)

    docs = _apply_context_budget(docs, max_chars=effective_max_context_chars)

    scores = [float(d.get("score", 0.0)) for d in docs]
    avg_score = (sum(scores) / len(scores)) if scores else 0.0
    min_score_out = min(scores) if scores else 0.0
    max_score_out = max(scores) if scores else 0.0
    for i, d in enumerate(docs, start=1):
        d["rank"] = i
        d.setdefault("citation_id", f"doc_{i}")
        if effective_hybrid_lexical:
            d.setdefault("reason", "rrf_hybrid")
        else:
            d.setdefault("reason", "semantic")
        d["retrieval_telemetry"] = {
            "candidate_count": candidate_count,
            "returned_count": len(docs),
            "collection": collection,
            "avg_score": round(avg_score, 4),
            "min_score": round(min_score_out, 4),
            "max_score": round(max_score_out, 4),
            "hybrid_lexical": effective_hybrid_lexical,
            "mmr_enabled": effective_mmr_enabled,
            "rerank_enabled": effective_rerank_enabled,
        }
    return docs


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-zA-Z0-9_]+", (text or "").lower()) if len(t) > 1}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a.intersection(b))
    union = len(a.union(b))
    if union == 0:
        return 0.0
    return float(inter) / float(union)


def _maybe_rerank(*, query: str, docs: List[Dict[str, Any]], top_k: int) -> List[Dict[str, Any]]:
    # Hook point for a future cross-encoder/LLM reranker.
    # Keep deterministic fallback today: preserve current ordering.
    _ = query
    return docs[:top_k]


def _rrf_fuse(
    dense_docs: List[Dict[str, Any]],
    lexical_docs: List[Dict[str, Any]],
    *,
    k: int = 60,
) -> List[Dict[str, Any]]:
    def _key(d: Dict[str, Any]) -> str:
        meta = d.get("metadata", {}) or {}
        return f"{meta.get('source_path','')}|{meta.get('source_node_id','')}|{d.get('text','')}"

    by_key: dict[str, Dict[str, Any]] = {}
    scores: dict[str, float] = {}
    for rank, d in enumerate(dense_docs, start=1):
        key = _key(d)
        by_key[key] = d
        scores[key] = scores.get(key, 0.0) + (1.0 / (k + rank))
    for rank, d in enumerate(lexical_docs, start=1):
        key = _key(d)
        by_key.setdefault(key, d)
        scores[key] = scores.get(key, 0.0) + (1.0 / (k + rank))

    ordered = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    out: list[dict[str, Any]] = []
    for key, fused_score in ordered:
        d = dict(by_key[key])
        d["rrf_score"] = fused_score
        out.append(d)
    return out


def _post_filter_docs(
    docs: List[Dict[str, Any]],
    *,
    min_score: float,
    max_per_source: int,
    dedupe_exact: bool,
    top_k: int,
) -> List[Dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen_texts: set[str] = set()
    per_source: dict[str, int] = {}
    for d in docs:
        score = float(d.get("score", 0.0))
        if score < float(min_score or 0.0):
            continue
        txt = str(d.get("text", ""))
        if dedupe_exact:
            if txt in seen_texts:
                continue
            seen_texts.add(txt)
        meta = d.get("metadata", {}) or {}
        src = str(meta.get("source_path") or meta.get("source_node_id") or meta.get("workflow_node_id") or "unknown")
        if int(max_per_source or 0) > 0 and per_source.get(src, 0) >= int(max_per_source):
            continue
        per_source[src] = per_source.get(src, 0) + 1
        out.append(dict(d))
        if len(out) >= top_k:
            break
    return out


def _mmr_select(
    *,
    query: str,
    docs: List[Dict[str, Any]],
    top_k: int,
    lambda_mult: float = 0.7,
) -> List[Dict[str, Any]]:
    if not docs or top_k <= 0:
        return []
    lambda_mult = max(0.0, min(1.0, float(lambda_mult)))
    q_tokens = _tokenize(query)
    token_sets = [_tokenize(str(d.get("text", ""))) for d in docs]
    selected_idxs: list[int] = []
    candidates = set(range(len(docs)))

    while candidates and len(selected_idxs) < top_k:
        best_idx = None
        best_val = None
        for i in candidates:
            relevance = float(docs[i].get("score", 0.0))
            sim_q = _jaccard(q_tokens, token_sets[i])
            if not selected_idxs:
                mmr_val = (lambda_mult * relevance) + ((1.0 - lambda_mult) * sim_q)
            else:
                redundancy = max(_jaccard(token_sets[i], token_sets[j]) for j in selected_idxs)
                mmr_val = (lambda_mult * relevance) - ((1.0 - lambda_mult) * redundancy)
            if best_val is None or mmr_val > best_val:
                best_val = mmr_val
                best_idx = i
        if best_idx is None:
            break
        selected_idxs.append(best_idx)
        candidates.remove(best_idx)

    return [dict(docs[i]) for i in selected_idxs]


def _apply_context_budget(docs: List[Dict[str, Any]], *, max_chars: int) -> List[Dict[str, Any]]:
    limit = int(max_chars or 0)
    if limit <= 0:
        return docs
    out: list[dict[str, Any]] = []
    used = 0
    for d in docs:
        txt = str(d.get("text", ""))
        if used + len(txt) > limit:
            break
        out.append(d)
        used += len(txt)
    return out

