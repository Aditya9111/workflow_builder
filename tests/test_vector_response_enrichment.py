from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


@pytest.mark.asyncio
async def test_vector_client_enriches_docs_with_rank_and_citation(monkeypatch: Any) -> None:
    import vector_client as vc

    class _Store:
        async def similarity_search(self, query: str, k: int = 4, **kwargs: Any) -> list[dict[str, Any]]:
            _ = query, k, kwargs
            return [
                {"text": "db timeout error", "metadata": {"source_path": "db.py"}, "score": 0.82},
                {"text": "config missing", "metadata": {"source_path": "cfg.yaml"}, "score": 0.41},
            ]

    monkeypatch.setattr(vc, "get_vector_store", lambda: _Store())
    monkeypatch.setattr(
        vc,
        "get_settings",
        lambda: SimpleNamespace(
            rag_min_score=0.0,
            rag_max_per_source=0,
            rag_dedupe_exact=True,
            rag_hybrid_lexical=False,
            rag_rerank_enabled=False,
            rag_mmr_enabled=False,
            rag_mmr_lambda=0.7,
            rag_rrf_k=60,
            rag_max_context_chars=0,
        ),
    )

    docs = await vc.retrieve_texts(collection="c1", query="db timeout", top_k=2)
    assert len(docs) == 2
    assert docs[0]["rank"] == 1
    assert docs[0]["citation_id"] == "doc_1"
    assert docs[0]["reason"] == "semantic"
    assert "retrieval_telemetry" in docs[0]


@pytest.mark.asyncio
async def test_vector_client_hybrid_lexical_changes_reason(monkeypatch: Any) -> None:
    import vector_client as vc

    class _Store:
        async def similarity_search(self, query: str, k: int = 4, **kwargs: Any) -> list[dict[str, Any]]:
            _ = query, k, kwargs
            return [
                {"text": "error ECONNREFUSED on postgres", "metadata": {}, "score": 0.4},
                {"text": "generic infra issue", "metadata": {}, "score": 0.6},
            ]

    monkeypatch.setattr(vc, "get_vector_store", lambda: _Store())
    monkeypatch.setattr(
        vc,
        "get_settings",
        lambda: SimpleNamespace(
            rag_min_score=0.0,
            rag_max_per_source=0,
            rag_dedupe_exact=True,
            rag_hybrid_lexical=True,
            rag_rerank_enabled=False,
            rag_mmr_enabled=False,
            rag_mmr_lambda=0.7,
            rag_rrf_k=60,
            rag_max_context_chars=0,
        ),
    )

    docs = await vc.retrieve_texts(collection="c1", query="ECONNREFUSED postgres", top_k=2)
    assert len(docs) == 2
    assert docs[0]["reason"] == "semantic+lexical"
    assert "rrf_score" in docs[0]


@pytest.mark.asyncio
async def test_agent_node_formats_rag_header_with_score_and_citation(monkeypatch: Any) -> None:
    import nodes.agent_node as an

    async def _fake_retrieve_texts(**_: Any) -> list[dict[str, Any]]:
        return [
            {
                "text": "relevant snippet",
                "metadata": {"source_path": "src/db.py"},
                "score": 0.87,
                "citation_id": "doc_1",
                "reason": "semantic",
            }
        ]

    captured: dict[str, str] = {}

    async def _fake_chat(system_prompt: str, user_message: str) -> tuple[str, Any]:
        captured["system"] = system_prompt
        captured["context"] = user_message
        return "ok", SimpleNamespace()

    monkeypatch.setattr(an, "retrieve_texts", _fake_retrieve_texts)
    monkeypatch.setattr(an, "ainvoke_chat_with_usage", _fake_chat)

    node = an.NodeConfig(
        id="agent-1",
        type="agentNode",
        data={
            "customAgentConfig": {
                "role": "RCA analyst",
                "goal": "Classify",
                "taskDescription": "Do RCA",
                "expectedOutput": "Output",
                "verbose": False,
            },
            "agentRagConfig": {
                "enabled": True,
                "collection": "rca",
                "topK": 4,
                "querySource": "upstream",
            },
            "csvContextConfig": {"useCSVContext": False},
        },
    )

    out = await an.AgentNodeExecutor().execute(node, {"in": "error log"})
    assert out == "ok"
    assert "[RAG DOC 1] source=src/db.py score=0.870 citation=doc_1 reason=semantic" in captured["context"]
    assert "[RAG CONTRACT]" in captured["context"]


