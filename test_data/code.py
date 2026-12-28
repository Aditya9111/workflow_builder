import requests
from typing import Any, Dict


API_URL = "https://jsonplaceholder.typicode.com/posts"


def main(payload: Dict[str, Any]) -> str:
    """
    Fetch some sample posts from a public API and summarise them.

    Expected payload structure (from customCodeNode):
      {
        "workflow_id": ...,
        "node_id": ...,
        "upstream_outputs": {...},
        "extra_args": {
            "limit": 5,           # optional, default 5
        }
      }
    """
    extra_args = payload.get("extra_args", {}) or {}
    limit = int(extra_args.get("limit", 5))

    try:
        resp = requests.get(API_URL, params={"_limit": limit}, timeout=10)
        resp.raise_for_status()
    except Exception as exc:
        return f"ERROR: failed to fetch posts from {API_URL}: {exc}"

    posts = resp.json()
    if not isinstance(posts, list):
        return "ERROR: unexpected response format (expected a list of posts)."

    count = len(posts)
    titles = [str(p.get("title", "")).strip() for p in posts]
    titles_preview = "; ".join(titles[:3])

    summary_lines = [
        f"Fetched {count} posts from {API_URL}.",
        f"First {min(3, count)} titles: {titles_preview}",
        "",
        "Raw titles:",
    ]
    summary_lines.extend(f"- {t}" for t in titles)

    return "\n".join(summary_lines)