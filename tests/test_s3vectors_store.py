from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


@pytest.mark.asyncio
async def test_s3vectors_store_add_texts_puts_vectors_with_collection_and_text(monkeypatch: Any) -> None:
    import vectorstore.s3vectors_store as mod

    captured: dict[str, Any] = {}

    class _FakeClient:
        def put_vectors(self, **kwargs: Any) -> dict[str, Any]:
            captured["put"] = kwargs
            return {}

    monkeypatch.setattr(mod.boto3, "client", lambda service, **_: _FakeClient())

    st = mod.S3VectorsVectorStore(
        settings=SimpleNamespace(
            openai_api_key="k",
            aws_region="us-east-1",
            s3vectors_bucket_name="vb",
            s3vectors_index_name="idx",
            s3vectors_collection_metadata_key="collection",
        )
    )
    st._embeddings = SimpleNamespace(  # type: ignore[assignment]
        embed_documents=lambda texts: [[1.0, 0.0], [0.0, 2.0]],
    )

    ids = await st.add_texts(
        collection="c1",
        texts=["t1", "t2"],
        metadatas=[{"source_path": "a.py"}, {"source_path": "b.py"}],
    )

    assert len(ids) == 2
    assert ids[0].startswith("c1:")
    assert captured["put"]["vectorBucketName"] == "vb"
    assert captured["put"]["indexName"] == "idx"
    vecs = captured["put"]["vectors"]
    assert vecs[0]["metadata"]["collection"] == "c1"
    assert vecs[0]["metadata"]["text"] == "t1"
    assert vecs[0]["metadata"]["source_path"] == "a.py"
    assert "float32" in vecs[0]["data"]


@pytest.mark.asyncio
async def test_s3vectors_store_similarity_search_maps_distance_to_score(monkeypatch: Any) -> None:
    import vectorstore.s3vectors_store as mod

    class _FakeClient:
        def query_vectors(self, **kwargs: Any) -> dict[str, Any]:
            assert kwargs["filter"] == {"collection": "c1"}
            assert kwargs["returnMetadata"] is True
            assert kwargs["returnDistance"] is True
            return {
                "distanceMetric": "cosine",
                "vectors": [
                    {
                        "key": "v1",
                        "distance": 0.2,
                        "metadata": {"collection": "c1", "text": "hello", "source_path": "x.py"},
                    },
                    {
                        "key": "v2",
                        "distance": 0.9,
                        "metadata": {"collection": "c1", "text": "bye", "source_path": "y.py"},
                    },
                ],
            }

    monkeypatch.setattr(mod.boto3, "client", lambda service, **_: _FakeClient())

    st = mod.S3VectorsVectorStore(
        settings=SimpleNamespace(
            openai_api_key="k",
            aws_region="us-east-1",
            s3vectors_bucket_name="vb",
            s3vectors_index_name="idx",
            s3vectors_collection_metadata_key="collection",
        )
    )
    st._embeddings = SimpleNamespace(  # type: ignore[assignment]
        embed_query=lambda _: [1.0, 0.0],
    )

    docs = await st.similarity_search(
        "q",
        k=2,
        collection="c1",
        fetch_k=2,
    )
    assert [d["text"] for d in docs] == ["hello", "bye"]
    assert docs[0]["score"] == pytest.approx(0.8)
    assert docs[1]["score"] == pytest.approx(0.1)
    assert docs[0]["metadata"] == {"source_path": "x.py"}

