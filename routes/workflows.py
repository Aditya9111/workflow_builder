from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

import boto3
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from config import get_settings
from db.repos.workflows_repo import create_workflow, get_workflow_by_id
from errors.api_errors import AppError
from observability.context import new_trace_id, reset_workflow_obs_context
from observability.metrics import inc_workflow_run
from parser.prompt_validation import collect_agent_prompt_warnings
from parser.yaml_parser import (
    parse_workflow_from_string,
    topological_sort,
    validate_workflow_routing,
)
from runner.dag_runner import DagRunner
from storage.state_store import StateStore

router = APIRouter()

_running_workflows: dict[str, DagRunner] = {}


def _use_local_workflow_definition_storage() -> bool:
    settings = get_settings()
    if settings.workflow_definition_storage == "local":
        return True
    if settings.workflow_definition_storage == "s3":
        return False
    # Local workflow definition storage should be used when:
    # 1) running with local state backend, or
    # 2) postgres backend with local output storage (hybrid local dev setup), or
    # 3) S3 bucket is not configured (common local/dev setup).
    return (
        settings.state_backend == "local"
        or (
            settings.state_backend == "postgres"
            and settings.output_storage == "local"
        )
        or not settings.s3_bucket
    )


@router.post("/workflows/onboard")
async def onboard_workflow(
    file: UploadFile = File(...),
    workflow_name: str = Form(...),
    owner_id: str = Form(...),
    description: str | None = Form(None),
) -> dict[str, Any]:
    content = await file.read()
    if not content:
        raise AppError(400, "BAD_REQUEST", "Workflow file is empty")
    settings = get_settings()
    if not settings.database_url:
        raise AppError(500, "INTERNAL_ERROR", "DATABASE_URL is required")

    workflow_id = str(uuid.uuid4())
    key = (
        f"{settings.s3_workflows_prefix}/definitions/"
        f"{owner_id}/{workflow_id}.yaml"
    )
    if _use_local_workflow_definition_storage():
        # Save local workflow YAML under local_state_dir using relative key.
        local_path = Path(settings.local_state_dir) / key
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(content)
    else:
        if not settings.s3_bucket:
            raise AppError(500, "INTERNAL_ERROR", "S3_BUCKET is required")
        s3 = boto3.client("s3", region_name=settings.aws_region)
        try:
            s3.put_object(Bucket=settings.s3_bucket, Key=key, Body=content)
        except Exception as exc:
            raise AppError(503, "DEPENDENCY_ERROR", "Failed to store workflow in S3") from exc

    try:
        create_workflow(
            workflow_id=workflow_id,
            workflow_name=workflow_name,
            owner_id=owner_id,
            s3_location=key,
            description=description,
        )
    except Exception as exc:
        raise AppError(503, "DEPENDENCY_ERROR", "Failed to persist workflow metadata") from exc

    return {
        "workflow_id": workflow_id,
        "workflow_name": workflow_name,
        "owner_id": owner_id,
        "s3_location": key,
    }


