from __future__ import annotations

from config import get_settings
from vectorstore.base import VectorStore


def get_vector_store() -> VectorStore:
    """Return a VectorStore implementation based on configuration.

    Currently supports:
      - faiss: local/S3 FAISS index via FaissVectorStore
      - atlas: placeholder for future MongoDB Atlas Search backend
      - s3vectors: Amazon S3 Vectors backend via S3VectorsVectorStore
    """
    settings = get_settings()
    backend = settings.vector_store_backend.lower()
    if backend == "faiss":
        from .faiss_store import FaissVectorStore

        return FaissVectorStore(settings)
    if backend == "atlas":
        from .atlas_store import AtlasVectorStore  # type: ignore[import-not-found]

        return AtlasVectorStore(settings)  # pragma: no cover - future backend
    if backend == "s3vectors":
        from .s3vectors_store import S3VectorsVectorStore

        return S3VectorsVectorStore(settings)
    raise ValueError(f"Unsupported vector_store_backend={settings.vector_store_backend!r}")

