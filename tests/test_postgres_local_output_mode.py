from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from config import Settings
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


def test_settings_require_database_url_for_postgres() -> None:
    with pytest.raises(ValueError):
        Settings(state_backend="postgres", database_url="")


def test_settings_require_s3_bucket_for_s3_output() -> None:
    with pytest.raises(ValueError):
        Settings(output_storage="s3", s3_bucket="")


def test_postgres_backend_creates_local_output_dir(monkeypatch: Any, tmp_path: Path) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings(tmp_path=tmp_path))
    StateStore()
    assert tmp_path.exists()


def test_set_run_status_uses_postgres_helper(monkeypatch: Any, tmp_path: Path) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings(tmp_path=tmp_path))
    st = StateStore()
    called: dict[str, Any] = {}

    @contextmanager
    def _fake_conn():
        yield object()

    monkeypatch.setattr(st, "_pg_conn", _fake_conn)

    def _capture(conn: Any, workflow_id: str, run_id: str, status: str, *, completed_at: Any = None) -> None:
        called["workflow_id"] = workflow_id
        called["run_id"] = run_id
        called["status"] = status
        called["completed_at"] = completed_at

    monkeypatch.setattr(st, "_set_run_status_postgres", _capture)
    st.set_run_status("wf-1", "run-1", "completed")
    assert called["workflow_id"] == "wf-1"
    assert called["run_id"] == "run-1"
    assert called["status"] == "completed"


def test_write_and_read_output_local_in_postgres_mode(monkeypatch: Any, tmp_path: Path) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings(tmp_path=tmp_path))
    st = StateStore()
    key = "workflows/wf-1/run-1/node-1/output.txt"
    st._write_output(key, "hello")
    data = st._read_output(key)
    assert data == "hello"