@router.post("/workflows")
async def submit_workflow(
    workflow_id: str = Form(...),
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.database_url:
        raise AppError(500, "INTERNAL_ERROR", "DATABASE_URL is required")

    try:
        row = get_workflow_by_id(workflow_id)
    except Exception as exc:
        raise AppError(503, "DEPENDENCY_ERROR", "Failed to fetch workflow metadata") from exc
    if not row:
        raise AppError(404, "NOT_FOUND", "Workflow not found")
    workflow_name, owner_id, s3_location = row

    if _use_local_workflow_definition_storage():
        local_path = Path(settings.local_state_dir) / s3_location
        try:
            yaml_text = local_path.read_text(encoding="utf-8")
        except Exception as exc:
            raise AppError(500, "INTERNAL_ERROR", "Failed to load workflow YAML from local path") from exc
    else:
        if not settings.s3_bucket:
            raise AppError(500, "INTERNAL_ERROR", "S3_BUCKET is required")
        s3 = boto3.client("s3", region_name=settings.aws_region)
        try:
            resp = s3.get_object(Bucket=settings.s3_bucket, Key=s3_location)
        except Exception as exc:
            raise AppError(503, "DEPENDENCY_ERROR", "Failed to load workflow YAML from S3") from exc
        yaml_text = resp["Body"].read().decode("utf-8")

    try:
        config = parse_workflow_from_string(yaml_text)
    except Exception as exc:
        raise AppError(422, "VALIDATION_ERROR", "Invalid YAML")

    wf = config.workflow
    validate_workflow_routing(wf.nodes, wf.edges)
    prompt_warnings = collect_agent_prompt_warnings(wf.nodes)
    execution_order, nodes_by_id = topological_sort(wf.nodes, wf.edges)
    node_ids = [step["node_id"] for step in execution_order]

    store = StateStore()
    run_id = store.init_workflow(workflow_id, node_ids, owner_id=owner_id)

    runner = DagRunner()
    _running_workflows[workflow_id] = runner
    trace_id = new_trace_id()
    inc_workflow_run("started")
    profile = (wf.guardrailsProfile or "").strip() or None

    async def _background_run() -> None:
        try:
            await runner.run(
                workflow_id,
                execution_order,
                run_id,
                nodes_by_id,
                trace_id=trace_id,
                owner_id=owner_id,
                guardrails_profile=profile,
            )
            inc_workflow_run("completed")
        except Exception:
            import logging

            logging.getLogger(__name__).exception("Workflow %s failed", workflow_id)
            inc_workflow_run("failed")
        finally:
            reset_workflow_obs_context()
            _running_workflows.pop(workflow_id, None)

    asyncio.create_task(_background_run())

    return {
        "workflow_id": workflow_id,
        "workflow_name": workflow_name,
        "run_id": run_id,
        "owner_id": owner_id,
        "trace_id": trace_id,
        "status": "started",
        "nodes": node_ids,
        "prompt_warnings": prompt_warnings,
    }


@router.get("/workflows/{workflow_id}/runs/{run_id}/tokens")
async def get_run_tokens(workflow_id: str, run_id: str) -> dict[str, Any]:
    store = StateStore()
    data = store.get_run_token_usage(workflow_id, run_id=run_id)
    if not data:
        raise HTTPException(
            status_code=404,
            detail=f"Workflow {workflow_id} run {run_id} not found",
        )
    return data


@router.get("/workflows/{workflow_id}/runs/latest/tokens")
async def get_latest_run_tokens(workflow_id: str) -> dict[str, Any]:
    store = StateStore()
    data = store.get_run_token_usage(workflow_id, run_id=None)
    if not data or not data.get("run_id"):
        raise HTTPException(
            status_code=404,
            detail=f"No runs or unknown workflow {workflow_id}",
        )
    return data


@router.get("/workflows/{workflow_id}/status")
async def get_workflow_status(
    workflow_id: str,
    run_id: str | None = None,
) -> dict[str, Any]:
    store = StateStore()
    status = store.get_workflow_status(workflow_id, run_id=run_id)
    if status.get("status") == "unknown":
        raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found")
    return status


@router.get("/workflows/{workflow_id}/runs")
async def list_workflow_runs(workflow_id: str) -> dict[str, Any]:
    store = StateStore()
    runs = store.list_runs(workflow_id)
    return {"workflow_id": workflow_id, "runs": runs}


@router.get("/owners/{owner_id}/runs")
async def list_owner_runs(owner_id: str) -> dict[str, Any]:
    store = StateStore()
    try:
        runs = store.list_runs_for_owner(owner_id)
    except ValueError:
        raise HTTPException(
            status_code=501,
            detail="Listing runs by owner_id is only supported when STATE_BACKEND=postgres",
        )
    return {"owner_id": owner_id, "runs": runs}


@router.post("/workflows/{workflow_id}/cancel")
async def cancel_workflow(workflow_id: str) -> dict[str, str]:
    runner = _running_workflows.get(workflow_id)
    if runner is None:
        raise HTTPException(
            status_code=404,
            detail=f"Workflow {workflow_id} is not currently running in this process",
        )
    runner.cancel()
    return {"workflow_id": workflow_id, "status": "cancel_requested"}


@router.get("/workflows/{workflow_id}/nodes/{node_id}/output")
async def get_node_output(
    workflow_id: str,
    node_id: str,
    run_id: str | None = None,
) -> dict[str, Any]:
    store = StateStore()
    output = store.get_node_output(workflow_id, node_id, run_id=run_id)
    if output is None:
        status = store.get_workflow_status(workflow_id, run_id=run_id)
        node_status = status.get("nodes", {}).get(node_id)
        if node_status is None:
            raise HTTPException(
                status_code=404,
                detail=f"Node {node_id} not found in workflow {workflow_id}",
            )
        tel = node_status.get("telemetry") or {}
        if tel.get("output_persistence") == "ephemeral":
            raise HTTPException(
                status_code=404,
                detail=(
                    f"No persisted output for node {node_id} "
                    "(compliance: ephemeral inputNode; not retrievable via API)."
                ),
            )
        raise HTTPException(
            status_code=404,
            detail=f"No output yet for node {node_id} (status: {node_status.get('status', 'unknown')})",
        )

    run_id_resolved = run_id or store.get_workflow_status(workflow_id).get("run_id")

    truncated = False
    if len(output) > 5000:
        output = output[:5000]
        truncated = True

    response: dict[str, Any] = {
        "workflow_id": workflow_id,
        "run_id": run_id_resolved,
        "node_id": node_id,
        "output": output,
        "truncated": truncated,
    }
    settings = get_settings()
    response["backend"] = {
        "state_backend": settings.state_backend,
        "output_storage": settings.output_storage,
    }
    if truncated:
        response["note"] = (
            "Output truncated to 5000 characters; full output is available "
            "via the stored output_ref (local/S3)."
        )
    elif settings.state_backend == "postgres" and settings.output_storage == "local":
        response["note"] = (
            "In postgres state mode with local output storage, output_ref values are "
            "relative paths under LOCAL_STATE_DIR."
        )
    return response


@router.get("/workflows/{workflow_id}/latest-output")
async def get_latest_output(workflow_id: str) -> dict[str, Any]:
    store = StateStore()
    runs = store.list_runs(workflow_id)
    if not runs:
        raise HTTPException(status_code=404, detail=f"No runs for workflow {workflow_id}")

    latest = runs[0]
    run_id = latest["run_id"]

    status = store.get_workflow_status(workflow_id, run_id=run_id)
    nodes = status.get("nodes", {})
    if not nodes:
        raise HTTPException(status_code=404, detail="No nodes found for latest run")

    final_node_id: str | None = None
    for nid in nodes.keys():
        if nid.startswith("outputFileNode"):
            final_node_id = nid
            break
    if final_node_id is None:
        final_node_id = list(nodes.keys())[-1]

    node_entry = nodes.get(final_node_id, {})
    output_ref = node_entry.get("output_ref")
    output = store.get_node_output(workflow_id, final_node_id, run_id=run_id)
    run_status = status.get("status")

    truncated = False
    if output is not None and len(output) > 5000:
        output = output[:5000]
        truncated = True

    settings = get_settings()
    backend_info = {
        "state_backend": settings.state_backend,
        "output_storage": settings.output_storage,
    }

    owner_id = status.get("owner_id")

    response: dict[str, Any] = {
        "workflow_id": workflow_id,
        "run_id": run_id,
        "run_status": run_status,
        "node_id": final_node_id,
        "owner_id": owner_id,
        "output": output,
        "output_ref": output_ref,
        "truncated": truncated,
        "backend": backend_info,
    }
    if output is None:
        failed_node_id: str | None = None
        failed_node_status: str | None = None
        failed_node_error: str | None = None
        for nid, entry in nodes.items():
            if entry.get("status") == "failed":
                failed_node_id = nid
                failed_node_status = "failed"
                failed_node_error = entry.get("error_message")
                break
        if failed_node_id:
            response["error"] = {
                "node_id": failed_node_id,
                "status": failed_node_status,
                "error_message": failed_node_error,
            }
    if truncated:
        response["note"] = (
            "Output truncated to 5000 characters; full output is available "
            "via the stored output_ref (local/S3)."
        )
    elif settings.state_backend == "postgres" and settings.output_storage == "local":
        response["note"] = (
            "In postgres state mode with local output storage, output_ref is a "
            "relative path rooted at LOCAL_STATE_DIR."
        )
    return response

