from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from api import app

MINIMAL_VALID_YAML = """
workflow:
  workflow_id: tpl_test_min
  execution_config:
    input_config:
      node_id: n1
      inputs: {}
      customcode_config: {}
      agent_config: {}
      output_config: []
  nodes:
    - id: n1
      type: inputNode
      position: { x: 0, y: 0 }
      data:
        label: i
        configured: true
        genericInputData:
          format: text
          sourceType: local
          local_path: x.txt
    - id: n2
      type: agentNode
      position: { x: 1, y: 0 }
      data:
        label: a
        configured: true
        customAgentConfig:
          role: r
          goal: g
          taskDescription: t
          expectedOutput: e
  edges:
    - id: e1
      source: n1
      target: n2
""".strip()


def _settings(
    *,
    admin_key: str = "secret",
    database_url: str = "postgresql://u:p@localhost/db",
) -> Any:
    return MagicMock(
        database_url=database_url,
        sample_templates_admin_key=admin_key,
        sample_templates_max_yaml_bytes=0,
    )


def test_list_templates_public(monkeypatch: Any) -> None:
    import routes.sample_templates as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings())
    monkeypatch.setattr(
        mod.templates_repo,
        "list_templates",
        lambda **kw: [
            {
                "template_id": "550e8400-e29b-41d4-a716-446655440000",
                "slug": "a",
                "title": "A",
                "description": None,
                "category": "sample",
                "tags": ["x"],
                "sort_order": 0,
                "is_published": True,
                "created_at": datetime(2024, 1, 1, tzinfo=timezone.utc),
                "updated_at": datetime(2024, 1, 2, tzinfo=timezone.utc),
            }
        ],
    )

    client = TestClient(app)
    r = client.get("/sample-templates")
    assert r.status_code == 200
    body = r.json()
    assert len(body["templates"]) == 1
    assert body["templates"][0]["slug"] == "a"
    assert "yaml" not in body["templates"][0]


def test_list_include_drafts_requires_admin(monkeypatch: Any) -> None:
    import routes.sample_templates as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings())
    monkeypatch.setattr(mod.templates_repo, "list_templates", lambda **kw: [])

    client = TestClient(app)
    r = client.get("/sample-templates", params={"include_drafts": "true"})
    assert r.status_code == 403


def test_get_detail_unpublished_hidden_without_admin(monkeypatch: Any) -> None:
    import routes.sample_templates as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings())
    monkeypatch.setattr(
        mod.templates_repo,
        "get_template_full",
        lambda **kw: {
            "template_id": "550e8400-e29b-41d4-a716-446655440000",
            "slug": "draft",
            "title": "D",
            "description": None,
            "category": None,
            "tags": None,
            "yaml_body": MINIMAL_VALID_YAML,
            "sort_order": 0,
            "is_published": False,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        },
    )

    client = TestClient(app)
    r = client.get("/sample-templates/draft")
    assert r.status_code == 404


def test_mutations_fail_when_admin_key_not_configured(monkeypatch: Any) -> None:
    import routes.sample_templates as mod

    monkeypatch.setattr(
        mod,
        "get_settings",
        lambda: _settings(admin_key=""),
    )
    client = TestClient(app)
    r = client.post(
        "/sample-templates",
        headers={"X-Admin-Key": "anything"},
        json={"title": "T", "yaml": MINIMAL_VALID_YAML},
    )
    assert r.status_code == 403


def test_post_requires_admin_key(monkeypatch: Any) -> None:
    import routes.sample_templates as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings())
    client = TestClient(app)
    r = client.post(
        "/sample-templates",
        json={
            "title": "T",
            "yaml": MINIMAL_VALID_YAML,
        },
    )
    assert r.status_code == 403


def test_post_invalid_yaml_422(monkeypatch: Any) -> None:
    import routes.sample_templates as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings())

    client = TestClient(app)
    r = client.post(
        "/sample-templates",
        headers={"X-Admin-Key": "secret"},
        json={"title": "T", "yaml": "not: a: valid: workflow"},
    )
    assert r.status_code == 422
    assert r.json()["error_code"] == "VALIDATION_ERROR"


def test_post_creates(monkeypatch: Any) -> None:
    import routes.sample_templates as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings())
    monkeypatch.setattr(
        mod.templates_repo,
        "insert_template",
        lambda **kw: "new-uuid-here",
    )

    client = TestClient(app)
    r = client.post(
        "/sample-templates",
        headers={"X-Admin-Key": "secret"},
        json={
            "slug": "my-slug",
            "title": "T",
            "yaml": MINIMAL_VALID_YAML,
            "category": "c",
            "tags": ["a"],
        },
    )
    assert r.status_code == 200
    assert r.json()["template_id"] == "new-uuid-here"


def test_patch_updates(monkeypatch: Any) -> None:
    import routes.sample_templates as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings())
    tid = "550e8400-e29b-41d4-a716-446655440000"

    def _get(**kw: Any) -> dict:
        return {
            "template_id": tid,
            "slug": "s",
            "title": "Old",
            "description": None,
            "category": None,
            "tags": None,
            "yaml_body": MINIMAL_VALID_YAML,
            "sort_order": 0,
            "is_published": True,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }

    monkeypatch.setattr(mod.templates_repo, "get_template_full", _get)
    monkeypatch.setattr(mod.templates_repo, "update_template", lambda **kw: True)

    client = TestClient(app)
    r = client.patch(
        f"/sample-templates/{tid}",
        headers={"X-Admin-Key": "secret"},
        json={"title": "New"},
    )
    assert r.status_code == 200
    assert r.json()["updated"] is True


def test_delete(monkeypatch: Any) -> None:
    import routes.sample_templates as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings())
    tid = "550e8400-e29b-41d4-a716-446655440000"

    monkeypatch.setattr(
        mod.templates_repo,
        "get_template_full",
        lambda **kw: {
            "template_id": tid,
            "slug": "s",
            "title": "X",
            "description": None,
            "category": None,
            "tags": None,
            "yaml_body": MINIMAL_VALID_YAML,
            "sort_order": 0,
            "is_published": True,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        },
    )
    monkeypatch.setattr(mod.templates_repo, "delete_template", lambda **kw: True)

    client = TestClient(app)
    r = client.delete(f"/sample-templates/{tid}", headers={"X-Admin-Key": "secret"})
    assert r.status_code == 200
    assert r.json()["deleted"] is True


def test_list_filters_passed_to_repo(monkeypatch: Any) -> None:
    import routes.sample_templates as mod

    monkeypatch.setattr(mod, "get_settings", lambda: _settings())
    seen: dict[str, Any] = {}

    def _capture(**kw: Any) -> list:
        seen.update(kw)
        return []

    monkeypatch.setattr(mod.templates_repo, "list_templates", _capture)

    client = TestClient(app)
    client.get("/sample-templates", params={"category": "demo", "q": "hello"})
    assert seen["category"] == "demo"
    assert seen["q"] == "hello"
    assert seen["published_only"] is True
