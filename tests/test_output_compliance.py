"""Ephemeral inputNode blob skip + optional agent output encryption."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
import pytest

_root = Path(__file__).resolve().parents[1]
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from storage import output_hooks


@pytest.fixture(autouse=True)
def _clear_hook_cache() -> Any:
    output_hooks.load_callable.cache_clear()
    yield
    output_hooks.load_callable.cache_clear()


def _settings(**kwargs: Any) -> Any:
    base = dict(
        state_backend="local",
        database_url="",
        output_storage="local",
        local_state_dir="./workflow_runs",
        s3_workflows_prefix="workflows",
        s3_bucket="",
        aws_region="us-east-1",
        persist_input_node_output_to_blob=True,
        agent_output_encrypt_enabled=False,
        agent_output_encrypt_callable="",
        agent_output_decrypt_callable="",
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_skip_input_blob_no_write(monkeypatch: Any, tmp_path: Path) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(
        mod,
        "get_settings",
        lambda: _settings(
            local_state_dir=str(tmp_path),
            persist_input_node_output_to_blob=False,
        ),
    )
    st = mod.StateStore()
    writes: list[tuple[str, str]] = []

    def capture_write(key: str, content: str) -> None:
        writes.append((key, content))

    monkeypatch.setattr(st, "_write", capture_write)

    st.save_node_status(
        "wf-1",
        "run-1",
        "in-1",
        "completed",
        "secret customer payload",
        node_type="inputNode",
        telemetry={"node_type": "inputNode"},
    )

    out_keys = [k for k, _ in writes if k.endswith("/in-1/output.txt")]
    assert not out_keys, "inputNode output file should not be written"

    status_key = [k for k, _ in writes if k.endswith("/status.json")]
    assert status_key
    payload = json.loads(writes[-1][1])
    node = payload["nodes"]["in-1"]
    assert "output_ref" not in node
    assert node["telemetry"].get("output_persistence") == "ephemeral"


def test_input_blob_still_written_when_flag_true(monkeypatch: Any, tmp_path: Path) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(
        mod,
        "get_settings",
        lambda: _settings(
            local_state_dir=str(tmp_path),
            persist_input_node_output_to_blob=True,
        ),
    )
    st = mod.StateStore()
    writes: list[tuple[str, str]] = []

    monkeypatch.setattr(st, "_write", lambda k, c: writes.append((k, c)))

    st.save_node_status(
        "wf-1",
        "run-1",
        "in-1",
        "completed",
        "payload",
        node_type="inputNode",
    )
    assert any(k.endswith("/in-1/output.txt") for k, _ in writes)


def test_agent_encrypt_roundtrip_via_filesystem(monkeypatch: Any, tmp_path: Path) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(
        mod,
        "get_settings",
        lambda: _settings(
            local_state_dir=str(tmp_path),
            agent_output_encrypt_enabled=True,
            agent_output_encrypt_callable="test_support.encrypt_stubs:stub_encrypt",
            agent_output_decrypt_callable="test_support.encrypt_stubs:stub_decrypt",
        ),
    )
    st = mod.StateStore()
    st.save_node_status(
        "wf-1",
        "run-1",
        "ag-1",
        "completed",
        "hello",
        node_type="agentNode",
        telemetry={},
    )

    out_path = (
        tmp_path / "workflows" / "wf-1" / "run-1" / "ag-1" / "output.txt"
    )
    assert out_path.exists()
    body = out_path.read_text(encoding="utf-8")
    assert body.startswith(output_hooks.ENC_VERSIONED_PREFIX)
    inner = body[len(output_hooks.ENC_VERSIONED_PREFIX) :]
    assert inner == "xolleh"

    got = st.get_node_output("wf-1", "ag-1", run_id="run-1")
    assert got == "hello"


def test_failed_input_still_persisted_when_compliance_off(monkeypatch: Any, tmp_path: Path) -> None:
    import storage.state_store as mod

    monkeypatch.setattr(
        mod,
        "get_settings",
        lambda: _settings(
            local_state_dir=str(tmp_path),
            persist_input_node_output_to_blob=False,
        ),
    )
    st = mod.StateStore()
    writes: list[str] = []

    monkeypatch.setattr(st, "_write", lambda k, c: writes.append(k))

    st.save_node_status(
        "wf-1",
        "run-1",
        "in-1",
        "failed",
        "traceback here",
        node_type="inputNode",
    )
    assert any(k.endswith("/in-1/output.txt") for k in writes)
