from __future__ import annotations

from typing import Any, Protocol


class VectorStore(Protocol):
    """Minimal async interface for a pluggable vector store backend."""

    async def add_texts(
        self,
        *,
        texts: list[str],
        metadatas: list[dict[str, Any]] | None = None,
        collection: str = "default",
    ) -> list[str]:
        """Add texts (and optional metadata) to the given collection.

        Returns a list of IDs (implementation-defined) for the stored vectors.
        """

    async def similarity_search(
        self,
        query: str,
        k: int = 4,
        *,
        collection: str = "default",
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        """Return a list of {\"text\": str, \"metadata\": dict} documents."""

    async def list_collections(self) -> list[dict[str, Any]]:
        """Return collections currently persisted by the backend.

        Each entry typically includes: name, doc_count (int or None for S3),
        size_bytes, last_modified (ISO 8601 UTC), location (\"local\" or \"s3\").
        """

