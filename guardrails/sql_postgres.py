"""PostgreSQL query guardrails: allow only read-only SELECT-style statements.

Uses pglast (libpg_query) to parse the server grammar — not regex — so
multi-statement batches, CTE DML, and SELECT INTO are rejected reliably.
"""

from __future__ import annotations

import logging
from typing import Any

from guardrails.engine import GuardrailViolation

# Policy values for ``GenericInputData.postgresQueryPolicy`` (YAML).
POSTGRES_POLICY_SELECT_ONLY = "select_only"
POSTGRES_POLICY_DISABLED = "disabled"

logger = logging.getLogger(__name__)

try:
    from pglast import parse_sql
    from pglast.ast import ExplainStmt, SelectStmt
except ImportError:  # pragma: no cover
    parse_sql = None  # type: ignore[misc, assignment]
    ExplainStmt = None  # type: ignore[misc, assignment]
    SelectStmt = None  # type: ignore[misc, assignment]


class PostgresSqlGuardrailError(GuardrailViolation):
    """Raised when a Postgres query is not allowed (non-read-only)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, rule_id="postgres_select_only")


def should_validate_postgres_query(
    *,
    enforce_select_only_globally: bool,
    allow_unsafe_queries: bool,
    policy: str | None,
) -> bool:
    """Return True if the SELECT-only validator should run before ``execute``.

    When ``enforce_select_only_globally`` is True, always validate.

    When it is False, a node may request ``postgresQueryPolicy: disabled`` only
    if ``allow_unsafe_queries`` is also True (two-signal opt-in); otherwise we
    still validate.
    """
    if enforce_select_only_globally:
        return True
    p = (policy or POSTGRES_POLICY_SELECT_ONLY).strip().lower()
    if p == POSTGRES_POLICY_SELECT_ONLY:
        return True
    if p == POSTGRES_POLICY_DISABLED:
        return not allow_unsafe_queries
    return True


def validate_postgres_readonly_sql(sql: str) -> None:
    """Ensure *sql* is a single statement that is read-only (SELECT / WITH … SELECT).

    Allows ``EXPLAIN`` / ``EXPLAIN ANALYZE`` wrapping a qualifying SELECT.

    Raises:
        PostgresSqlGuardrailError: If the query must not run.
        RuntimeError: If pglast is not installed.
    """
    if parse_sql is None or SelectStmt is None:
        raise RuntimeError(
            "pglast is required for Postgres query validation; pip install pglast"
        )

    text = (sql or "").strip()
    if not text:
        raise PostgresSqlGuardrailError("Postgres query is empty")

    try:
        stmts = parse_sql(text)
    except Exception as e:
        logger.debug("pglast parse failed: %s", e)
        raise PostgresSqlGuardrailError(f"Invalid or unsupported SQL: {e}") from e

    if len(stmts) != 1:
        raise PostgresSqlGuardrailError(
            f"Expected exactly one SQL statement; got {len(stmts)}"
        )

    raw = stmts[0]
    stmt = getattr(raw, "stmt", raw)
    _validate_stmt_node(stmt)


def _validate_stmt_node(stmt: Any) -> None:
    """Validate a statement node; must be Explain (wrapping allowed inner) or Select."""
    if isinstance(stmt, ExplainStmt):
        inner = getattr(stmt, "query", None)
        if inner is not None:
            _validate_stmt_node(inner)
        return

    if isinstance(stmt, SelectStmt):
        _validate_select_stmt(stmt)
        return

    name = type(stmt).__name__
    raise PostgresSqlGuardrailError(
        f"Only SELECT (and EXPLAIN of SELECT) are allowed; disallowed statement: {name}"
    )


def _validate_select_stmt(s: Any) -> None:
    """Validate SelectStmt: no INTO, safe WITH, safe set operations."""
    if s.intoClause is not None:
        raise PostgresSqlGuardrailError("SELECT INTO / CREATE AS SELECT is not allowed")

    wc = getattr(s, "withClause", None)
    if wc is not None:
        ctes = getattr(wc, "ctes", None) or ()
        for cte in ctes:
            q = getattr(cte, "ctequery", None)
            if q is not None:
                _validate_stmt_node(q)

    op = getattr(s, "op", None)
    if op is not None:
        larg = getattr(s, "larg", None)
        rarg = getattr(s, "rarg", None)
        if larg is not None:
            _validate_stmt_node(larg)
        if rarg is not None:
            _validate_stmt_node(rarg)
