from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fastapi.testclient import TestClient

from api import app
from config import Settings


def _settings_for_local(tmp_path: Any, **kwargs: Any) -> Settings:
    vec = tmp_path / "vec"
    vec.mkdir(parents=True, exist_ok=True)
    base = {
        "vector_store_local_dir": str(vec),
        "vector_store_location": "local",
        "vector_store_backend": "faiss",
        "openai_api_key": "test-key",
    }
    base.update(kwargs)
    return Settings(**base)


def _seed_collection(
    vec_root: Any,
    name: str,
    *,
    meta_len: int,
    index_size: int = 10,
) -> None:
    d = vec_root / name
    d.mkdir(parents=True, exist_ok=True)
    meta = [{"text": f"x{i}", "metadata": {}} for i in range(meta_len)]
    (d / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")
    (d / "index.faiss").write_bytes(b"x" * index_size)


def test_list_collections_local_two_sorted_by_name(monkeypatch: Any, tmp_path: Any) -> None:
    import routes.rag_routes as rag_routes
    import vectorstore.factory as vs_factory

    s = _settings_for_local(tmp_path)
    vec = tmp_path / "vec"
    _seed_collection(vec, "zebra", meta_len=1, index_size=5)
    _seed_collection(vec, "alpha", meta_len=2, index_size=20)

    monkeypatch.setattr(rag_routes, "get_settings", lambda: s)
    monkeypatch.setattr(vs_factory, "get_settings", lambda: s)

    client = TestClient(app)
    resp = client.get("/rag/collections")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert body["backend"] == "faiss"
    assert body["location"] == "local"
    names = [c["name"] for c in body["collections"]]
    assert names == ["alpha", "zebra"]
    alpha = next(c for c in body["collections"] if c["name"] == "alpha")
    assert alpha["doc_count"] == 2
    assert alpha["location"] == "local"


def test_list_collections_skips_incomplete_dir(monkeypatch: Any, tmp_path: Any) -> None:
    import routes.rag_routes as rag_routes
    import vectorstore.factory as vs_factory

    s = _settings_for_local(tmp_path)
    vec = tmp_path / "vec"
    _seed_collection(vec, "ok", meta_len=1)
    bad = vec / "no_meta"
    bad.mkdir()
    (bad / "index.faiss").write_bytes(b"a")

    monkeypatch.setattr(rag_routes, "get_settings", lambda: s)
    monkeypatch.setattr(vs_factory, "get_settings", lambda: s)

    client = TestClient(app)
    resp = client.get("/rag/collections")
    assert resp.status_code == 200
    assert resp.json()["total"] == 1
    assert resp.json()["collections"][0]["name"] == "ok"


def test_list_collections_filter_q(monkeypatch: Any, tmp_path: Any) -> None:
    import routes.rag_routes as rag_routes
    import vectorstore.factory as vs_factory

    s = _settings_for_local(tmp_path)
    vec = tmp_path / "vec"
    _seed_collection(vec, "foo_bar", meta_len=1)
    _seed_collection(vec, "other", meta_len=1)

    monkeypatch.setattr(rag_routes, "get_settings", lambda: s)
    monkeypatch.setattr(vs_factory, "get_settings", lambda: s)

    client = TestClient(app)
    resp = client.get("/rag/collections", params={"q": "foo"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["collections"][0]["name"] == "foo_bar"


def test_list_collections_pagination(monkeypatch: Any, tmp_path: Any) -> None:
    import routes.rag_routes as rag_routes
    import vectorstore.factory as vs_factory

    s = _settings_for_local(tmp_path)
    vec = tmp_path / "vec"
    _seed_collection(vec, "a", meta_len=1)
    _seed_collection(vec, "b", meta_len=1)

    monkeypatch.setattr(rag_routes, "get_settings", lambda: s)
    monkeypatch.setattr(vs_factory, "get_settings", lambda: s)

    client = TestClient(app)
    resp = client.get("/rag/collections", params={"limit": 1, "offset": 1})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert len(body["collections"]) == 1
    assert body["collections"][0]["name"] == "b"


def test_list_collections_sort_size_desc(monkeypatch: Any, tmp_path: Any) -> None:
    import routes.rag_routes as rag_routes
    import vectorstore.factory as vs_factory

    s = _settings_for_local(tmp_path)
    vec = tmp_path / "vec"
    _seed_collection(vec, "small", meta_len=1, index_size=5)
    _seed_collection(vec, "big", meta_len=1, index_size=50)

    monkeypatch.setattr(rag_routes, "get_settings", lambda: s)
    monkeypatch.setattr(vs_factory, "get_settings", lambda: s)

    client = TestClient(app)
    resp = client.get(
        "/rag/collections",
        params={"sort": "size_bytes", "order": "desc"},
    )
    assert resp.status_code == 200
    names = [c["name"] for c in resp.json()["collections"]]
    assert names[0] == "big"


def test_list_collections_empty_root(monkeypatch: Any, tmp_path: Any) -> None:
    import routes.rag_routes as rag_routes
    import vectorstore.factory as vs_factory

    s = _settings_for_local(tmp_path)
    monkeypatch.setattr(rag_routes, "get_settings", lambda: s)
    monkeypatch.setattr(vs_factory, "get_settings", lambda: s)

    client = TestClient(app)
    resp = client.get("/rag/collections")
    assert resp.status_code == 200
    assert resp.json()["collections"] == []
    assert resp.json()["total"] == 0


def test_list_collections_s3_grouping(monkeypatch: Any, tmp_path: Any) -> None:
    import routes.rag_routes as rag_routes
    import vectorstore.factory as vs_factory
    import vectorstore.faiss_store as faiss_mod

    vec = tmp_path / "vec"
    vec.mkdir()
    s = Settings(
        vector_store_local_dir=str(vec),
        vector_store_location="s3",
        vector_store_backend="faiss",
        vector_store_s3_prefix="vector-indexes",
        s3_bucket="my-bucket",
        aws_region="us-east-1",
        openai_api_key="k",
    )

    t1 = datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    t2 = datetime(2024, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    class _FakeS3:
        def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
            assert kwargs["Bucket"] == "my-bucket"
            assert kwargs["Prefix"] == "vector-indexes/"
            return {
                "Contents": [
                    {
                        "Key": "vector-indexes/c1/index.faiss",
                        "Size": 100,
                        "LastModified": t1,
                    },
                    {
                        "Key": "vector-indexes/c1/metadata.json",
                        "Size": 40,
                        "LastModified": t2,
                    },
                    {
                        "Key": "vector-indexes/c2/index.faiss",
                        "Size": 10,
                        "LastModified": t1,
                    },
                ],
                "IsTruncated": False,
            }

    def _fake_client(service: str, **kw: Any) -> _FakeS3:
        assert service == "s3"
        return _FakeS3()

    monkeypatch.setattr(faiss_mod.boto3, "client", _fake_client)
    monkeypatch.setattr(rag_routes, "get_settings", lambda: s)
    monkeypatch.setattr(vs_factory, "get_settings", lambda: s)

    client = TestClient(app)
    resp = client.get("/rag/collections")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    by_name = {c["name"]: c for c in body["collections"]}
    assert by_name["c1"]["doc_count"] is None
    assert by_name["c1"]["size_bytes"] == 140
    assert by_name["c1"]["location"] == "s3"
    assert by_name["c2"]["size_bytes"] == 10
    assert by_name["c2"]["doc_count"] is None


def test_atlas_backend_returns_empty_collections(monkeypatch: Any, tmp_path: Any) -> None:
    import routes.rag_routes as rag_routes
    import vectorstore.factory as vs_factory

    vec = tmp_path / "vec"
    vec.mkdir()
    s = Settings(
        vector_store_local_dir=str(vec),
        vector_store_location="local",
        vector_store_backend="atlas",
        openai_api_key="k",
    )
    monkeypatch.setattr(rag_routes, "get_settings", lambda: s)
    monkeypatch.setattr(vs_factory, "get_settings", lambda: s)

    client = TestClient(app)
    resp = client.get("/rag/collections")
    assert resp.status_code == 200
    assert resp.json()["collections"] == []
    assert resp.json()["backend"] == "atlas"


def test_s3vectors_backend_lists_index_and_reports_s3_location(monkeypatch: Any, tmp_path: Any) -> None:
    import routes.rag_routes as rag_routes
    import vectorstore.factory as vs_factory

    vec = tmp_path / "vec"
    vec.mkdir()
    s = Settings(
        vector_store_local_dir=str(vec),
        vector_store_location="local",
        vector_store_backend="s3vectors",
        s3vectors_bucket_name="vb",
        s3vectors_index_name="idx",
        openai_api_key="k",
    )

    class _Store:
        async def list_collections(self) -> list[dict[str, Any]]:
            return [
                {
                    "name": "idx",
                    "doc_count": None,
                    "size_bytes": None,
                    "last_modified": "2026-01-01T00:00:00+00:00",
                    "location": "s3vectors",
                }
            ]

    monkeypatch.setattr(rag_routes, "get_settings", lambda: s)
    monkeypatch.setattr(vs_factory, "get_settings", lambda: s)
    monkeypatch.setattr(vs_factory, "get_vector_store", lambda: _Store())

    client = TestClient(app)
    resp = client.get("/rag/collections")
    assert resp.status_code == 200
    body = resp.json()
    assert body["backend"] == "s3vectors"
    assert body["location"] == "s3"
    assert body["total"] == 1
    assert body["collections"][0]["name"] == "idx"
