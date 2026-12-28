from __future__ import annotations

from typing import Any, Dict, List

from config import Settings
from vectorstore.base import VectorStore


class AtlasVectorStore:
    """Placeholder for a MongoDB Atlas Search backed VectorStore.

    This implements the VectorStore protocol but raises NotImplementedError
    for now. It exists so `vector_store_backend=\"atlas\"` can be wired in
    later without changing node executors.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def add_texts(
        self,
        *,
        texts: List[str],
        metadatas: List[Dict[str, Any]] | None = None,
        collection: str = "default",
    ) -> List[str]:
        raise NotImplementedError("AtlasVectorStore is not implemented yet")

    async def similarity_search(
        self,
        query: str,
        k: int = 4,
        *,
        collection: str = "default",
        **_: Any,
    ) -> List[Dict[str, Any]]:
        raise NotImplementedError("AtlasVectorStore is not implemented yet")

    async def list_collections(self) -> List[Dict[str, Any]]:
        return []

