"""Migration state introspection.

``TECHNICAL_ARCHITECTURE.md`` §3 requires "a schema-version readiness gate": the
API and workers must not report ready while the schema is older than the code
expects. §3.1 lists migration status among what the release smoke gate verifies.

This module answers two questions, deliberately kept apart:

``expected_head()``
    What revision does *this build* expect? Read from the migration scripts
    shipped in the image, with no database involved — so it still answers when
    the database is unreachable.

``current_revision()``
    What revision is the *database* actually at?

Comparing them gives the readiness gate. Both are needed, because "cannot tell"
is a distinct state from "out of date", and a readiness check that conflates them
reports a database outage as a pending migration.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from trackledger.logging import get_logger

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

__all__ = [
    "MigrationState",
    "MigrationStatus",
    "alembic_config",
    "current_revision",
    "expected_head",
    "migration_status",
    "migrations_path",
]

_logger = get_logger(__name__)


class MigrationState(StrEnum):
    """Outcome of comparing the database's revision to the expected head."""

    #: Database matches the revision this build expects.
    UP_TO_DATE = "up_to_date"
    #: Database is behind. Migrations have not run, or not finished.
    PENDING = "pending"
    #: Database has no migration history at all: a fresh, un-migrated database.
    NOT_INITIALISED = "not_initialised"
    #: Database is at a revision this build does not know about — typically a
    #: rollback to an older image against a newer schema. Distinguished from
    #: ``PENDING`` because the remedy is the opposite one.
    AHEAD = "ahead"
    #: Could not be determined, usually because the database is unreachable.
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class MigrationStatus:
    """Migration state, safe to expose on a status endpoint.

    Revision identifiers are short opaque strings such as ``"0001"``; they carry
    no credentials, paths or other deployment detail.
    """

    state: MigrationState
    current: str | None
    expected: str | None

    @property
    def is_ready(self) -> bool:
        """Whether the schema is new enough for the application to serve."""
        return self.state is MigrationState.UP_TO_DATE


def migrations_path() -> Path:
    """Return the path to the migration scripts inside the installed package.

    Resolved relative to this module rather than the working directory, so
    ``trackledger migrate`` behaves identically however the container is invoked.
    """
    return Path(__file__).resolve().parent.parent / "migrations"


def alembic_config(database_url: str | None = None) -> Config:
    """Build an Alembic configuration programmatically.

    Avoids depending on ``alembic.ini`` being present or on the process's working
    directory. ``alembic.ini`` remains for running the ``alembic`` CLI by hand
    during development.
    """
    config = Config()
    config.set_main_option("script_location", str(migrations_path()))
    if database_url is not None:
        config.set_main_option("sqlalchemy.url", database_url)
    return config


@lru_cache(maxsize=1)
def expected_head() -> str | None:
    """Return the single head revision this build expects.

    Returns ``None`` if the migration scripts cannot be read, which is a broken
    image rather than a runtime condition — reported rather than raised, so a
    status endpoint can say so instead of returning a 500.

    Raises:
        RuntimeError: If the history has more than one head. A branched history
            means ``upgrade head`` is ambiguous, so failing loudly at startup is
            better than a deployment that migrates to an arbitrary branch.
    """
    try:
        script = ScriptDirectory.from_config(alembic_config())
        heads = script.get_heads()
    except Exception as exc:
        _logger.error("migration_scripts_unreadable", error=str(exc))
        return None

    if len(heads) > 1:
        raise RuntimeError(
            f"Migration history has {len(heads)} heads ({', '.join(sorted(heads))}). "
            "'upgrade head' is ambiguous with a branched history; merge the branches."
        )
    return heads[0] if heads else None


def current_revision(engine: Engine) -> str | None:
    """Return the revision the database is at, or ``None`` if not initialised.

    ``None`` means the database has no Alembic version table — a fresh database
    awaiting its first migration. An unreachable database raises; callers that
    must not raise use :func:`migration_status`.
    """
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def migration_status(engine: Engine) -> MigrationStatus:
    """Compare the database's revision to the expected head.

    Never raises: this backs a status endpoint, which must report a failure
    rather than become one.
    """
    try:
        expected = expected_head()
    except RuntimeError as exc:
        _logger.error("migration_head_ambiguous", error=str(exc))
        return MigrationStatus(state=MigrationState.UNKNOWN, current=None, expected=None)

    try:
        current = current_revision(engine)
    except Exception as exc:
        _logger.warning("migration_revision_query_failed", error=str(exc))
        return MigrationStatus(state=MigrationState.UNKNOWN, current=None, expected=expected)

    if current is None:
        return MigrationStatus(
            state=MigrationState.NOT_INITIALISED, current=None, expected=expected
        )
    if expected is None:
        return MigrationStatus(state=MigrationState.UNKNOWN, current=current, expected=None)
    if current == expected:
        return MigrationStatus(state=MigrationState.UP_TO_DATE, current=current, expected=expected)

    # Behind or ahead? Walk the history this build knows about. If the database's
    # revision appears in it, the database is behind; if not, the database was
    # migrated by a newer build than this one.
    try:
        script = ScriptDirectory.from_config(alembic_config())
        known = {revision.revision for revision in script.walk_revisions()}
    except Exception as exc:  # pragma: no cover - defensive
        _logger.error("migration_scripts_unreadable", error=str(exc))
        return MigrationStatus(state=MigrationState.UNKNOWN, current=current, expected=expected)

    state = MigrationState.PENDING if current in known else MigrationState.AHEAD
    return MigrationStatus(state=state, current=current, expected=expected)
