from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List
from uuid import uuid4

import boto3
import numpy as np
from langchain_openai import OpenAIEmbeddings

from config import Settings, get_settings

logger = logging.getLogger(__name__)


def _l2_normalize(vecs: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    if np.any(norms == 0):
        raise ValueError("Encountered a zero embedding vector; cannot L2-normalize for cosine.")
    return vecs / norms


class S3VectorsVectorStore:
    """Amazon S3 Vectors backend implementing the VectorStore protocol.

    This backend uses one shared S3 Vectors index and scopes results to a logical
    collection using a filterable metadata key (default: \"collection\").
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._embeddings = OpenAIEmbeddings(openai_api_key=self._settings.openai_api_key)
        self._client = boto3.client("s3vectors", region_name=self._settings.aws_region)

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

        vectors = await asyncio.to_thread(self._embeddings.embed_documents, texts)
        vecs = np.asarray(vectors, dtype="float32")
        vecs = _l2_normalize(vecs)

        coll_key = (self._settings.s3vectors_collection_metadata_key or "collection").strip()
        if not coll_key:
            coll_key = "collection"

        payload: list[dict[str, Any]] = []
        ids: list[str] = []
        for i, txt in enumerate(texts):
            key = uuid4().hex
            ids.append(f"{collection}:{key}")
            md = dict(metadatas[i] or {})
            md[coll_key] = collection
            md.setdefault("text", txt)
            payload.append(
                {
                    "key": key,
                    "data": {"float32": vecs[i].tolist()},
                    "metadata": md,
                }
            )

        def _put() -> None:
            self._client.put_vectors(
                vectorBucketName=self._settings.s3vectors_bucket_name,
                indexName=self._settings.s3vectors_index_name,
                vectors=payload,
            )

        await asyncio.to_thread(_put)
        return ids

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

        top_k = int(fetch_k or 0) or int(k or 0) or 4
        top_k = max(1, min(top_k, 200))

        [vec] = await asyncio.to_thread(self._embeddings.embed_query, query)
        q = np.asarray([vec], dtype="float32")
        q = _l2_normalize(q)

        coll_key = (self._settings.s3vectors_collection_metadata_key or "collection").strip()
        if not coll_key:
            coll_key = "collection"

        def _query() -> dict[str, Any]:
            return self._client.query_vectors(
                vectorBucketName=self._settings.s3vectors_bucket_name,
                indexName=self._settings.s3vectors_index_name,
                topK=top_k,
                queryVector={"float32": q[0].tolist()},
                filter={coll_key: collection},
                returnMetadata=True,
                returnDistance=True,
            )

        resp = await asyncio.to_thread(_query)
        metric = str(resp.get("distanceMetric") or "").lower()
        vectors = resp.get("vectors") or []

        scored: list[dict[str, Any]] = []
        for rank_idx, item in enumerate(vectors, start=1):
            dist = float(item.get("distance") or 0.0)
            if metric == "cosine":
                score = 1.0 - dist
            else:
                score = 1.0 / (1.0 + max(0.0, dist))
            if score < float(min_score or 0.0):
                continue

            md = item.get("metadata", {}) or {}
            txt = str(md.get("text") or "")
            meta = dict(md)
            meta.pop("text", None)
            meta.pop(coll_key, None)

            source_key = str(
                meta.get("source_path")
                or meta.get("source_node_id")
                or meta.get("workflow_node_id")
                or "unknown"
            )
            scored.append(
                {
                    "text": txt,
                    "metadata": meta,
                    "score": float(max(0.0, min(1.0, score))),
                    "rank": rank_idx,
                    "source_key": source_key,
                    "key": str(item.get("key") or ""),
                }
            )

        # Post-filtering: exact dedupe + per-source diversity (same intent as FAISS).
        out: list[dict[str, Any]] = []
        seen_texts: set[str] = set()
        source_counts: dict[str, int] = {}
        for d in scored:
            txt = str(d.get("text", ""))
            if dedupe_exact and txt:
                if txt in seen_texts:
                    continue
                seen_texts.add(txt)
            src = str(d.get("source_key") or "unknown")
            if int(max_per_source or 0) > 0 and source_counts.get(src, 0) >= int(max_per_source):
                continue
            source_counts[src] = source_counts.get(src, 0) + 1
            out.append(d)
            if len(out) >= int(k or 0):
                break
        return out

    async def list_collections(self) -> list[dict[str, Any]]:
        # S3 Vectors doesn't natively provide \"collections\" in the same sense as
        # FAISS directories. We present the configured index as a single persisted
        # collection entry.
        now = datetime.now(timezone.utc).isoformat()
        return [
            {
                "name": self._settings.s3vectors_index_name or "s3vectors-index",
                "doc_count": None,
                "size_bytes": None,
                "last_modified": now,
                "location": "s3vectors",
            }
        ]