@pytest.mark.asyncio
async def test_faiss_store_dedupe_and_per_source_diversity(monkeypatch: Any) -> None:
    import numpy as np
    import vectorstore.faiss_store as fs

    class _Idx:
        ntotal = 4

        def search(self, q: Any, k: int) -> tuple[Any, Any]:
            _ = q, k
            # idx 0 and 1 duplicate text; idx 2 same source as idx 0.
            return (
                np.array([[0.91, 0.90, 0.85, 0.80]], dtype="float32"),
                np.array([[0, 1, 2, 3]], dtype="int64"),
            )

    st = fs.FaissVectorStore(settings=SimpleNamespace(
        openai_api_key="",
        vector_store_location="local",
        vector_store_local_dir="./vector_index",
        vector_store_s3_prefix="vector-indexes",
        s3_bucket="",
        aws_region="us-east-1",
    ))
    st._indexes["c1"] = _Idx()  # type: ignore[assignment]
    st._metadatas["c1"] = [
        {"text": "dup", "metadata": {"source_path": "a.py"}},
        {"text": "dup", "metadata": {"source_path": "b.py"}},
        {"text": "another from a", "metadata": {"source_path": "a.py"}},
        {"text": "third", "metadata": {"source_path": "c.py"}},
    ]
    st._embeddings = SimpleNamespace(embed_query=lambda _: [1.0] * 1536)

    docs = await st.similarity_search(
        "q",
        k=3,
        collection="c1",
        dedupe_exact=True,
        max_per_source=1,
        fetch_k=4,
    )
    assert len(docs) == 2
    texts = [d["text"] for d in docs]
    assert "dup" in texts
    assert "third" in texts


@pytest.mark.asyncio
async def test_vector_client_applies_context_budget(monkeypatch: Any) -> None:
    import vector_client as vc

    class _Store:
        async def similarity_search(self, query: str, k: int = 4, **kwargs: Any) -> list[dict[str, Any]]:
            _ = query, k, kwargs
            return [
                {"text": "A" * 40, "metadata": {"source_path": "a.py"}, "score": 0.9},
                {"text": "B" * 40, "metadata": {"source_path": "b.py"}, "score": 0.8},
            ]

    monkeypatch.setattr(vc, "get_vector_store", lambda: _Store())
    monkeypatch.setattr(
        vc,
        "get_settings",
        lambda: SimpleNamespace(
            rag_min_score=0.0,
            rag_max_per_source=0,
            rag_dedupe_exact=True,
            rag_hybrid_lexical=False,
            rag_rerank_enabled=False,
            rag_mmr_enabled=False,
            rag_mmr_lambda=0.7,
            rag_rrf_k=60,
            rag_max_context_chars=50,
        ),
    )

    docs = await vc.retrieve_texts(collection="c1", query="q", top_k=2)
    assert len(docs) == 1


def test_rag_eval_script_metrics(tmp_path: Any) -> None:
    from scripts.rag_eval import evaluate

    golden = tmp_path / "golden.jsonl"
    preds = tmp_path / "preds.jsonl"
    golden.write_text(
        "\n".join(
            [
                '{"id":"1","expected_category":"database_error","gold_terms":["postgres"]}',
                '{"id":"2","expected_category":"configuration_error","gold_terms":["DATABASE_URL"]}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    preds.write_text(
        "\n".join(
            [
                '{"id":"1","predicted_category":"database_error","answer":"postgres timeout","citations":["doc_1"]}',
                '{"id":"2","predicted_category":"unknown","answer":"insufficient evidence","citations":[]}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    m = evaluate(golden, preds)
    assert m["total"] == 2.0
    assert m["category_acc"] == 0.5
