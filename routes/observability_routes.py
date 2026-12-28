"""Prometheus metrics endpoint (optional)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

from config import get_settings
from observability.metrics import metrics_enabled, metrics_response

router = APIRouter()


@router.get("/metrics")
async def prometheus_metrics() -> Response:
    settings = get_settings()
    if not settings.prometheus_metrics_enabled:
        raise HTTPException(status_code=404, detail="Prometheus metrics disabled")
    if not metrics_enabled():
        raise HTTPException(
            status_code=501,
            detail="prometheus-client not installed; pip install prometheus-client",
        )
    body, ctype = metrics_response()
    return Response(content=body, media_type=ctype)
