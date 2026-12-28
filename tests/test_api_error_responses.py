from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from api import app


def test_validation_error_shape() -> None:
    client = TestClient(app)
    # Missing required workflow_id form field.
    resp = client.post("/workflows", data={})
    assert resp.status_code == 422
    body = resp.json()
    assert body["error_code"] == "VALIDATION_ERROR"
    assert "message" in body
    assert "details" in body


def test_onboard_dependency_error_shape(monkeypatch: Any) -> None:
    import routes.workflows as wf_routes

    class _Settings:
        database_url = "postgresql://dummy"
        state_backend = "local"
        local_state_dir = "./workflow_runs"
        s3_workflows_prefix = "workflows"
        s3_bucket = ""
        aws_region = "us-east-1"
        workflow_definition_storage = "auto"

    monkeypatch.setattr(wf_routes, "get_settings", lambda: _Settings())

    client = TestClient(app)
    resp = client.post(
        "/workflows/onboard",
        data={"workflow_name": "wf-a", "owner_id": "1", "description": "d"},
        files={"file": ("wf.yaml", b"workflow: {}", "text/plain")},
    )
    assert resp.status_code == 503
    body = resp.json()
    assert body["error_code"] == "DEPENDENCY_ERROR"
    assert body["message"] == "Failed to persist workflow metadata"


def test_latest_output_returns_error_fallback(monkeypatch: Any) -> None:
    import routes.workflows as wf_routes

    class _Store:
        def list_runs(self, workflow_id: str) -> list[dict[str, Any]]:
            _ = workflow_id
            return [{"run_id": "run-1"}]

        def get_workflow_status(self, workflow_id: str, run_id: str | None = None) -> dict[str, Any]:
            _ = workflow_id, run_id
            return {
                "status": "failed",
                "owner_id": "1",
                "nodes": {
                    "node-a": {"status": "failed", "error_message": "boom"},
                    "outputFileNode-final": {"status": "pending"},
                },
            }

        def get_node_output(self, workflow_id: str, node_id: str, run_id: str | None = None) -> str | None:
            _ = workflow_id, node_id, run_id
            return None

    class _Settings:
        state_backend = "postgres"
        output_storage = "local"
        workflow_definition_storage = "auto"

    monkeypatch.setattr(wf_routes, "StateStore", _Store)
    monkeypatch.setattr(wf_routes, "get_settings", lambda: _Settings())

    client = TestClient(app)
    resp = client.get("/workflows/wf-1/latest-output")
    assert resp.status_code == 200
    body = resp.json()
    assert body["run_status"] == "failed"
    assert body["output"] is None
    assert body["error"]["node_id"] == "node-a"
    assert body["error"]["error_message"] == "boom"
    assert body["backend"]["state_backend"] == "postgres"
    assert body["backend"]["output_storage"] == "local"
    assert "LOCAL_STATE_DIR" in body["note"]


def test_auto_definition_storage_uses_local_for_postgres_local_output(monkeypatch: Any) -> None:
    import routes.workflows as wf_routes

    class _Settings:
        workflow_definition_storage = "auto"
        state_backend = "postgres"
        output_storage = "local"
        s3_bucket = "configured-bucket"

    monkeypatch.setattr(wf_routes, "get_settings", lambda: _Settings())
    assert wf_routes._use_local_workflow_definition_storage() is True
