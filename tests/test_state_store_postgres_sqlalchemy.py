from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from storage.state_store import StateStore


def _settings(*, tmp_path: Path) -> Any:
    return SimpleNamespace(
        state_backend="postgres",
        database_url="postgresql://postgres:postgres@localhost:5432/postgres",
        output_storage="local",
        local_state_dir=str(tmp_path),
        s3_workflows_prefix="workflows",
        s3_bucket="bucket",
        aws_region="us-east-1",
        workflow_definition_storage="auto",
    )


def test_init_workflow_postgres_uses_repository(monkeypatch: Any, tmp_path: Path) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings(tmp_path=tmp_path))
    st = StateStore()
    called: dict[str, Any] = {}

    @contextmanager
    def _fake_session():
        yield object()

    monkeypatch.setattr(st, "_pg_conn", _fake_session)

    def _capture(session: Any, **kwargs: Any) -> str:
        called.update(kwargs)
        return kwargs["run_id"]

    monkeypatch.setattr(mod.workflow_runs_repo, "init_workflow", _capture)
    run_id = st._init_workflow_postgres("wf-1", ["n-1", "n-2"], owner_id="u-1")
    assert run_id
    assert called["workflow_id"] == "wf-1"
    assert called["node_ids"] == ["n-1", "n-2"]
    assert called["owner_id"] == "u-1"


def test_save_node_status_postgres_updates_run_status(monkeypatch: Any, tmp_path: Path) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings(tmp_path=tmp_path))
    st = StateStore()
    calls: list[str] = []

    @contextmanager
    def _fake_session():
        yield object()

    monkeypatch.setattr(st, "_pg_conn", _fake_session)
    monkeypatch.setattr(st, "_write_output", lambda key, content: calls.append(f"write:{key}"))

    def _upsert(session: Any, **kwargs: Any) -> None:
        calls.append(f"upsert:{kwargs['status']}")

    def _recalc(session: Any, **kwargs: Any) -> str:
        calls.append("recalc")
        return "completed"

    monkeypatch.setattr(mod.workflow_runs_repo, "upsert_node_status", _upsert)
    monkeypatch.setattr(mod.workflow_runs_repo, "recalculate_and_set_run_status", _recalc)

    st._save_node_status_postgres("wf-1", "run-1", "node-1", "completed", "ok")
    assert any(item.startswith("write:") for item in calls)
    assert "upsert:completed" in calls
    assert "recalc" in calls


def test_get_workflow_status_postgres_delegates_to_repository(
    monkeypatch: Any, tmp_path: Path
) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings(tmp_path=tmp_path))
    st = StateStore()

    @contextmanager
    def _fake_session():
        yield object()

    monkeypatch.setattr(st, "_pg_conn", _fake_session)

    expected = {"workflow_id": "wf-1", "run_id": "run-1", "status": "completed", "nodes": {}}
    monkeypatch.setattr(mod.workflow_runs_repo, "get_workflow_status", lambda *args, **kwargs: expected)
    out = st._get_workflow_status_postgres("wf-1", "run-1")
    assert out == expected


def test_get_node_output_postgres_reads_output_ref(monkeypatch: Any, tmp_path: Path) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings(tmp_path=tmp_path))
    st = StateStore()

    @contextmanager
    def _fake_session():
        yield object()

    monkeypatch.setattr(st, "_pg_conn", _fake_session)
    monkeypatch.setattr(
        mod.workflow_runs_repo,
        "get_node_output_ref",
        lambda *args, **kwargs: "workflows/wf-1/run-1/node-1/output.txt",
    )
    monkeypatch.setattr(st, "_read_output", lambda key: f"payload:{key}")
    out = st._get_node_output_postgres("wf-1", "node-1", "run-1")
    assert out == "payload:workflows/wf-1/run-1/node-1/output.txt"
