from __future__ import annotations

from typing import Any

from sqlalchemy import text

from db.session import get_db


def run_postgres_query(
    *,
    query: str,
    readonly_session: bool = True,
) -> tuple[list[tuple[Any, ...]], list[str]]:
    with get_db() as session:
        if readonly_session:
            try:
                session.execute(text("SET TRANSACTION READ ONLY"))
            except Exception:
                pass
        result = session.execute(text(query))
        rows = list(result.fetchall())
        colnames = list(result.keys())
    return rows, colnames
