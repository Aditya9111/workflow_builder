from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List
from types import SimpleNamespace

import pytest

from models.workflow_schema import NodeConfig
from nodes.rag_ingest_node import RagIngestNodeExecutor


class InMemoryVectorStore:
    def __init__(self) -> None:
        self.texts: List[str] = []
        self.metadatas: List[Dict[str, Any]] = []

    async def add_texts(
        self,
        *,
        texts: List[str],
        metadatas: List[Dict[str, Any]] | None = None,
        collection: str = "default",
    ) -> List[str]:
        self.texts.extend(texts)
        if metadatas:
            self.metadatas.extend(metadatas)
        return [f"{collection}:{i}" for i in range(len(texts))]

    async def similarity_search(
        self,
        query: str,
        k: int = 4,
        *,
        collection: str = "default",
        **_: Any,
    ) -> List[Dict[str, Any]]:
        # Very naive: just return first k texts regardless of query.
        out: List[Dict[str, Any]] = []
        for t in self.texts[:k]:
            out.append({"text": t, "metadata": {"collection": collection}})
        return out


@pytest.mark.asyncio
async def test_rag_ingest_and_vector_client_retrieve(monkeypatch: Any) -> None:
    store = InMemoryVectorStore()

    # Monkeypatch the vector_client to return our in-memory store.
    import vector_client

    monkeypatch.setattr(vector_client, "get_vector_store", lambda: store)

    # Ingest node
    ingest_node = NodeConfig(
        id="ragIngestNode-test",
        type="ragIngestNode",
        data={
            "ragIngestConfig": {
                "collection": "test_collection",
                "chunkSize": 10,
                "chunkOverlap": 0,
                "metadata": {},
            }
        },
    )

    ingest_executor = RagIngestNodeExecutor()
    text = "hello world this is a rag test"
    msg = await ingest_executor.execute(ingest_node, {"input-node": text})
    assert "ingested" in msg
    assert store.texts  # some chunks stored

    # Direct retrieve via vector_client (which uses our in-memory store)
    from vector_client import retrieve_texts

    docs = await retrieve_texts(collection="test_collection", query="hello", top_k=2)
    assert len(docs) == 2


