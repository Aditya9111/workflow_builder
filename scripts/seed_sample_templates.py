#!/usr/bin/env python3
"""Import sample_yaml/*.yaml into workflow_templates (upsert by slug).

Requires DATABASE_URL and migration 009_workflow_templates applied.
Run from repo root: python scripts/seed_sample_templates.py
"""
from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

# Repo root: parent of scripts/
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import get_settings  # noqa: E402
from db.repos import sample_templates_repo as templates_repo  # noqa: E402
from parser.yaml_parser import parse_workflow_from_string, validate_workflow_routing  # noqa: E402


def _slug_from_filename(stem: str) -> str:
    return stem.lower().replace(" ", "-")


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed workflow_templates from sample_yaml/")
    parser.add_argument(
        "--sample-dir",
        type=Path,
        default=ROOT / "sample_yaml",
        help="Directory of YAML files (default: ./sample_yaml)",
    )
    parser.add_argument(
        "--category",
        default="sample",
        help="category column for seeded rows",
    )
    args = parser.parse_args()

    settings = get_settings()
    if not settings.database_url:
        print("DATABASE_URL is required", file=sys.stderr)
        return 1

    sample_dir: Path = args.sample_dir
    if not sample_dir.is_dir():
        print(f"Not a directory: {sample_dir}", file=sys.stderr)
        return 1

    paths = sorted(sample_dir.glob("*.yaml"))
    if not paths:
        print(f"No .yaml files in {sample_dir}", file=sys.stderr)
        return 1

    sort_order = 0
    for path in paths:
        yaml_body = path.read_text(encoding="utf-8")
        try:
            config = parse_workflow_from_string(yaml_body)
            validate_workflow_routing(config.workflow.nodes, config.workflow.edges)
        except Exception as exc:
            print(f"Skip invalid {path.name}: {exc}", file=sys.stderr)
            continue

        stem = path.stem
        slug = _slug_from_filename(stem)
        title = stem.replace("_", " ").replace("-", " ").title()
        existing = templates_repo.get_template_full(slug=slug)
        sort_order += 10
        if existing:
            templates_repo.update_template(
                template_id=uuid.UUID(str(existing["template_id"])),
                title=title,
                description=f"Seeded from {path.name}",
                category=args.category,
                tags=["sample", "seeded"],
                yaml_body=yaml_body,
                sort_order=sort_order,
                is_published=True,
            )
            print(f"Updated {slug}")
        else:
            tid = templates_repo.insert_template(
                slug=slug,
                title=title,
                description=f"Seeded from {path.name}",
                category=args.category,
                tags=["sample", "seeded"],
                yaml_body=yaml_body,
                sort_order=sort_order,
                is_published=True,
            )
            print(f"Inserted {slug} ({tid})")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
