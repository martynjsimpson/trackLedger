"""Alembic environment.

The database URL is resolved in this order:

1. ``sqlalchemy.url`` on the Alembic config, when a caller set it explicitly —
   which :func:`trackledger.persistence.schema.alembic_config` does.
2. Otherwise, TrackLedger's own configuration from the environment.

Honouring an explicit URL matters: it keeps migrations drivable against a
specific database without the process also needing a complete application
configuration. Tests rely on it, and so does any operator running a migration
against a database that is not the one the container is configured for.

The URL is never read from ``alembic.ini``, so credentials have one source and no
connection string can be committed. See
``docs/adr/0003-database-credential-contract.md``.

Logging goes through :mod:`trackledger.logging` rather than Alembic's own
``fileConfig``, so migration output is structured and redacted like everything
else. A migration failure on a NAS is read in container logs, and a DSN in that
output would be a credential leak.
"""

from __future__ import annotations

from typing import Any, Literal

from alembic import context
from alembic.autogenerate.api import AutogenContext
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from trackledger.config import ConfigurationError, get_settings
from trackledger.logging import configure_logging, get_logger
from trackledger.persistence.base import Base, UtcDateTime

# Importing the models registers them on Base.metadata. Without this, Alembic's
# autogenerate and `alembic check` would compare against an empty schema and
# cheerfully report that everything is in order.
import trackledger.persistence.catalogue  # registers models
import trackledger.persistence.measurement  # registers models
import trackledger.persistence.models  # registers models
import trackledger.persistence.planning  # noqa: F401  # registers models

config = context.config
target_metadata = Base.metadata


def _resolve_url() -> str:
    """Return the database URL for this migration run.

    An explicitly configured URL wins. Falling back to application configuration
    is what the production migration container relies on, since it is configured
    by environment variables like every other service.
    """
    explicit = config.get_main_option("sqlalchemy.url", None)
    if explicit:
        return explicit
    return get_settings().sqlalchemy_url.get_secret_value()


def _configure_logging() -> None:
    """Configure structured logging, tolerating absent application settings.

    When a URL was supplied explicitly there may be no application configuration
    at all, and failing to log is not a reason to fail a migration.
    """
    try:
        settings = get_settings()
    except ConfigurationError:
        configure_logging()
        return
    configure_logging(level=settings.log_level, log_format=settings.log_format)


_configure_logging()
_logger = get_logger("trackledger.migrations")


def _include_object(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    """Decide whether an object participates in autogenerate comparison.

    Everything in TrackLedger's metadata participates. The hook exists so that a
    future extension-owned table cannot silently appear as drift.
    """
    del obj, name, reflected, compare_to
    return type_ in {"table", "column", "index", "unique_constraint", "foreign_key_constraint"}


def _render_item(type_: str, obj: Any, autogen_context: AutogenContext) -> str | Literal[False]:
    """Render application-specific types as plain SQLAlchemy types.

    A migration is history. It must keep working after the application module it
    was generated against is refactored or removed, so migrations import only
    SQLAlchemy, never ``trackledger``. :class:`UtcDateTime` is a ``TypeDecorator``
    over ``DateTime(timezone=True)`` and emits identical DDL, so rendering it as
    the underlying type loses nothing.
    """
    del autogen_context
    if type_ == "type" and isinstance(obj, UtcDateTime):
        return "sa.DateTime(timezone=True)"
    return False


_SHARED_OPTIONS: dict[str, Any] = {
    "target_metadata": target_metadata,
    "compare_type": True,
    "compare_server_default": True,
    "include_object": _include_object,
    "render_item": _render_item,
}


def run_migrations_offline() -> None:
    """Emit SQL to stdout without connecting.

    Used to review the SQL a migration would run before applying it to a
    database holding real data — part of the documented upgrade procedure.
    """
    context.configure(
        url=_resolve_url(),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        **_SHARED_OPTIONS,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Apply migrations against a real database."""
    # NullPool: this process is short-lived and single-threaded, so a pool would
    # only delay exit. It also must not share the application's cached engine.
    connectable = create_engine(_resolve_url(), poolclass=NullPool, future=True)
    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                # One transaction for the whole upgrade: a failed migration
                # leaves no half-applied schema behind for the next container
                # start to trip over.
                transaction_per_migration=False,
                **_SHARED_OPTIONS,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
