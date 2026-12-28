from __future__ import annotations

import boto3
from fastapi import APIRouter, HTTPException, Response

from config import get_settings
from errors.api_errors import AppError

router = APIRouter()


@router.get("/storage/s3-object")
async def download_s3_object(key: str) -> Response:
    """Download a raw object from S3 by key (relative to S3_BUCKET)."""
    settings = get_settings()
    if not settings.s3_bucket:
        raise AppError(500, "INTERNAL_ERROR", "S3_BUCKET is not configured on the server")

    s3 = boto3.client("s3", region_name=settings.aws_region)
    try:
        obj = s3.get_object(Bucket=settings.s3_bucket, Key=key)
    except s3.exceptions.NoSuchKey:
        raise AppError(404, "NOT_FOUND", "S3 object not found")
    except Exception as exc:
        raise AppError(503, "DEPENDENCY_ERROR", "Failed to fetch S3 object") from exc

    body = obj["Body"].read()
    content_type = obj.get("ContentType", "application/octet-stream")
    filename = key.split("/")[-1] or "download"

    return Response(
        content=body,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename=\"{filename}\"'},
    )

