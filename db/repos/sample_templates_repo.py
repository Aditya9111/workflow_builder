from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text

from db.session import get_db

_UNSET = object()


def list_templates(
    *,
    category: str | None = None,
    q: str | None = None,
    published_only: bool = True,
) -> list[dict[str, Any]]:
    """Return template rows without yaml_body (for catalog list)."""
    clauses = ["1=1"]
    params: dict[str, Any] = {}
    if published_only:
        clauses.append("is_published = TRUE")
    if category:
        clauses.append("category = :category")
        params["category"] = category
    if q:
        clauses.append("(title ILIKE :q_like OR description ILIKE :q_like)")
        params["q_like"] = f"%{q}%"
    where_sql = " AND ".join(clauses)
    sql = f"""
        SELECT template_id::text, slug, title, description, category, tags,
               sort_order, is_published, created_at, updated_at
        FROM workflow_templates
        WHERE {where_sql}
        ORDER BY sort_order ASC, title ASC
    """
    with get_db() as session:
        rows = session.execute(text(sql), params).mappings().all()
    return [dict(r) for r in rows]


def get_template_full(*, template_id: uuid.UUID | None = None, slug: str | None = None) -> dict[str, Any] | None:
    """Return one row including yaml_body, or None."""
    if template_id is not None:
        cond = "template_id = CAST(:template_id AS uuid)"
        params: dict[str, Any] = {"template_id": str(template_id)}
    elif slug:
        cond = "slug = :slug"
        params = {"slug": slug}
    else:
        return None
    sql = f"""
        SELECT template_id::text, slug, title, description, category, tags,
               yaml_body, sort_order, is_published, created_at, updated_at
        FROM workflow_templates
        WHERE {cond}
        LIMIT 1
    """
    with get_db() as session:
        row = session.execute(text(sql), params).mappings().first()
    return dict(row) if row else None


def insert_template(
    *,
    slug: str | None,
    title: str,
    description: str | None,
    category: str | None,
    tags: list[str] | None,
    yaml_body: str,
    sort_order: int,
    is_published: bool,
    template_id: uuid.UUID | None = None,
) -> str:
    tid = template_id or uuid.uuid4()
    base_params: dict[str, Any] = {
        "template_id": str(tid),
        "slug": slug or None,
        "title": title,
        "description": description,
        "category": category,
        "yaml_body": yaml_body,
        "sort_order": sort_order,
        "is_published": is_published,
    }
    if tags is None:
        tags_sql = "NULL::jsonb"
        tags_params: dict[str, Any] = {}
    else:
        tags_sql = "CAST(:tags AS JSONB)"
        tags_params = {"tags": json.dumps(tags)}
    with get_db() as session:
        session.execute(
            text(
                f"""
                INSERT INTO workflow_templates (
                    template_id, slug, title, description, category, tags,
                    yaml_body, sort_order, is_published
                )
                VALUES (
                    CAST(:template_id AS uuid), :slug, :title, :description, :category,
                    {tags_sql},
                    :yaml_body, :sort_order, :is_published
                )
                """
            ),
            {**base_params, **tags_params},
        )
    return str(tid)


def update_template(
    *,
    template_id: uuid.UUID,
    slug: Any = _UNSET,
    title: Any = _UNSET,
    description: Any = _UNSET,
    category: Any = _UNSET,
    tags: Any = _UNSET,
    yaml_body: Any = _UNSET,
    sort_order: Any = _UNSET,
    is_published: Any = _UNSET,
) -> bool:
    """Partial update; only supplied fields are written."""
    fields: list[str] = []
    params: dict[str, Any] = {"template_id": str(template_id)}

    if slug is not _UNSET:
        fields.append("slug = :slug")
        params["slug"] = slug
    if title is not _UNSET:
        fields.append("title = :title")
        params["title"] = title
    if description is not _UNSET:
        fields.append("description = :description")
        params["description"] = description
    if category is not _UNSET:
        fields.append("category = :category")
        params["category"] = category
    if tags is not _UNSET:
        if tags is None:
            fields.append("tags = NULL::jsonb")
        else:
            fields.append("tags = CAST(:tags AS JSONB)")
            params["tags"] = json.dumps(tags)
    if yaml_body is not _UNSET:
        fields.append("yaml_body = :yaml_body")
        params["yaml_body"] = yaml_body
    if sort_order is not _UNSET:
        fields.append("sort_order = :sort_order")
        params["sort_order"] = sort_order
    if is_published is not _UNSET:
        fields.append("is_published = :is_published")
        params["is_published"] = is_published

    if not fields:
        return get_template_full(template_id=template_id) is not None

    fields.append("updated_at = now()")
    sql = f"""
        UPDATE workflow_templates
        SET {", ".join(fields)}
        WHERE template_id = CAST(:template_id AS uuid)
    """
    with get_db() as session:
        res = session.execute(text(sql), params)
        return (res.rowcount or 0) > 0


def delete_template(*, template_id: uuid.UUID) -> bool:
    with get_db() as session:
        res = session.execute(
            text("DELETE FROM workflow_templates WHERE template_id = CAST(:template_id AS uuid)"),
            {"template_id": str(template_id)},
        )
        return (res.rowcount or 0) > 0
