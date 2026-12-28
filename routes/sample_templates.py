from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from config import Settings, get_settings
from db.repos import sample_templates_repo as templates_repo
from errors.api_errors import AppError
from parser.prompt_validation import collect_agent_prompt_warnings
from parser.yaml_parser import parse_workflow_from_string, validate_workflow_routing

router = APIRouter()


def _require_admin_key(settings: Settings, x_admin_key: str | None) -> None:
    if not settings.sample_templates_admin_key:
        raise AppError(
            403,
            "FORBIDDEN",
            "Sample templates admin key is not configured (SAMPLE_TEMPLATES_ADMIN_KEY)",
        )
    if not x_admin_key or x_admin_key != settings.sample_templates_admin_key:
        raise AppError(403, "FORBIDDEN", "Invalid or missing X-Admin-Key")


def _admin_allows_unpublished(settings: Settings, x_admin_key: str | None) -> bool:
    return bool(
        settings.sample_templates_admin_key
        and x_admin_key
        and x_admin_key == settings.sample_templates_admin_key
    )


def _validate_yaml_size(settings: Settings, yaml_text: str) -> None:
    max_b = int(settings.sample_templates_max_yaml_bytes or 0)
    if max_b > 0 and len(yaml_text.encode("utf-8")) > max_b:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            f"YAML exceeds maximum size ({max_b} bytes)",
        )


def _validate_workflow_yaml(yaml_text: str) -> None:
    try:
        config = parse_workflow_from_string(yaml_text)
        validate_workflow_routing(config.workflow.nodes, config.workflow.edges)
    except Exception as exc:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Invalid workflow YAML or routing",
            details={"error": str(exc)},
        ) from exc


def _parse_warnings(yaml_text: str) -> list[dict[str, Any]]:
    try:
        config = parse_workflow_from_string(yaml_text)
        return collect_agent_prompt_warnings(config.workflow.nodes)
    except Exception:
        return []


class TemplateCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str | None = None
    title: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    category: str | None = Field(None, max_length=128)
    tags: list[str] | None = None
    yaml: str = Field(..., min_length=1)
    sort_order: int = 0
    is_published: bool = True


class TemplateUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str | None = None
    title: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    category: str | None = Field(None, max_length=128)
    tags: list[str] | None = None
    yaml: str | None = Field(None, min_length=1)
    sort_order: int | None = None
    is_published: bool | None = None


def _normalize_slug(s: str | None) -> str | None:
    if s is None:
        return None
    t = s.strip()
    return t if t else None


