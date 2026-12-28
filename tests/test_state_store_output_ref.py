from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from storage.state_store import StateStore


def _settings(*, output_storage: str) -> Any:
    return SimpleNamespace(
        state_backend="postgres",
        database_url="postgres://example",
        output_storage=output_storage,
        s3_workflows_prefix="workflows",
        local_state_dir="./workflow_runs",
        s3_bucket="bucket",
        aws_region="us-east-1",
    )


def test_node_output_ref_format(monkeypatch: Any) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings(output_storage="s3"))
    st = StateStore()
    out_ref = st._node_output_ref("wf-a", "run-a", "node-a")
    assert out_ref == "workflows/wf-a/run-a/node-a/output.txt"


def test_write_output_routing_by_output_storage(monkeypatch: Any) -> None:
    import storage.state_store as mod

    writes: list[str] = []

    # local mode routes to _write_local
    monkeypatch.setattr(mod, "get_settings", lambda: _settings(output_storage="local"))
    st_local = StateStore()
    monkeypatch.setattr(st_local, "_write_local", lambda key, content: writes.append(f"local:{key}"))
    monkeypatch.setattr(st_local, "_write_s3", lambda key, content: writes.append(f"s3:{key}"))
    st_local._write_output("workflows/wf/r/n/output.txt", "x")
    assert writes[-1].startswith("local:")

    # s3 mode routes to _write_s3; output_ref is interpreted as S3 key.
    monkeypatch.setattr(mod, "get_settings", lambda: _settings(output_storage="s3"))
    st_s3 = StateStore()
    monkeypatch.setattr(st_s3, "_write_local", lambda key, content: writes.append(f"local:{key}"))
    monkeypatch.setattr(st_s3, "_write_s3", lambda key, content: writes.append(f"s3:{key}"))
    st_s3._write_output("workflows/wf/r/n/output.txt", "x")
    assert writes[-1] == "s3:workflows/wf/r/n/output.txt"


def test_local_status_precedence_failed_over_completed(monkeypatch: Any) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(
        mod,
        "get_settings",
        lambda: SimpleNamespace(
            state_backend="local",
            database_url="",
            output_storage="local",
            s3_workflows_prefix="workflows",
            local_state_dir="./workflow_runs",
            s3_bucket="",
            aws_region="us-east-1",
        ),
    )
    st = StateStore()
    monkeypatch.setattr(st, "_write", lambda key, content: None)
    st._load_workflow_status = lambda workflow_id, run_id: {  # type: ignore[method-assign]
        "workflow_id": workflow_id,
        "run_id": run_id,
        "status": "running",
        "nodes": {
            "n1": {"status": "completed"},
            "n2": {"status": "failed"},
        },
    }
    captured: dict[str, Any] = {}
    st._save_workflow_status = lambda w, r, data: captured.update(data)  # type: ignore[method-assign]
    st.save_node_status("wf", "run", "n1", "completed", None)
    assert captured["status"] == "failed"
