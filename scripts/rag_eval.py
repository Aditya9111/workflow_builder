from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def _contains_any(text: str, terms: list[str]) -> bool:
    t = (text or "").lower()
    return any((term or "").lower() in t for term in terms)


def evaluate(golden_path: Path, pred_path: Path) -> dict[str, float]:
    golden = _read_jsonl(golden_path)
    preds = {r.get("id"): r for r in _read_jsonl(pred_path)}
    total = len(golden)
    if total == 0:
        return {"total": 0.0, "category_acc": 0.0, "citation_coverage": 0.0, "term_hit_rate": 0.0}

    cat_ok = 0
    citation_ok = 0
    term_ok = 0
    for g in golden:
        pid = g.get("id")
        p = preds.get(pid, {})
        if p.get("predicted_category") == g.get("expected_category"):
            cat_ok += 1
        citations = p.get("citations") or []
        if isinstance(citations, list) and len(citations) > 0:
            citation_ok += 1
        answer = str(p.get("answer") or "")
        if _contains_any(answer, list(g.get("gold_terms") or [])):
            term_ok += 1

    return {
        "total": float(total),
        "category_acc": cat_ok / total,
        "citation_coverage": citation_ok / total,
        "term_hit_rate": term_ok / total,
    }


def write_dashboard(metrics: dict[str, float], out_path: Path) -> None:
    md = [
        "# RAG Eval Dashboard",
        "",
        f"- total_cases: {int(metrics.get('total', 0))}",
        f"- category_accuracy: {metrics.get('category_acc', 0.0):.3f}",
        f"- citation_coverage: {metrics.get('citation_coverage', 0.0):.3f}",
        f"- term_hit_rate: {metrics.get('term_hit_rate', 0.0):.3f}",
        "",
        "## Notes",
        "- category_accuracy tracks RCA bucket correctness.",
        "- citation_coverage tracks groundedness discipline.",
        "- term_hit_rate is a simple evidence-proxy metric.",
    ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(md) + "\n", encoding="utf-8")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    golden = root / "eval" / "rca_golden.jsonl"
    preds = root / "eval" / "predictions.jsonl"
    dashboard = root / "eval" / "dashboard.md"
    m = evaluate(golden, preds)
    write_dashboard(m, dashboard)
    print(json.dumps(m))
