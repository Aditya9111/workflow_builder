from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import boto3
import faiss  # type: ignore
import numpy as np
from langchain_openai import OpenAIEmbeddings

from config import Settings, get_settings

logger = logging.getLogger(__name__)


class FaissVectorStore:
    """FAISS-based VectorStore with pluggable local/S3 persistence.

    - Uses OpenAI embeddings via langchain-openai.
    - Supports multiple logical collections; each collection has its own index.
    - Stores index/metadata either on local disk or in S3, based on settings.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        # Allow optional settings so callers can omit passing them explicitly.
        self._settings = settings or get_settings()
        # Explicitly pass API key from settings so we don't depend on process env.
        self._embeddings = OpenAIEmbeddings(
            openai_api_key=self._settings.openai_api_key
        )
        self._indexes: dict[str, faiss.IndexFlatIP] = {}
        self._metadatas: dict[str, list[Dict[str, Any]]] = {}

    # -- public API ---------------------------------------------------------

    async def add_texts(
        self,
        *,
        texts: list[str],
        metadatas: list[dict[str, Any]] | None = None,
        collection: str = "default",
    ) -> list[str]:
        if not texts:
            return []
        metadatas = metadatas or [{} for _ in texts]
        if len(metadatas) != len(texts):
            raise ValueError("metadatas length must match texts length")

        index = await self._get_or_load_index(collection)
        meta_list = self._metadatas.setdefault(collection, [])

        # Embed texts in a worker thread to avoid blocking the event loop.
        vectors = await asyncio.to_thread(self._embeddings.embed_documents, texts)
        vecs = np.array(vectors, dtype="float32")

        # Normalise for inner product similarity (cosine-like).
        faiss.normalize_L2(vecs)
        index.add(vecs)

        start_id = len(meta_list)
        for i, md in enumerate(metadatas):
            meta_list.append({"text": texts[i], "metadata": md})

        await self._persist_collection(collection)
        return [f"{collection}:{start_id + i}" for i in range(len(texts))]

    async def similarity_search(
        self,
        query: str,
        k: int = 4,
        *,
        collection: str = "default",
        min_score: float = 0.0,
        max_per_source: int = 0,
        dedupe_exact: bool = False,
        fetch_k: int = 0,
        **_: Any,
    ) -> list[dict[str, Any]]:
        if not query:
            return []
        index = await self._get_or_load_index(collection)
        meta_list = self._metadatas.get(collection, [])
        if index.ntotal == 0 or not meta_list:
            return []

        [vec] = await asyncio.to_thread(self._embeddings.embed_query, query)
        q = np.array([vec], dtype="float32")
        faiss.normalize_L2(q)

        k = min(k, index.ntotal)
        fetch_k = int(fetch_k or 0)
        if fetch_k <= 0:
            fetch_k = k
        fetch_k = min(fetch_k, index.ntotal)
        distances, indices = index.search(q, fetch_k)
        scored: list[dict[str, Any]] = []
        for rank_idx, idx in enumerate(indices[0], start=1):
            if idx < 0 or idx >= len(meta_list):
                continue
            entry = meta_list[idx]
            score = float(distances[0][rank_idx - 1])
            meta = entry.get("metadata", {}) or {}
            source_key = str(
                meta.get("source_path")
                or meta.get("source_node_id")
                or meta.get("workflow_node_id")
                or "unknown"
            )
            scored.append(
                {
                    "text": entry["text"],
                    "metadata": meta,
                    "score": score,
                    "rank": rank_idx,
                    "source_key": source_key,
                }
            )

        # Phase B quality passes: score filter, exact dedupe, per-source diversity.
        out: list[dict[str, Any]] = []
        seen_texts: set[str] = set()
        source_counts: dict[str, int] = {}
        cutoff = float(min_score or 0.0)
        per_source_cap = int(max_per_source or 0)

        for item in scored:
            if item["score"] < cutoff:
                continue
            txt = item.get("text", "")
            if dedupe_exact:
                if txt in seen_texts:
                    continue
                seen_texts.add(txt)
            src = str(item.get("source_key", "unknown"))
            if per_source_cap > 0 and source_counts.get(src, 0) >= per_source_cap:
                continue
            source_counts[src] = source_counts.get(src, 0) + 1

            score = float(item.get("score", 0.0))
            if score >= 0.75:
                score_bucket = "high"
            elif score >= 0.4:
                score_bucket = "medium"
            else:
                score_bucket = "low"
            out.append(
                {
                    "text": item.get("text", ""),
                    "metadata": item.get("metadata", {}),
                    "score": score,
                    "rank": len(out) + 1,
                    "score_bucket": score_bucket,
                }
            )
            if len(out) >= k:
                break
        return out

    async def list_collections(self) -> list[dict[str, Any]]:
        """List persisted FAISS collections (local dir or S3 prefix).

        S3 mode does not fetch ``metadata.json`` per collection (extra GET per
        collection), so ``doc_count`` is ``null`` there; use local listing for counts.
        """
        location = self._settings.vector_store_location
        if location == "local":
            return await asyncio.to_thread(self._list_collections_local_sync)
        if location == "s3":
            return await asyncio.to_thread(self._list_collections_s3_sync)
        return []

    def _list_collections_local_sync(self) -> list[dict[str, Any]]:
        base = Path(self._settings.vector_store_local_dir)
        if not base.is_dir():
            return []
        out: list[dict[str, Any]] = []
        for entry in base.iterdir():
            if not entry.is_dir():
                continue
            name = entry.name
            index_path = entry / "index.faiss"
            meta_path = entry / "metadata.json"
            if not index_path.is_file() or not meta_path.is_file():
                continue
            doc_count = 0
            try:
                meta_raw = meta_path.read_text(encoding="utf-8")
                parsed = json.loads(meta_raw)
                if isinstance(parsed, list):
                    doc_count = len(parsed)
            except Exception:
                doc_count = 0
            try:
                sz_idx = index_path.stat().st_size
                sz_meta = meta_path.stat().st_size
                size_bytes = int(sz_idx + sz_meta)
                mtime = max(index_path.stat().st_mtime, meta_path.stat().st_mtime)
                last_modified = datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()
            except OSError:
                size_bytes = 0
                last_modified = datetime.now(timezone.utc).isoformat()
            out.append(
                {
                    "name": name,
                    "doc_count": doc_count,
                    "size_bytes": size_bytes,
                    "last_modified": last_modified,
                    "location": "local",
                }
            )
        return out

    def _list_collections_s3_sync(self) -> list[dict[str, Any]]:
        if not self._settings.s3_bucket:
            return []
        base_prefix = self._settings.vector_store_s3_prefix.strip().strip("/")
        if not base_prefix:
            return []
        full_prefix = f"{base_prefix}/"
        s3 = boto3.client("s3", region_name=self._settings.aws_region)
        # coll -> rel_file -> {"Size": int, "LastModified": datetime}
        by_coll: dict[str, dict[str, dict[str, Any]]] = {}
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {
                "Bucket": self._settings.s3_bucket,
                "Prefix": full_prefix,
            }
            if token:
                kwargs["ContinuationToken"] = token
            resp = s3.list_objects_v2(**kwargs)
            for obj in resp.get("Contents") or []:
                key = str(obj.get("Key", ""))
                if not key.startswith(full_prefix):
                    continue
                rest = key[len(full_prefix) :]
                parts = rest.split("/", 1)
                if len(parts) < 2:
                    continue
                coll, leaf = parts[0], parts[1]
                if not coll or leaf not in ("index.faiss", "metadata.json"):
                    continue
                by_coll.setdefault(coll, {})[leaf] = {
                    "Size": int(obj.get("Size") or 0),
                    "LastModified": obj.get("LastModified"),
                }
            if resp.get("IsTruncated"):
                token = resp.get("NextContinuationToken")
            else:
                break

        out: list[dict[str, Any]] = []
        for name, files in sorted(by_coll.items()):
            if "index.faiss" not in files:
                continue
            idx = files["index.faiss"]
            meta = files.get("metadata.json")
            size_bytes = int(idx.get("Size") or 0)
            times: list[datetime] = []
            lm_idx = idx.get("LastModified")
            if isinstance(lm_idx, datetime):
                times.append(lm_idx)
            if meta:
                size_bytes += int(meta.get("Size") or 0)
                lm_m = meta.get("LastModified")
                if isinstance(lm_m, datetime):
                    times.append(lm_m)
            last_modified = (
                max(times).astimezone(timezone.utc).isoformat()
                if times
                else datetime.now(timezone.utc).isoformat()
            )
            out.append(
                {
                    "name": name,
                    "doc_count": None,
                    "size_bytes": size_bytes,
                    "last_modified": last_modified,
                    "location": "s3",
                }
            )
        return out

    # -- internal helpers ---------------------------------------------------

    async def _get_or_load_index(self, collection: str) -> faiss.IndexFlatIP:
        if collection in self._indexes:
            return self._indexes[collection]

        dim = 1536  # default OpenAI embedding dimension for text-embedding-3-small
        index = faiss.IndexFlatIP(dim)
        self._indexes[collection] = index
        self._metadatas.setdefault(collection, [])

        await self._load_collection(collection)
        return index

    async def _load_collection(self, collection: str) -> None:
        location = self._settings.vector_store_location
        if location == "local":
            await self._load_local(collection)
        elif location == "s3":
            await self._load_s3(collection)

    async def _persist_collection(self, collection: str) -> None:
        location = self._settings.vector_store_location
        if location == "local":
            await self._persist_local(collection)
        elif location == "s3":
            await self._persist_s3(collection)

    # -- local disk persistence --------------------------------------------

    async def _load_local(self, collection: str) -> None:
        base = Path(self._settings.vector_store_local_dir) / collection
        index_path = base / "index.faiss"
        meta_path = base / "metadata.json"
        if not index_path.exists() or not meta_path.exists():
            return
        index = faiss.read_index(str(index_path))
        self._indexes[collection] = index
        meta_raw = meta_path.read_text(encoding="utf-8")
        self._metadatas[collection] = json.loads(meta_raw)

    async def _persist_local(self, collection: str) -> None:
        base = Path(self._settings.vector_store_local_dir) / collection
        base.mkdir(parents=True, exist_ok=True)
        index_path = base / "index.faiss"
        meta_path = base / "metadata.json"

        index = self._indexes[collection]
        faiss.write_index(index, str(index_path))

        meta_raw = json.dumps(self._metadatas.get(collection, []), indent=2)
        meta_path.write_text(meta_raw, encoding="utf-8")

    # -- S3 persistence -----------------------------------------------------

    async def _load_s3(self, collection: str) -> None:
        if not self._settings.s3_bucket:
            return
        s3 = boto3.client("s3", region_name=self._settings.aws_region)
        base_prefix = f"{self._settings.vector_store_s3_prefix}/{collection}"
        index_key = f"{base_prefix}/index.faiss"
        meta_key = f"{base_prefix}/metadata.json"

        try:
            index_obj = s3.get_object(Bucket=self._settings.s3_bucket, Key=index_key)
            index_bytes = index_obj["Body"].read()
            index = faiss.read_index_from_buffer(index_bytes)
            self._indexes[collection] = index
        except Exception:  # pragma: no cover - missing index is fine
            return

        try:
            meta_obj = s3.get_object(Bucket=self._settings.s3_bucket, Key=meta_key)
            meta_bytes = meta_obj["Body"].read()
            self._metadatas[collection] = json.loads(meta_bytes.decode("utf-8"))
        except Exception:  # pragma: no cover
            self._metadatas[collection] = []

    async def _persist_s3(self, collection: str) -> None:
        if not self._settings.s3_bucket:
            logger.warning("S3 bucket not configured; skipping FAISS index upload")
            return
        s3 = boto3.client("s3", region_name=self._settings.aws_region)
        base_prefix = f"{self._settings.vector_store_s3_prefix}/{collection}"
        index_key = f"{base_prefix}/index.faiss"
        meta_key = f"{base_prefix}/metadata.json"

        index = self._indexes[collection]
        index_bytes = faiss.write_index(index).serialize()  # type: ignore[attr-defined]

        s3.put_object(
            Bucket=self._settings.s3_bucket,
            Key=index_key,
            Body=index_bytes,
        )
        meta_raw = json.dumps(self._metadatas.get(collection, []), indent=2).encode("utf-8")
        s3.put_object(
            Bucket=self._settings.s3_bucket,
            Key=meta_key,
            Body=meta_raw,
            ContentType="application/json",
        )

