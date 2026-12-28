from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import WorkflowRun, WorkflowRunNode

TERMINAL_NODE_STATUSES = ("completed", "failed", "cancelled", "skipped")


def init_workflow(
    session: Session,
    *,
    workflow_id: str,
    run_id: str,
    node_ids: list[str],
    owner_id: str | None,
    started_at: datetime,
) -> str:
    session.add(
        WorkflowRun(
            workflow_id=workflow_id,
            run_id=run_id,
            status="pending",
            started_at=started_at,
            owner_id=owner_id,
            llm_usage_totals={"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        )
    )
    for node_id in node_ids:
        session.add(
            WorkflowRunNode(
                workflow_id=workflow_id,
                run_id=run_id,
                node_id=node_id,
                status="pending",
            )
        )
    return run_id


def upsert_node_status(
    session: Session,
    *,
    workflow_id: str,
    run_id: str,
    node_id: str,
    status: str,
    now: datetime,
    output_ref: str | None,
    error_message: str | None,
    node_type: str | None,
    telemetry: dict[str, Any] | None,
) -> None:
    node = session.get(WorkflowRunNode, (workflow_id, run_id, node_id))
    if node is None:
        node = WorkflowRunNode(
            workflow_id=workflow_id,
            run_id=run_id,
            node_id=node_id,
            status=status,
            started_at=now if status == "running" else None,
            completed_at=now if status in TERMINAL_NODE_STATUSES else None,
            error_message=error_message,
            output_ref=output_ref,
            node_type=node_type,
            telemetry=telemetry,
        )
        session.add(node)
        return

    node.status = status
    if status == "running" and node.started_at is None:
        node.started_at = now
    if status in TERMINAL_NODE_STATUSES:
        node.completed_at = now
    if error_message is not None:
        node.error_message = error_message
    if output_ref is not None:
        node.output_ref = output_ref
    if node_type is not None and not node.node_type:
        node.node_type = node_type
    if telemetry is not None:
        node.telemetry = telemetry


def recalculate_and_set_run_status(
    session: Session,
    *,
    workflow_id: str,
    run_id: str,
    now: datetime,
) -> str:
    statuses = session.scalars(
        select(WorkflowRunNode.status).where(
            WorkflowRunNode.workflow_id == workflow_id,
            WorkflowRunNode.run_id == run_id,
        )
    ).all()

    any_failed = any(s == "failed" for s in statuses)
    any_running = any(s == "running" for s in statuses)
    all_done = all(s in TERMINAL_NODE_STATUSES for s in statuses) if statuses else False
    any_completed = any(s == "completed" for s in statuses)
    if any_failed:
        run_status = "failed"
    elif any_running:
        run_status = "running"
    elif all_done:
        run_status = "completed" if any_completed else "cancelled"
    else:
        run_status = "pending"
    set_run_status(
        session,
        workflow_id=workflow_id,
        run_id=run_id,
        status=run_status,
        completed_at=now if run_status in ("completed", "failed", "cancelled") else None,
    )
    return run_status


def set_run_status(
    session: Session,
    *,
    workflow_id: str,
    run_id: str,
    status: str,
    completed_at: datetime | None = None,
) -> None:
    run = session.get(WorkflowRun, (workflow_id, run_id))
    if run is None:
        return
    run.status = status
    if completed_at is not None:
        run.completed_at = completed_at


def get_workflow_status(
    session: Session,
    *,
    workflow_id: str,
    run_id: str | None,
) -> dict[str, Any]:
    if run_id is None:
        run = session.scalars(
            select(WorkflowRun)
            .where(WorkflowRun.workflow_id == workflow_id)
            .order_by(WorkflowRun.started_at.desc())
            .limit(1)
        ).first()
        if run is None:
            return {"workflow_id": workflow_id, "status": "unknown", "nodes": {}}
        run_id = run.run_id
    else:
        run = session.get(WorkflowRun, (workflow_id, run_id))

    if run is None:
        return {"workflow_id": workflow_id, "run_id": run_id, "status": "unknown", "nodes": {}}

    nodes_rows = session.scalars(
        select(WorkflowRunNode).where(
            WorkflowRunNode.workflow_id == workflow_id,
            WorkflowRunNode.run_id == run_id,
        )
    ).all()
    nodes: dict[str, dict[str, Any]] = {}
    llm_totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    models_seen: list[str] = []
    for row in nodes_rows:
        nodes[row.node_id] = {"status": row.status}
        if row.started_at is not None:
            nodes[row.node_id]["started_at"] = row.started_at.isoformat()
        if row.completed_at is not None:
            nodes[row.node_id]["completed_at"] = row.completed_at.isoformat()
        if row.output_ref:
            nodes[row.node_id]["output_ref"] = row.output_ref
        if row.error_message:
            nodes[row.node_id]["error_message"] = row.error_message
        if row.node_type:
            nodes[row.node_id]["node_type"] = row.node_type
        if row.telemetry:
            nodes[row.node_id]["telemetry"] = row.telemetry
            lu = row.telemetry.get("llm_usage") if isinstance(row.telemetry, dict) else None
            if isinstance(lu, dict):
                it = int(lu.get("input_tokens") or 0)
                ot = int(lu.get("output_tokens") or 0)
                tt = int(lu.get("total_tokens") or (it + ot))
                llm_totals["input_tokens"] += it
                llm_totals["output_tokens"] += ot
                llm_totals["total_tokens"] += tt
                model = lu.get("model")
                if model and model not in models_seen:
                    models_seen.append(str(model))

    if models_seen:
        llm_totals["models_seen"] = models_seen

    return {
        "workflow_id": workflow_id,
        "run_id": run_id,
        "status": run.status,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "owner_id": run.owner_id,
        "llm_usage_totals": llm_totals,
        "nodes": nodes,
    }


def get_node_output_ref(
    session: Session,
    *,
    workflow_id: str,
    run_id: str,
    node_id: str,
) -> str | None:
    node = session.get(WorkflowRunNode, (workflow_id, run_id, node_id))
    return node.output_ref if node else None


def list_runs(session: Session, *, workflow_id: str) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(WorkflowRun)
        .where(WorkflowRun.workflow_id == workflow_id)
        .order_by(WorkflowRun.started_at.desc())
    ).all()
    return [
        {
            "run_id": r.run_id,
            "status": r.status,
            "started_at": r.started_at.isoformat() if r.started_at else None,
        }
        for r in rows
    ]


def list_runs_for_owner(session: Session, *, owner_id: str) -> list[dict[str, Any]]:
    from sqlalchemy import text

    rows = session.execute(
        text(
            """
            SELECT wr.workflow_id::text, w.workflow_name, wr.run_id, wr.status, wr.started_at
            FROM workflow_runs wr
            JOIN workflows w ON wr.workflow_id = w.workflow_id
            WHERE w.owner_id = :owner_id
            ORDER BY wr.started_at DESC
            """
        ),
        {"owner_id": owner_id},
    ).all()
    return [
        {
            "workflow_id": row[0],
            "workflow_name": row[1],
            "run_id": row[2],
            "status": row[3],
            "started_at": row[4].isoformat() if row[4] else None,
        }
        for row in rows
    ]
