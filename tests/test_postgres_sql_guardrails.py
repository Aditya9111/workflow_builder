"""Tests for Postgres SELECT-only SQL guardrails (pglast, no live DB)."""

from __future__ import annotations

import sys
from pathlib import Path

_root = Path(__file__).resolve().parents[1]
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

import pytest

pytest.importorskip("pglast")

from guardrails.sql_postgres import (  # noqa: E402
    PostgresSqlGuardrailError,
    should_validate_postgres_query,
    validate_postgres_readonly_sql,
)


def test_accepts_simple_select() -> None:
    validate_postgres_readonly_sql("SELECT 1")


def test_accepts_with_cte_select() -> None:
    validate_postgres_readonly_sql(
        "WITH a AS (SELECT 1 AS x) SELECT * FROM a"
    )


def test_accepts_union() -> None:
    validate_postgres_readonly_sql("SELECT 1 UNION SELECT 2")


def test_accepts_explain_select() -> None:
    validate_postgres_readonly_sql("EXPLAIN SELECT 1")


def test_rejects_delete() -> None:
    with pytest.raises(PostgresSqlGuardrailError):
        validate_postgres_readonly_sql("DELETE FROM orders")


def test_rejects_insert() -> None:
    with pytest.raises(PostgresSqlGuardrailError):
        validate_postgres_readonly_sql("INSERT INTO t VALUES (1)")


def test_rejects_update() -> None:
    with pytest.raises(PostgresSqlGuardrailError):
        validate_postgres_readonly_sql("UPDATE t SET x = 1")


def test_rejects_drop() -> None:
    with pytest.raises(PostgresSqlGuardrailError):
        validate_postgres_readonly_sql("DROP TABLE t")


def test_rejects_multi_statement() -> None:
    with pytest.raises(PostgresSqlGuardrailError):
        validate_postgres_readonly_sql("SELECT 1; DELETE FROM t")


def test_rejects_select_into() -> None:
    with pytest.raises(PostgresSqlGuardrailError):
        validate_postgres_readonly_sql("SELECT 1 INTO newtable")


def test_rejects_cte_with_delete() -> None:
    with pytest.raises(PostgresSqlGuardrailError):
        validate_postgres_readonly_sql(
            "WITH x AS (DELETE FROM t RETURNING id) SELECT * FROM x"
        )


def test_should_validate_global_enforce() -> None:
    assert should_validate_postgres_query(
        enforce_select_only_globally=True,
        allow_unsafe_queries=True,
        policy="disabled",
    )


def test_should_validate_disabled_with_two_signals() -> None:
    assert not should_validate_postgres_query(
        enforce_select_only_globally=False,
        allow_unsafe_queries=True,
        policy="disabled",
    )
    assert should_validate_postgres_query(
        enforce_select_only_globally=False,
        allow_unsafe_queries=False,
        policy="disabled",
    )
