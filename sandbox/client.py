from __future__ import annotations

from typing import Any, Dict

import httpx

from config import get_settings


class CustomCodeExecutionError(RuntimeError):
    """Raised when the sandboxed custom code execution fails."""


async def execute_artifact(
    artifact_id: str,
    function_name: str,
    payload: Dict[str, Any],
    timeout: int,
) -> str:
    """Call the remote sandbox service to execute a code artifact.

    Returns the output text on success, or raises CustomCodeExecutionError.
    """
    settings = get_settings()
    base_url = settings.custom_code_service_url
    if not base_url:
        raise CustomCodeExecutionError(
            "custom_code_service_url is not configured; cannot run in remote mode"
        )

    url = base_url.rstrip("/") + "/execute-artifact"
    body = {
        "artifact_id": artifact_id,
        "function_name": function_name,
        "payload": payload,
        "timeout": timeout,
    }

    async with httpx.AsyncClient(timeout=timeout + 5) as client:
        resp = await client.post(url, json=body)

    if resp.status_code != 200:
        raise CustomCodeExecutionError(
            f"Sandbox service returned HTTP {resp.status_code}: {resp.text}"
        )

    data = resp.json()
    if not data.get("ok"):
        raise CustomCodeExecutionError(str(data.get("error", "Unknown sandbox error")))

    output = data.get("output")
    if not isinstance(output, str):
        raise CustomCodeExecutionError("Sandbox response did not contain string output")

    return output

