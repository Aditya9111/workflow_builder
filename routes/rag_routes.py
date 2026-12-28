from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter

from config import get_settings
from errors.api_errors import AppError
from vectorstore.factory import get_vector_store

router = APIRouter()


def _last_modified_key(row: dict[str, Any]) -> datetime:
    try:
        s = str(row.get("last_modified") or "")
        if not s:
            return datetime.min.replace(tzinfo=timezone.utc)
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


@router.get("/rag/collections")
async def list_rag_collections(
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
    sort: Literal["name", "last_modified", "size_bytes"] = "name",
    order: Literal["asc", "desc"] = "asc",
) -> dict[str, Any]:
    """List physically persisted RAG vector collections (FAISS local or S3)."""
    settings = get_settings()
    lim = max(1, min(int(limit), 500))
    off = max(0, int(offset))

    store = get_vector_store()
    try:
        rows = await store.list_collections()
    except Exception as exc:
        raise AppError(
            503,
            "DEPENDENCY_ERROR",
            "Failed to list vector store collections",
        ) from exc

    filtered: list[dict[str, Any]] = []
    qn = (q or "").strip().lower()
    for row in rows:
        name = str(row.get("name", ""))
        if qn and qn not in name.lower():
            continue
        filtered.append(dict(row))

    reverse = order == "desc"
    if sort == "name":
        filtered.sort(key=lambda r: r.get("name", "").lower(), reverse=reverse)
    elif sort == "size_bytes":
        filtered.sort(key=lambda r: int(r.get("size_bytes") or 0), reverse=reverse)
    else:
        filtered.sort(key=_last_modified_key, reverse=reverse)

    total = len(filtered)
    page = filtered[off : off + lim]

    return {
        "collections": page,
        "total": total,
        "limit": lim,
        "offset": off,
        "backend": settings.vector_store_backend,
        "location": "s3" if settings.vector_store_backend == "s3vectors" else settings.vector_store_location,
    }
