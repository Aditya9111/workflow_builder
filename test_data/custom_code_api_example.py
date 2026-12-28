"""Example customCodeNode artifact: fetch public JSON (for sample_code.yaml)."""

from __future__ import annotations

import json
from typing import Any

import httpx


def main(payload: dict[str, Any]) -> str:
    extra = payload.get("extra_args") or {}
    limit = int(extra.get("limit", 5))
    limit = max(1, min(limit, 20))
    url = "https://jsonplaceholder.typicode.com/posts"
    with httpx.Client(timeout=30.0) as client:
        r = client.get(url)
        r.raise_for_status()
        posts = r.json()
    if not isinstance(posts, list):
        return str(posts)[:4000]
    slim = posts[:limit]
    return json.dumps(slim, indent=2)