def _row_to_list_item(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "template_id": row["template_id"],
        "slug": row.get("slug"),
        "title": row["title"],
        "description": row.get("description"),
        "category": row.get("category"),
        "tags": row.get("tags"),
        "sort_order": row["sort_order"],
        "is_published": row["is_published"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_to_detail(row: dict[str, Any], *, include_warnings: bool) -> dict[str, Any]:
    out = _row_to_list_item(row)
    out["yaml"] = row["yaml_body"]
    if include_warnings:
        out["parse_warnings"] = _parse_warnings(row["yaml_body"])
    return out


@router.get("/sample-templates")
async def list_sample_templates(
    category: str | None = None,
    q: str | None = None,
    include_drafts: bool = False,
    x_admin_key: str | None = Header(None, alias="X-Admin-Key"),
) -> dict[str, Any]:
    """List catalog entries (no YAML body). Published only unless admin + include_drafts."""
    settings = get_settings()
    if not settings.database_url:
        raise AppError(500, "INTERNAL_ERROR", "DATABASE_URL is required")
    if include_drafts:
        _require_admin_key(settings, x_admin_key)
    published_only = not include_drafts
    category_f = (category or "").strip() or None
    q_f = (q or "").strip() or None
    try:
        rows = templates_repo.list_templates(
            category=category_f,
            q=q_f,
            published_only=published_only,
        )
    except Exception as exc:
        raise AppError(
            503,
            "DEPENDENCY_ERROR",
            "Failed to list sample templates",
        ) from exc
    return {"templates": [_row_to_list_item(r) for r in rows]}


@router.get("/sample-templates/{identifier}")
async def get_sample_template(
    identifier: str,
    include_warnings: bool = False,
    x_admin_key: str | None = Header(None, alias="X-Admin-Key"),
) -> dict[str, Any]:
    """Get one template with full YAML. Unpublished templates require admin key."""
    settings = get_settings()
    if not settings.database_url:
        raise AppError(500, "INTERNAL_ERROR", "DATABASE_URL is required")
    allow_unpublished = _admin_allows_unpublished(settings, x_admin_key)
    try:
        try:
            tid = uuid.UUID(identifier)
            row = templates_repo.get_template_full(template_id=tid)
        except ValueError:
            row = templates_repo.get_template_full(slug=identifier)
    except Exception as exc:
        raise AppError(
            503,
            "DEPENDENCY_ERROR",
            "Failed to load sample template",
        ) from exc
    if not row:
        raise AppError(404, "NOT_FOUND", "Template not found")
    if not row.get("is_published") and not allow_unpublished:
        raise AppError(404, "NOT_FOUND", "Template not found")
    return _row_to_detail(row, include_warnings=include_warnings)


@router.post("/sample-templates")
async def create_sample_template(
    body: TemplateCreateBody,
    x_admin_key: str | None = Header(None, alias="X-Admin-Key"),
) -> dict[str, Any]:
    settings = get_settings()
    _require_admin_key(settings, x_admin_key)
    if not settings.database_url:
        raise AppError(500, "INTERNAL_ERROR", "DATABASE_URL is required")
    _validate_yaml_size(settings, body.yaml)
    _validate_workflow_yaml(body.yaml)
    slug = _normalize_slug(body.slug)
    try:
        tid = templates_repo.insert_template(
            slug=slug,
            title=body.title.strip(),
            description=body.description,
            category=body.category,
            tags=body.tags,
            yaml_body=body.yaml,
            sort_order=body.sort_order,
            is_published=body.is_published,
        )
    except IntegrityError as exc:
        raise AppError(
            409,
            "CONFLICT",
            "Duplicate slug or constraint violation",
        ) from exc
    except Exception as exc:
        raise AppError(
            503,
            "DEPENDENCY_ERROR",
            "Failed to create sample template",
        ) from exc
    return {"template_id": tid}


@router.put("/sample-templates/{identifier}")
async def replace_sample_template(
    identifier: str,
    body: TemplateCreateBody,
    x_admin_key: str | None = Header(None, alias="X-Admin-Key"),
) -> dict[str, Any]:
    settings = get_settings()
    _require_admin_key(settings, x_admin_key)
    if not settings.database_url:
        raise AppError(500, "INTERNAL_ERROR", "DATABASE_URL is required")
    try:
        try:
            tid = uuid.UUID(identifier)
            row = templates_repo.get_template_full(template_id=tid)
        except ValueError:
            row = templates_repo.get_template_full(slug=identifier)
    except Exception as exc:
        raise AppError(
            503,
            "DEPENDENCY_ERROR",
            "Failed to load sample template",
        ) from exc
    if not row:
        raise AppError(404, "NOT_FOUND", "Template not found")
    template_id = uuid.UUID(str(row["template_id"]))
    _validate_yaml_size(settings, body.yaml)
    _validate_workflow_yaml(body.yaml)
    slug = _normalize_slug(body.slug)
    try:
        ok = templates_repo.update_template(
            template_id=template_id,
            slug=slug,
            title=body.title.strip(),
            description=body.description,
            category=body.category,
            tags=body.tags,
            yaml_body=body.yaml,
            sort_order=body.sort_order,
            is_published=body.is_published,
        )
    except IntegrityError as exc:
        raise AppError(
            409,
            "CONFLICT",
            "Duplicate slug or constraint violation",
        ) from exc
    except Exception as exc:
        raise AppError(
            503,
            "DEPENDENCY_ERROR",
            "Failed to update sample template",
        ) from exc
    if not ok:
        raise AppError(404, "NOT_FOUND", "Template not found")
    return {"template_id": str(template_id), "updated": True}


@router.patch("/sample-templates/{identifier}")
async def patch_sample_template(
    identifier: str,
    body: TemplateUpdateBody,
    x_admin_key: str | None = Header(None, alias="X-Admin-Key"),
) -> dict[str, Any]:
    settings = get_settings()
    _require_admin_key(settings, x_admin_key)
    if not settings.database_url:
        raise AppError(500, "INTERNAL_ERROR", "DATABASE_URL is required")
    try:
        try:
            tid = uuid.UUID(identifier)
            row = templates_repo.get_template_full(template_id=tid)
        except ValueError:
            row = templates_repo.get_template_full(slug=identifier)
    except Exception as exc:
        raise AppError(
            503,
            "DEPENDENCY_ERROR",
            "Failed to load sample template",
        ) from exc
    if not row:
        raise AppError(404, "NOT_FOUND", "Template not found")
    template_id = uuid.UUID(str(row["template_id"]))
    patch = body.model_dump(exclude_unset=True)
    if not patch:
        return {"template_id": str(template_id), "updated": False}
    yaml_effective = patch.get("yaml", row["yaml_body"])
    _validate_yaml_size(settings, yaml_effective)
    if "yaml" in patch:
        _validate_workflow_yaml(patch["yaml"])
    kwargs: dict[str, Any] = {"template_id": template_id}
    if "slug" in patch:
        kwargs["slug"] = _normalize_slug(patch["slug"])
    if "title" in patch:
        kwargs["title"] = str(patch["title"]).strip()
    if "description" in patch:
        kwargs["description"] = patch["description"]
    if "category" in patch:
        kwargs["category"] = patch["category"]
    if "tags" in patch:
        kwargs["tags"] = patch["tags"]
    if "yaml" in patch:
        kwargs["yaml_body"] = patch["yaml"]
    if "sort_order" in patch:
        kwargs["sort_order"] = patch["sort_order"]
    if "is_published" in patch:
        kwargs["is_published"] = patch["is_published"]
    if len(kwargs) <= 1:
        return {"template_id": str(template_id), "updated": False}
    try:
        ok = templates_repo.update_template(**kwargs)
    except IntegrityError as exc:
        raise AppError(
            409,
            "CONFLICT",
            "Duplicate slug or constraint violation",
        ) from exc
    except Exception as exc:
        raise AppError(
            503,
            "DEPENDENCY_ERROR",
            "Failed to update sample template",
        ) from exc
    if not ok:
        raise AppError(404, "NOT_FOUND", "Template not found")
    return {"template_id": str(template_id), "updated": True}


@router.delete("/sample-templates/{identifier}")
async def delete_sample_template(
    identifier: str,
    x_admin_key: str | None = Header(None, alias="X-Admin-Key"),
) -> dict[str, Any]:
    settings = get_settings()
    _require_admin_key(settings, x_admin_key)
    if not settings.database_url:
        raise AppError(500, "INTERNAL_ERROR", "DATABASE_URL is required")
    try:
        try:
            tid = uuid.UUID(identifier)
            row = templates_repo.get_template_full(template_id=tid)
        except ValueError:
            row = templates_repo.get_template_full(slug=identifier)
    except Exception as exc:
        raise AppError(
            503,
            "DEPENDENCY_ERROR",
            "Failed to load sample template",
        ) from exc
    if not row:
        raise AppError(404, "NOT_FOUND", "Template not found")
    template_id = uuid.UUID(str(row["template_id"]))
    try:
        ok = templates_repo.delete_template(template_id=template_id)
    except Exception as exc:
        raise AppError(
            503,
            "DEPENDENCY_ERROR",
            "Failed to delete sample template",
        ) from exc
    if not ok:
        raise AppError(404, "NOT_FOUND", "Template not found")
    return {"template_id": str(template_id), "deleted": True}
