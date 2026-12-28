from __future__ import annotations

from contextlib import contextmanager
from typing import Generator

from sqlalchemy.orm import Session

from db.engine import get_session_factory
from errors.api_errors import AppError


@contextmanager
def get_db() -> Generator[Session, None, None]:
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def json_param(value: object):
    return value


def map_db_exception(exc: Exception, message: str = "Database operation failed") -> AppError:
    return AppError(503, "DEPENDENCY_ERROR", message, {"exception_type": type(exc).__name__})
