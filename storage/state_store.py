from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import boto3

from config import get_settings
from db.repositories import workflow_runs as workflow_runs_repo
from db.session import get_db
from storage.output_hooks import (
    maybe_decrypt_agent_output_from_blob,
    maybe_encrypt_agent_output_for_blob,
    should_skip_input_node_blob,
)

logger = logging.getLogger(__name__)

TERMINAL_NODE_STATUSES = ("completed", "failed", "cancelled", "skipped")


def _generate_run_id() -> str:
    """Return a unique run id: timestamp + short uuid, sortable by time."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    short = uuid.uuid4().hex[:8]
    return f"{ts}-{short}"


class StateStore:
    """Persist workflow / node status to local disk, S3, or Postgres.

    When state_backend is local/s3: status JSON and output files in that backend.
    When state_backend is postgres: status in DB; output files in local or S3 per output_storage.
    """

    def __init__(self) -> None:
        self._settings = get_settings()
        self._backend = self._settings.state_backend
        if self._backend == "postgres" and not self._settings.database_url:
            raise ValueError(
                "state_backend is 'postgres' but database_url is not set. "
                "Set DATABASE_URL in env or .env."
            )
        if self._backend == "postgres" and self._settings.output_storage == "local":
            try:
                Path(self._settings.local_state_dir).mkdir(parents=True, exist_ok=True)
            except Exception as exc:
                raise ValueError(
                    "output_storage is 'local' but LOCAL_STATE_DIR is not writable/creatable"
                ) from exc

    # -- public API ----------------------------------------------------------

    def save_node_status(
        self,
        workflow_id: str,
        run_id: str,
        node_id: str,
        status: str,
        result: str | None = None,
        *,
        node_type: str | None = None,
        telemetry: dict[str, Any] | None = None,
    ) -> None:
        """Record the status for a single node and optionally persist its output."""
        if self._backend == "postgres":
            self._save_node_status_postgres(
                workflow_id, run_id, node_id, status, result,
                node_type=node_type,
                telemetry=telemetry,
            )
            return
        workflow_status = self._load_workflow_status(workflow_id, run_id)
        if workflow_status.get("status") == "unknown":
            workflow_status = {
                "workflow_id": workflow_id,
                "run_id": run_id,
                "status": "running",
                "nodes": {},
            }

        node_entry = workflow_status.setdefault("nodes", {}).setdefault(
            node_id, {}
        )
        node_entry["status"] = status
        if node_type:
            node_entry["node_type"] = node_type
        now = datetime.now(timezone.utc).isoformat()

        if status == "running":
            node_entry["started_at"] = now
        elif status in ("completed", "failed", "cancelled", "skipped"):
            node_entry["completed_at"] = now

        tel_merge: dict[str, Any] = dict(telemetry or {})

        skip_blob = should_skip_input_node_blob(
            self._settings,
            node_type=node_type,
            status=status,
            result=result,
        )
        if result is not None:
            if skip_blob:
                tel_merge["output_persistence"] = "ephemeral"
                tel_merge["output_blob_skipped_reason"] = "compliance_input_node"
            else:
                blob_payload = result
                blob_payload, enc_extra = maybe_encrypt_agent_output_for_blob(
                    self._settings,
                    plaintext=blob_payload,
                    workflow_id=workflow_id,
                    run_id=run_id,
                    node_id=node_id,
                    node_type=node_type,
                    status=status,
                )
                tel_merge.update(enc_extra)
                output_ref = f"{self._run_prefix(workflow_id, run_id)}/{node_id}/output.txt"
                self._write(output_ref, blob_payload)
                node_entry["output_ref"] = output_ref
                if status == "failed":
                    # For failures, also store the full error/traceback inline for easy inspection.
                    node_entry["error_message"] = result

        if tel_merge:
            node_entry["telemetry"] = tel_merge
            lu = tel_merge.get("llm_usage")
            if isinstance(lu, dict) and any(
                lu.get(k) for k in ("input_tokens", "output_tokens", "total_tokens")
            ):
                self._accumulate_run_llm_totals(workflow_status, lu)

        node_statuses = [n.get("status") for n in workflow_status.get("nodes", {}).values()]
        any_failed = any(s == "failed" for s in node_statuses)
        any_running = any(s == "running" for s in node_statuses)
        all_done = all(s in ("completed", "failed", "cancelled", "skipped") for s in node_statuses)
        any_completed = any(s == "completed" for s in node_statuses)
        if any_failed:
            workflow_status["status"] = "failed"
        elif any_running:
            workflow_status["status"] = "running"
        elif all_done:
            workflow_status["status"] = "completed" if any_completed else "cancelled"

        self._save_workflow_status(workflow_id, run_id, workflow_status)

    @staticmethod
    def _accumulate_run_llm_totals(workflow_status: dict[str, Any], lu: dict[str, Any]) -> None:
        """Add node llm_usage dict into workflow_status ``llm_usage_totals``."""
        inp = int(lu.get("input_tokens") or 0)
        out = int(lu.get("output_tokens") or 0)
        tot = int(lu.get("total_tokens") or (inp + out))
        agg = workflow_status.setdefault(
            "llm_usage_totals",
            {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        )
        agg["input_tokens"] = int(agg.get("input_tokens") or 0) + inp
        agg["output_tokens"] = int(agg.get("output_tokens") or 0) + out
        agg["total_tokens"] = int(agg.get("total_tokens") or 0) + tot
        model = lu.get("model")
        if model:
            models = agg.setdefault("models_seen", [])
            if model not in models:
                models.append(model)

    def get_workflow_status(
        self, workflow_id: str, run_id: str | None = None
    ) -> dict[str, Any]:
        """Return status for the given run, or latest run if run_id is None."""
        if self._backend == "postgres":
            return self._get_workflow_status_postgres(workflow_id, run_id)
        if run_id is None:
            run_id = self._resolve_latest_run(workflow_id)
            if run_id is None:
                return {"workflow_id": workflow_id, "status": "unknown", "nodes": {}}
        return self._load_workflow_status(workflow_id, run_id)

    def get_node_output(
        self,
        workflow_id: str,
        node_id: str,
        run_id: str | None = None,
    ) -> str | None:
        """Return the stored output for a specific node, or None if not found."""
        if self._backend == "postgres":
            return self._get_node_output_postgres(workflow_id, node_id, run_id)
        if run_id is None:
            run_id = self._resolve_latest_run(workflow_id)
            if run_id is None:
                return None
        status = self._load_workflow_status(workflow_id, run_id)
        node_entry = status.get("nodes", {}).get(node_id)
        if not node_entry:
            return None
        output_ref = node_entry.get("output_ref")
        if not output_ref:
            return None
        raw = self._read(output_ref)
        if raw is None:
            return None
        nt = node_entry.get("node_type")
        return maybe_decrypt_agent_output_from_blob(
            self._settings,
            stored=raw,
            workflow_id=workflow_id,
            run_id=run_id,
            node_id=node_id,
            node_type=nt,
        )

    def init_workflow(
        self,
        workflow_id: str,
        node_ids: list[str],
        owner_id: str | None = None,
    ) -> str:
        """Create the initial status document for a new run; return run_id."""
        if self._backend == "postgres":
            return self._init_workflow_postgres(workflow_id, node_ids, owner_id)
        run_id = _generate_run_id()
        status: dict[str, Any] = {
            "workflow_id": workflow_id,
            "run_id": run_id,
            "owner_id": owner_id,
            "status": "pending",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "llm_usage_totals": {
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
            },
            "nodes": {nid: {"status": "pending"} for nid in node_ids},
        }
        self._save_workflow_status(workflow_id, run_id, status)
        return run_id

    def get_run_token_usage(
        self, workflow_id: str, run_id: str | None = None
    ) -> dict[str, Any]:
        """Build §1.7 token payload: totals + per-node (from persisted telemetry)."""
        st = self.get_workflow_status(workflow_id, run_id=run_id)
        if st.get("status") == "unknown" or not st.get("run_id"):
            return {}
        rid = st.get("run_id") or run_id or ""
        nodes_in = st.get("nodes", {})
        nodes_out: list[dict[str, Any]] = []
        inp_t = out_t = tot_t = 0
        models: list[str] = []
        for nid in sorted(nodes_in.keys()):
            entry = nodes_in[nid]
            tel = entry.get("telemetry") or {}
            lu = tel.get("llm_usage")
            node_type = tel.get("node_type") or entry.get("node_type")
            item: dict[str, Any] = {
                "node_id": nid,
                "node_type": node_type,
                "status": entry.get("status"),
                "llm_usage": None,
            }
            if isinstance(lu, dict) and (
                lu.get("input_tokens") or lu.get("output_tokens") or lu.get("total_tokens")
            ):
                it = int(lu.get("input_tokens") or 0)
                ot = int(lu.get("output_tokens") or 0)
                tt = int(lu.get("total_tokens") or (it + ot))
                m = lu.get("model")
                item["llm_usage"] = {
                    "input_tokens": it,
                    "output_tokens": ot,
                    "total_tokens": tt,
                    "model": m,
                }
                inp_t += it
                out_t += ot
                tot_t += tt
                if m and m not in models:
                    models.append(str(m))
            nodes_out.append(item)
        agg = st.get("llm_usage_totals") or {}
        if not (inp_t or out_t) and isinstance(agg, dict):
            inp_t = int(agg.get("input_tokens") or 0)
            out_t = int(agg.get("output_tokens") or 0)
            tot_t = int(agg.get("total_tokens") or (inp_t + out_t))
            models = list(agg.get("models_seen") or models)
        primary = models[0] if len(models) == 1 else ("mixed" if len(models) > 1 else None)
        return {
            "workflow_id": workflow_id,
            "run_id": rid,
            "totals": {
                "input_tokens": inp_t,
                "output_tokens": out_t,
                "total_tokens": tot_t or (inp_t + out_t),
                "primary_model": primary,
            },
            "nodes": nodes_out,
        }

    def list_runs(self, workflow_id: str) -> list[dict[str, Any]]:
        """Return run_ids (and started_at when available) for the workflow, newest first."""
        if self._backend == "postgres":
            return self._list_runs_postgres(workflow_id)
        run_ids = self._list_run_ids(workflow_id)
        out: list[dict[str, Any]] = []
        for rid in run_ids:
            st = self._load_workflow_status(workflow_id, rid)
            out.append({
                "run_id": rid,
                "status": st.get("status", "unknown"),
                "started_at": st.get("started_at"),
            })
        return out

    def list_runs_for_owner(self, owner_id: str) -> list[dict[str, Any]]:
        """Return runs for a given owner_id (postgres backend only)."""
        if self._backend != "postgres":
            raise ValueError(
                "Listing runs by owner_id is only supported when state_backend='postgres'"
            )
        return self._list_runs_for_owner_postgres(owner_id)

    # -- internal helpers ----------------------------------------------------

    def _run_prefix(self, workflow_id: str, run_id: str) -> str:
        return f"{self._settings.s3_workflows_prefix}/{workflow_id}/{run_id}"

    def _node_output_ref(self, workflow_id: str, run_id: str, node_id: str) -> str:
        """Build the persisted output reference for a node output.

        ``output_ref`` is the single authoritative location field:
        - when ``output_storage == "s3"``, this is the S3 object key;
        - when ``output_storage == "local"``, this is the local relative key/path.
        """
        return f"{self._run_prefix(workflow_id, run_id)}/{node_id}/output.txt"

    def _status_key(self, workflow_id: str, run_id: str) -> str:
        return f"{self._run_prefix(workflow_id, run_id)}/status.json"

    def _load_workflow_status(
        self, workflow_id: str, run_id: str
    ) -> dict[str, Any]:
        key = self._status_key(workflow_id, run_id)
        raw = self._read(key)
        if raw is None:
            return {"workflow_id": workflow_id, "run_id": run_id, "status": "unknown", "nodes": {}}
        data = json.loads(raw)
        data.setdefault("run_id", run_id)
        return data

    def _save_workflow_status(
        self, workflow_id: str, run_id: str, data: dict[str, Any]
    ) -> None:
        key = self._status_key(workflow_id, run_id)
        self._write(key, json.dumps(data, indent=2))

    def _resolve_latest_run(self, workflow_id: str) -> str | None:
        run_ids = self._list_run_ids(workflow_id)
        return run_ids[0] if run_ids else None

    def _list_run_ids(self, workflow_id: str) -> list[str]:
        """Return run_id list for workflow, newest first (by run_id string sort)."""
        if self._backend == "local":
            base = Path(self._settings.local_state_dir) / self._settings.s3_workflows_prefix / workflow_id
            if not base.exists() or not base.is_dir():
                return []
            run_ids = [d.name for d in base.iterdir() if d.is_dir()]
        else:
            run_ids = self._list_run_ids_s3(workflow_id)
        run_ids.sort(reverse=True)
        return run_ids

    def _list_run_ids_s3(self, workflow_id: str) -> list[str]:
        prefix = f"{self._settings.s3_workflows_prefix}/{workflow_id}/"
        s3 = self._s3_client()
        paginator = s3.get_paginator("list_objects_v2")
        run_ids: list[str] = []
        for page in paginator.paginate(Bucket=self._settings.s3_bucket, Prefix=prefix, Delimiter="/"):
            for prefix_obj in page.get("CommonPrefixes", []):
                p = prefix_obj.get("Prefix", "").rstrip("/")
                if p:
                    run_id = p.split("/")[-1]
                    run_ids.append(run_id)
        return run_ids

    # -- Postgres: output file I/O (local or S3 per output_storage) ----------

    def _write_output(self, key: str, content: str) -> None:
        """Write output content to local or S3 when backend is postgres."""
        if self._settings.output_storage == "local":
            self._write_local(key, content)
        else:
            self._write_s3(key, content)

    def _read_output(self, key: str) -> str | None:
        """Read output content from local or S3 when backend is postgres."""
        if self._settings.output_storage == "local":
            return self._read_local(key)
        return self._read_s3(key)

    # -- Postgres backend ----------------------------------------------------

    def _pg_conn(self):
        return get_db()

    def _init_workflow_postgres(
        self,
        workflow_id: str,
        node_ids: list[str],
        owner_id: str | None = None,
    ) -> str:
        run_id = _generate_run_id()
        started_at = datetime.now(timezone.utc)
        with self._pg_conn() as session:
            workflow_runs_repo.init_workflow(
                session,
                workflow_id=workflow_id,
                run_id=run_id,
                node_ids=node_ids,
                owner_id=owner_id,
                started_at=started_at,
            )
        return run_id

    def _save_node_status_postgres(
        self,
        workflow_id: str,
        run_id: str,
        node_id: str,
        status: str,
        result: str | None,
        *,
        node_type: str | None = None,
        telemetry: dict[str, Any] | None = None,
    ) -> None:
        now = datetime.now(timezone.utc)
        tel_merge: dict[str, Any] = dict(telemetry or {})
        output_ref: str | None = None
        skip_blob = should_skip_input_node_blob(
            self._settings,
            node_type=node_type,
            status=status,
            result=result,
        )
        if result is not None:
            if skip_blob:
                tel_merge["output_persistence"] = "ephemeral"
                tel_merge["output_blob_skipped_reason"] = "compliance_input_node"
            else:
                blob_payload = result
                blob_payload, enc_extra = maybe_encrypt_agent_output_for_blob(
                    self._settings,
                    plaintext=blob_payload,
                    workflow_id=workflow_id,
                    run_id=run_id,
                    node_id=node_id,
                    node_type=node_type,
                    status=status,
                )
                tel_merge.update(enc_extra)
                output_ref = self._node_output_ref(workflow_id, run_id, node_id)
                self._write_output(output_ref, blob_payload)

        final_telemetry = tel_merge if tel_merge else telemetry

        with self._pg_conn() as session:
            workflow_runs_repo.upsert_node_status(
                session,
                workflow_id=workflow_id,
                run_id=run_id,
                node_id=node_id,
                status=status,
                now=now,
                output_ref=output_ref,
                error_message=result if status == "failed" else None,
                node_type=node_type,
                telemetry=final_telemetry,
            )
            workflow_runs_repo.recalculate_and_set_run_status(
                session,
                workflow_id=workflow_id,
                run_id=run_id,
                now=now,
            )

    def set_run_status(
        self,
        workflow_id: str,
        run_id: str,
        status: str,
        *,
        completed_at: datetime | None = None,
    ) -> None:
        """Explicitly update run-level status for terminal workflow events."""
        if self._backend == "postgres":
            with self._pg_conn() as conn:
                self._set_run_status_postgres(
                    conn,
                    workflow_id,
                    run_id,
                    status,
                    completed_at=completed_at,
                )
            return
        wf = self._load_workflow_status(workflow_id, run_id)
        if wf.get("status") == "unknown":
            return
        wf["status"] = status
        if completed_at:
            wf["completed_at"] = completed_at.isoformat()
        elif status in ("completed", "failed", "cancelled"):
            wf["completed_at"] = datetime.now(timezone.utc).isoformat()
        self._save_workflow_status(workflow_id, run_id, wf)

    def _set_run_status_postgres(
        self,
        conn: Any,
        workflow_id: str,
        run_id: str,
        status: str,
        *,
        completed_at: datetime | None = None,
    ) -> None:
        workflow_runs_repo.set_run_status(
            conn,
            workflow_id=workflow_id,
            run_id=run_id,
            status=status,
            completed_at=completed_at,
        )

    def _get_workflow_status_postgres(
        self, workflow_id: str, run_id: str | None
    ) -> dict[str, Any]:
        with self._pg_conn() as session:
            return workflow_runs_repo.get_workflow_status(
                session,
                workflow_id=workflow_id,
                run_id=run_id,
            )

    def _get_node_output_postgres(
        self,
        workflow_id: str,
        node_id: str,
        run_id: str | None,
    ) -> str | None:
        if run_id is None:
            status = self._get_workflow_status_postgres(workflow_id, None)
            run_id = status.get("run_id")
            if not run_id:
                return None
        with self._pg_conn() as session:
            output_ref = workflow_runs_repo.get_node_output_ref(
                session,
                workflow_id=workflow_id,
                run_id=run_id,
                node_id=node_id,
            )
            if not output_ref:
                return None
        raw = self._read_output(output_ref)
        if raw is None:
            return None
        st = self._get_workflow_status_postgres(workflow_id, run_id)
        node_entry = st.get("nodes", {}).get(node_id, {})
        nt = node_entry.get("node_type")
        return maybe_decrypt_agent_output_from_blob(
            self._settings,
            stored=raw,
            workflow_id=workflow_id,
            run_id=run_id,
            node_id=node_id,
            node_type=nt,
        )

    def _list_runs_postgres(self, workflow_id: str) -> list[dict[str, Any]]:
        with self._pg_conn() as session:
            return workflow_runs_repo.list_runs(session, workflow_id=workflow_id)

    def _list_runs_for_owner_postgres(self, owner_id: str) -> list[dict[str, Any]]:
        with self._pg_conn() as session:
            return workflow_runs_repo.list_runs_for_owner(session, owner_id=owner_id)

    # -- backend I/O ---------------------------------------------------------

    def _write(self, key: str, content: str) -> None:
        if self._backend == "local":
            self._write_local(key, content)
        else:
            self._write_s3(key, content)

    def _read(self, key: str) -> str | None:
        if self._backend == "local":
            return self._read_local(key)
        return self._read_s3(key)

    def _write_local(self, key: str, content: str) -> None:
        base = Path(self._settings.local_state_dir)
        path = base / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def _read_local(self, key: str) -> str | None:
        base = Path(self._settings.local_state_dir)
        path = base / key
        if not path.exists():
            return None
        return path.read_text(encoding="utf-8")

    def _write_s3(self, key: str, content: str) -> None:
        s3 = self._s3_client()
        s3.put_object(
            Bucket=self._settings.s3_bucket,
            Key=key,
            Body=content.encode("utf-8"),
        )

    def _read_s3(self, key: str) -> str | None:
        s3 = self._s3_client()
        try:
            resp = s3.get_object(
                Bucket=self._settings.s3_bucket, Key=key
            )
            return resp["Body"].read().decode("utf-8")
        except s3.exceptions.NoSuchKey:
            return None

    def _s3_client(self):
        return boto3.client("s3", region_name=self._settings.aws_region)
