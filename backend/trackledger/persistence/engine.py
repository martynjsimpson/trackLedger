"""Engine and session management.

Synchronous throughout, per
[ADR-0006](../../../docs/adr/0006-synchronous-database-access.md). Transactions
are ordinary ``with`` blocks, which makes it hard to hold a lock across slow
work — something ``TECHNICAL_ARCHITECTURE.md`` §5 explicitly forbids and §9
depends on.

The engine is created once per process and cached. Workers are long-lived and
the API runs requests in a threadpool, so a pooled engine shared across threads
is what both want; SQLAlchemy's ``QueuePool`` is thread-safe.
"""

from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from typing import TYPE_CHECKING

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from trackledger.config import Settings, get_settings
from trackledger.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy.engine import Engine

__all__ = [
    "create_database_engine",
    "dispose_engine",
    "get_engine",
    "get_sessionmaker",
    "ping",
    "server_version",
    "session_scope",
]

_logger = get_logger(__name__)

#: Statement timeout applied to every connection. A runaway query on a NAS is
#: worse than a failed one: it holds a pool slot and a lock while the status page
#: reports the stack healthy. Generous enough never to fire in normal operation.
_STATEMENT_TIMEOUT_MS = 30_000


def create_database_engine(settings: Settings | None = None) -> Engine:
    """Create a new engine. Callers normally want :func:`get_engine` instead."""
    resolved = settings if settings is not None else get_settings()

    engine = create_engine(
        resolved.sqlalchemy_url.get_secret_value(),
        # pre_ping costs one trivial round trip per checkout and avoids handing
        # out a connection the database closed while the stack was idle
        # overnight — the normal state of a NAS deployment.
        pool_pre_ping=True,
        pool_size=resolved.db_pool_size,
        max_overflow=0,
        pool_recycle=1800,
        connect_args={
            "connect_timeout": resolved.db_connect_timeout_seconds,
            "application_name": f"trackledger/{resolved.version}",
        },
        # SQLAlchemy would otherwise log the DSN at engine creation.
        echo=False,
        echo_pool=False,
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _configure_connection(dbapi_connection: object, _record: object) -> None:
        """Apply per-connection settings every new connection must carry."""
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        try:
            cursor.execute(f"SET statement_timeout = {_STATEMENT_TIMEOUT_MS}")
            # Store and compare in UTC regardless of container timezone.
            cursor.execute("SET TIME ZONE 'UTC'")
        finally:
            cursor.close()

    return engine


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Return the process-wide engine, creating it on first use."""
    engine = create_database_engine()
    _logger.debug("database_engine_created", pool_size=get_settings().db_pool_size)
    return engine


@lru_cache(maxsize=1)
def get_sessionmaker() -> sessionmaker[Session]:
    """Return the process-wide session factory."""
    return sessionmaker(
        bind=get_engine(),
        # Attributes stay usable after commit, so a caller can read an object's
        # fields outside the transaction without triggering a lazy reload
        # against a session that has already been returned to the pool.
        expire_on_commit=False,
        autoflush=False,
    )


def dispose_engine() -> None:
    """Dispose the cached engine and clear the caches.

    For shutdown and for tests that need a fresh engine.
    """
    if get_engine.cache_info().currsize:
        get_engine().dispose()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Provide a transactional session, committing on success.

    Rolls back and re-raises on any exception. Keep the block short: it holds a
    pooled connection, and for job claiming it holds row locks.
    """
    factory = get_sessionmaker()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def ping(engine: Engine | None = None) -> bool:
    """Return whether the database answers a trivial query.

    Swallows the exception deliberately: callers are health and readiness checks
    that must report a failure rather than raise one. The error is logged, with
    redaction applied, so the detail is not lost.
    """
    target = engine if engine is not None else get_engine()
    try:
        with target.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        _logger.warning("database_ping_failed", error=str(exc))
        return False
    return True


def server_version(engine: Engine | None = None) -> str | None:
    """Return the PostgreSQL server version, or ``None`` if unavailable.

    Reported on the status page as useful, non-sensitive diagnostic detail.
    """
    target = engine if engine is not None else get_engine()
    try:
        with target.connect() as connection:
            return str(connection.execute(text("SHOW server_version")).scalar_one())
    except Exception as exc:
        _logger.warning("database_version_query_failed", error=str(exc))
        return None
