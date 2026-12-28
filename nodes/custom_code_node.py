from __future__ import annotations

import asyncio
import importlib.util
import logging
import tempfile
from pathlib import Path
from typing import Any, Dict

import boto3

from config import Settings, get_settings
from db.repos.artifacts_repo import insert_workflow_artifact_usage
from models.workflow_schema import CustomCodeArtifactConfig, NodeConfig
from sandbox.client import CustomCodeExecutionError, execute_artifact

from . import register_node
from .base import BaseNodeExecutor

logger = logging.getLogger(__name__)


def _artifact_code_key(prefix: str, artifact_id: str) -> str:
    return f"{prefix}/{artifact_id}/code.py"


def _load_and_run_sync(
    local_path: Path,
    artifact_id: str,
    function_name: str,
    payload: Dict[str, Any],
) -> str:
    spec = importlib.util.spec_from_file_location(
        f"code_artifact_{artifact_id}", local_path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not create module spec for artifact code")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[call-arg]

    fn = getattr(module, function_name, None)
    if fn is None or not callable(fn):
        raise RuntimeError(
            f"Function {function_name!r} not found or not callable in artifact"
        )

    result = fn(payload)
    if isinstance(result, str):
        return result
    if isinstance(result, dict) and "output" in result:
        out_val = result["output"]
        return out_val if isinstance(out_val, str) else str(out_val)
    return str(result)


def _resolve_local_artifact_py(
    artifact_id: str,
    cfg: CustomCodeArtifactConfig,
    settings: Settings,
) -> Path | None:
    """Return a path to a local ``.py`` file if configured or on disk; else None."""
    candidates: list[str] = []
    lp = (cfg.localPath or "").strip()
    if lp:
        candidates.append(lp)
    extra = cfg.extraArgs or {}
    for key in ("localPath", "local_path"):
        v = extra.get(key)
        if v:
            candidates.append(str(v).strip())

    for raw in candidates:
        if not raw:
            continue
        p = Path(raw).expanduser()
        if not p.is_absolute():
            p = (Path.cwd() / p).resolve()
        else:
            p = p.resolve()
        if p.is_file():
            return p
        raise FileNotFoundError(
            f"Custom code local path does not exist or is not a file: {raw}"
        )

    conventional = (
        Path(settings.code_artifacts_local_dir).expanduser().resolve()
        / artifact_id
        / "code.py"
    )
    if conventional.is_file():
        return conventional
    return None


async def _run_artifact_locally(
    artifact_id: str,
    function_name: str,
    payload: Dict[str, Any],
    timeout: int,
    cfg: CustomCodeArtifactConfig,
) -> str:
    """Run artifact code in-process: prefer local filesystem, then S3 download.

    Local resolution order:

    1. ``customCodeArtifactConfig.localPath`` or ``extraArgs.localPath`` / ``local_path``
    2. ``{CODE_ARTIFACTS_LOCAL_DIR}/{artifactId}/code.py`` (see config ``code_artifacts_local_dir``)
    3. Download from S3 when ``S3_BUCKET`` is set
    """
    settings = get_settings()
    local_py = _resolve_local_artifact_py(artifact_id, cfg, settings)

    if local_py is not None:
        return await asyncio.wait_for(
            asyncio.to_thread(
                _load_and_run_sync,
                local_py,
                artifact_id,
                function_name,
                payload,
            ),
            timeout=timeout,
        )

    if not settings.s3_bucket:
        raise RuntimeError(
            "Local custom code: set customCodeArtifactConfig.localPath to your .py file, "
            f"or create {settings.code_artifacts_local_dir}/{artifact_id}/code.py, "
            "or configure S3_BUCKET to fetch the artifact from S3."
        )

    s3 = boto3.client("s3", region_name=settings.aws_region)
    key = _artifact_code_key(settings.code_artifacts_prefix, artifact_id)

    with tempfile.TemporaryDirectory() as tmpdir:
        local_path = Path(tmpdir) / f"{artifact_id}.py"
        try:
            resp = s3.get_object(Bucket=settings.s3_bucket, Key=key)
        except Exception as exc:  # pragma: no cover - network / AWS specific
            raise RuntimeError(f"Failed to download artifact code from S3: {exc}") from exc

        body = resp["Body"].read()
        local_path.write_text(body.decode("utf-8"), encoding="utf-8")

        return await asyncio.wait_for(
            asyncio.to_thread(
                _load_and_run_sync,
                local_path,
                artifact_id,
                function_name,
                payload,
            ),
            timeout=timeout,
        )


@register_node("customCodeNode")
class CustomCodeNodeExecutor(BaseNodeExecutor):
    """Execute custom Python from an uploaded artifact and return its output text."""

    async def execute(
        self,
        node: NodeConfig,
        upstream_outputs: Dict[str, str],
    ) -> str:
        if not node.customCodeArtifactConfig:
            raise ValueError(
                f"customCodeNode {node.id}: missing customCodeArtifactConfig"
            )

        cfg = node.customCodeArtifactConfig
        artifact_id = cfg.artifactId
        if not artifact_id:
            raise ValueError(
                f"customCodeNode {node.id}: artifactId is required in customCodeArtifactConfig"
            )

        function_name = cfg.functionName or "main"
        settings = get_settings()

        timeout = cfg.timeoutSeconds or settings.custom_code_default_timeout
        mode = (cfg.mode or settings.custom_code_mode).lower()

        workflow_id = getattr(node, "workflow_id", None)
        run_id = getattr(node, "run_id", None)
        payload: Dict[str, Any] = {
            "workflow_id": workflow_id,
            "run_id": run_id,
            "node_id": node.id,
            "upstream_outputs": upstream_outputs,
            "extra_args": cfg.extraArgs or {},
        }

        logger.info(
            "Running customCodeNode %s (artifact_id=%s, function=%s, mode=%s)",
            node.id,
            artifact_id,
            function_name,
            mode,
        )

        try:
            if mode == "local":
                output = await _run_artifact_locally(
                    artifact_id=artifact_id,
                    function_name=function_name,
                    payload=payload,
                    timeout=timeout,
                    cfg=cfg,
                )
            elif mode == "remote":
                output = await execute_artifact(
                    artifact_id=artifact_id,
                    function_name=function_name,
                    payload=payload,
                    timeout=timeout,
                )
            else:
                raise ValueError(
                    f"customCodeNode {node.id}: unsupported mode={mode!r}. "
                    f"Use 'local' or 'remote'."
                )
        except CustomCodeExecutionError as exc:
            raise ValueError(
                f"customCodeNode {node.id}: sandbox execution failed: {exc}"
            ) from exc
        except asyncio.TimeoutError as exc:
            raise ValueError(
                f"customCodeNode {node.id}: execution timed out after {timeout} seconds"
            ) from exc

        if not isinstance(output, str):
            output = str(output)

        # Best-effort: record artifact usage only when run status is in Postgres.
        if settings.state_backend == "postgres" and settings.database_url and workflow_id and run_id:
            try:
                insert_workflow_artifact_usage(
                    workflow_id=workflow_id,
                    run_id=run_id,
                    node_id=node.id,
                    artifact_id=artifact_id,
                    function_name=function_name,
                )
            except Exception:  # pragma: no cover - telemetry, best-effort
                logger.exception(
                    "Failed to record workflow_artifact_usage for %s (artifact_id=%s)",
                    node.id,
                    artifact_id,
                )

        return output

