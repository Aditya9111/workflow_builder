from __future__ import annotations

import ast
import json
import uuid
from typing import Any

import boto3
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from config import get_settings
from db.repos.artifacts_repo import insert_code_artifact
from errors.api_errors import AppError

router = APIRouter()


@router.post("/code-artifacts")
async def upload_code_artifact(
    file: UploadFile = File(...),
    default_function_name: str | None = Form(None),
    owner_id: str | None = Form(None),
) -> dict[str, Any]:
    if not file.filename or not file.filename.endswith(".py"):
        raise AppError(400, "BAD_REQUEST", "Only .py files are supported for code artifacts")

    content = await file.read()
    if not content:
        raise AppError(400, "BAD_REQUEST", "Uploaded file is empty")

    suspicious_imports: list[str] = []
    validated = False
    try:
        code_text = content.decode("utf-8")
    except UnicodeDecodeError:
        from logging import getLogger

        getLogger(__name__).exception("Code artifact %s is not valid UTF-8", file.filename)
        code_text = None

    if code_text is not None:
        try:
            tree = ast.parse(code_text)
            banned_modules = {
                "os",
                "subprocess",
                "socket",
                "paramiko",
                "psycopg2",
                "multiprocessing",
                "threading",
            }
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        name = (alias.name or "").split(".")[0]
                        if name in banned_modules and name not in suspicious_imports:
                            suspicious_imports.append(name)
                elif isinstance(node, ast.ImportFrom):
                    mod = (node.module or "").split(".")[0]
                    if mod in banned_modules and mod not in suspicious_imports:
                        suspicious_imports.append(mod)
            validated = len(suspicious_imports) == 0
        except SyntaxError:
            from logging import getLogger

            getLogger(__name__).exception(
                "Code artifact %s has invalid Python syntax", file.filename
            )
            validated = False

    settings = get_settings()
    if not settings.s3_bucket:
        raise AppError(500, "INTERNAL_ERROR", "S3_BUCKET is not configured on the server")

    artifact_id = str(uuid.uuid4())
    code_key = f"{settings.code_artifacts_prefix}/{artifact_id}/code.py"
    meta_key = f"{settings.code_artifacts_prefix}/{artifact_id}/metadata.json"

    s3 = boto3.client("s3", region_name=settings.aws_region)

    try:
        s3.put_object(
            Bucket=settings.s3_bucket,
            Key=code_key,
            Body=content,
        )
        metadata: dict[str, Any] = {
            "artifact_id": artifact_id,
            "code_key": code_key,
        }
        if default_function_name:
            metadata["default_function_name"] = default_function_name
        s3.put_object(
            Bucket=settings.s3_bucket,
            Key=meta_key,
            Body=json.dumps(metadata).encode("utf-8"),
            ContentType="application/json",
        )
    except Exception as exc:  # pragma: no cover - network / AWS specific
        from logging import getLogger

        getLogger(__name__).exception("Failed to upload code artifact to S3")
        raise AppError(503, "DEPENDENCY_ERROR", "Failed to store code artifact")

    settings = get_settings()
    if settings.database_url:
        try:
            insert_code_artifact(
                artifact_id=artifact_id,
                owner_id=owner_id,
                filename=file.filename,
                s3_code_key=code_key,
                s3_metadata_key=meta_key,
                default_function=default_function_name,
                validated=validated,
                suspicious_imports=", ".join(suspicious_imports) if suspicious_imports else None,
            )
        except Exception:  # pragma: no cover
            from logging import getLogger

            getLogger(__name__).exception(
                "Failed to record code_artifact metadata in Postgres"
            )

    return {
        "artifact_id": artifact_id,
        "code_s3_key": code_key,
        "metadata_s3_key": meta_key,
        "default_function_name": default_function_name,
        "owner_id": owner_id,
    }

