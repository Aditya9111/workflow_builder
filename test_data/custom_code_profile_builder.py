from __future__ import annotations

import csv
import json
from io import StringIO
from typing import Any


def _infer_type(value: str) -> str:
    v = (value or "").strip()
    if not v:
        return "empty"
    lower = v.lower()
    if lower in {"true", "false"}:
        return "bool"
    try:
        int(v)
        return "int"
    except ValueError:
        pass
    try:
        float(v)
        return "float"
    except ValueError:
        pass
    if len(v) >= 10 and (v[4:5] == "-" or "/" in v):
        return "date_like"
    return "string"


def main(payload: dict[str, Any]) -> str:
    upstream = payload.get("upstream_outputs") or {}
    # Take the first available upstream text blob.
    raw = next(iter(upstream.values()), "")
    sample_rows = int((payload.get("extra_args") or {}).get("sample_rows", 25) or 25)
    sample_rows = max(1, min(sample_rows, 200))

    profile: dict[str, Any] = {
        "node_id": payload.get("node_id"),
        "format": "csv",
        "source_type": "workflow_upstream",
        "source_ref": "inputNode",
        "char_count": len(raw),
        "line_count": len(raw.splitlines()),
        "headers": [],
        "sample_rows": [],
        "inferred_types": {},
    }

    rdr = csv.DictReader(StringIO(raw))
    headers = list(rdr.fieldnames or [])
    profile["headers"] = headers
    inferred: dict[str, str] = {}
    out_rows: list[dict[str, str]] = []
    for row in rdr:
        if len(out_rows) < sample_rows:
            out_rows.append({k: str(v or "") for k, v in row.items()})
        for key in headers:
            if key in inferred and inferred[key] != "empty":
                continue
            inferred[key] = _infer_type(str((row or {}).get(key, "")))
        if len(out_rows) >= sample_rows and all(
            k in inferred and inferred[k] != "empty" for k in headers
        ):
            break

    profile["sample_rows"] = out_rows
    profile["inferred_types"] = inferred
    profile_json = json.dumps(profile, ensure_ascii=True, separators=(",", ":"))
    return f"[INPUT_PROFILE_JSON]\n{profile_json}\n[/INPUT_PROFILE_JSON]\n\n{raw}"

