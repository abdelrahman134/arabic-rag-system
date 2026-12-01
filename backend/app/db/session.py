"""Engine and session factory (synchronous; used by workers and CLIs)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import Settings, get_settings


@lru_cache(maxsize=4)
def _engine(url: str) -> Engine:
    # hide_parameters: SQL errors never carry bound values (document text, questions)
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5, hide_parameters=True)


def get_engine(settings: Settings | None = None) -> Engine:
    """Process-wide engine for the configured database."""
    return _engine((settings or get_settings()).database.url)


@contextmanager
def session_scope(settings: Settings | None = None) -> Iterator[Session]:
    """Transactional session: commit on success, roll back on error."""
    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
