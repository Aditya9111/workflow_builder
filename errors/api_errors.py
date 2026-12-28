from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class AppError(Exception):
    status_code: int
    error_code: str
    message: str
    details: dict[str, Any] | None = None


def error_body(err: AppError, *, request_id: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "error_code": err.error_code,
        "message": err.message,
    }
    if err.details:
        body["details"] = err.details
    if request_id:
        body["request_id"] = request_id
    return body