@pytest.mark.asyncio
async def test_rag_ingest_records_collection_usage_when_db_enabled(
    monkeypatch: Any,
) -> None:
    store = InMemoryVectorStore()

    import vector_client

    monkeypatch.setattr(vector_client, "get_vector_store", lambda: store)

    # Enable DB path for rag usage logging.
    import nodes.rag_ingest_node as rag_mod

    monkeypatch.setattr(
        rag_mod,
        "get_settings",
        lambda: SimpleNamespace(
            database_url="postgres://example",
            state_backend="postgres",
            s3_bucket="",
            aws_region="us-east-1",
        ),
    )

    calls: list[dict[str, Any]] = []

    def _fake_upsert(**kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(rag_mod, "upsert_rag_collection_usage", _fake_upsert)

    ingest_node = NodeConfig(
        id="ragIngestNode-db",
        type="ragIngestNode",
        data={
            "ragIngestConfig": {
                "collection": "owner_collection",
                "chunkSize": 8,
                "chunkOverlap": 0,
                "metadata": {},
            }
        },
    )
    setattr(ingest_node, "workflow_id", "wf-1")
    setattr(ingest_node, "run_id", "run-1")

    ingest_executor = RagIngestNodeExecutor()
    text = "abcdefgh12345678"
    msg = await ingest_executor.execute(ingest_node, {"input-node": text})
    assert "ingested" in msg
    assert calls, "Expected repository upsert call for workflow_rag_collection_usages"
    call = calls[0]
    assert call["workflow_id"] == "wf-1"
    assert call["run_id"] == "run-1"
    assert call["node_id"] == "ragIngestNode-db"
    assert call["collection"] == "owner_collection"


@pytest.mark.asyncio
async def test_rag_ingest_local_dir_corpus_mode_records_source_metadata(
    monkeypatch: Any, tmp_path: Path
) -> None:
    store = InMemoryVectorStore()
    import vector_client

    monkeypatch.setattr(vector_client, "get_vector_store", lambda: store)

    corpus = tmp_path / "repo"
    (corpus / "src").mkdir(parents=True)
    (corpus / ".git").mkdir(parents=True)
    (corpus / "src" / "a.py").write_text("print('a')\n", encoding="utf-8")
    (corpus / "README.md").write_text("hello docs\n", encoding="utf-8")
    (corpus / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (corpus / "bin.dat").write_bytes(b"\x00\x01\x02")

    node = NodeConfig(
        id="ragIngestNode-corpus",
        type="ragIngestNode",
        data={
            "ragIngestConfig": {
                "collection": "code_collection",
                "corpusMode": "local_dir",
                "corpusPath": str(corpus),
                "includeExtensions": [".py", ".md", ".txt"],
                "excludeGlobs": ["**/.git/**"],
                "chunkSize": 1000,
                "chunkOverlap": 0,
                "metadata": {"repo": "demo"},
            }
        },
    )

    msg = await RagIngestNodeExecutor().execute(node, {})
    assert "ingested" in msg
    assert store.texts
    assert store.metadatas
    source_paths = {m.get("source_path") for m in store.metadatas}
    assert "src/a.py" in source_paths
    assert "README.md" in source_paths
    assert not any(".git/" in str(p) for p in source_paths)
    assert all(m.get("source_kind") == "corpus" for m in store.metadatas)
    assert all(m.get("repo") == "demo" for m in store.metadatas)


@pytest.mark.asyncio
async def test_rag_ingest_local_zip_skips_zip_slip_entries(
    monkeypatch: Any, tmp_path: Path
) -> None:
    import zipfile
    import vector_client

    store = InMemoryVectorStore()
    monkeypatch.setattr(vector_client, "get_vector_store", lambda: store)

    zpath = tmp_path / "repo.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("../evil.py", "print('evil')")
        zf.writestr("/abs.py", "print('abs')")
        zf.writestr("safe/main.py", "print('safe')")

    node = NodeConfig(
        id="ragIngestNode-zip",
        type="ragIngestNode",
        data={
            "ragIngestConfig": {
                "collection": "zip_collection",
                "corpusMode": "local_zip",
                "corpusPath": str(zpath),
                "includeExtensions": [".py"],
                "chunkSize": 1000,
                "chunkOverlap": 0,
                "metadata": {},
            }
        },
    )

    msg = await RagIngestNodeExecutor().execute(node, {})
    assert "ingested" in msg
    source_paths = {m.get("source_path") for m in store.metadatas}
    assert source_paths == {"safe/main.py"}


@pytest.mark.asyncio
async def test_rag_ingest_local_dir_respects_max_files_limit(
    monkeypatch: Any, tmp_path: Path
) -> None:
    store = InMemoryVectorStore()
    import vector_client

    monkeypatch.setattr(vector_client, "get_vector_store", lambda: store)

    corpus = tmp_path / "repo"
    corpus.mkdir(parents=True)
    (corpus / "a.py").write_text("print('a')\n", encoding="utf-8")
    (corpus / "b.py").write_text("print('b')\n", encoding="utf-8")

    node = NodeConfig(
        id="ragIngestNode-limit",
        type="ragIngestNode",
        data={
            "ragIngestConfig": {
                "collection": "limit_collection",
                "corpusMode": "local_dir",
                "corpusPath": str(corpus),
                "includeExtensions": [".py"],
                "maxFiles": 1,
                "chunkSize": 1000,
                "chunkOverlap": 0,
                "metadata": {},
            }
        },
    )

    with pytest.raises(ValueError, match="maxFiles"):
        await RagIngestNodeExecutor().execute(node, {})

