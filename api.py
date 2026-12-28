"""FastAPI server exposing the workflow engine as HTTP endpoints."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from errors.api_errors import AppError, error_body

from routes.code_artifacts import router as code_artifacts_router
from routes.observability_routes import router as observability_router
from routes.rag_routes import router as rag_router
from routes.sample_templates import router as sample_templates_router
from routes.storage_routes import router as storage_router
from routes.workflows import router as workflows_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Workflow Engine API",
    description="Submit, monitor, and manage YAML-defined LangChain workflows",
)


@app.exception_handler(AppError)
async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    rid = request.headers.get("x-request-id")
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(exc, request_id=rid),
    )


@app.exception_handler(RequestValidationError)
async def _handle_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    rid = request.headers.get("x-request-id")
    return JSONResponse(
        status_code=422,
        content={
            "error_code": "VALIDATION_ERROR",
            "message": "Request validation failed",
            "details": {"errors": exc.errors()},
            **({"request_id": rid} if rid else {}),
        },
    )


@app.exception_handler(Exception)
async def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled API exception")
    rid = request.headers.get("x-request-id")
    return JSONResponse(
        status_code=500,
        content={
            "error_code": "INTERNAL_ERROR",
            "message": "Internal server error",
            **({"request_id": rid} if rid else {}),
        },
    )

app.include_router(workflows_router)
app.include_router(code_artifacts_router)
app.include_router(storage_router)
app.include_router(rag_router)
app.include_router(sample_templates_router)
app.include_router(observability_router)
