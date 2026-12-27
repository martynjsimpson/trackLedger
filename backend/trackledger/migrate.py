"""Migration commands.

The production stack runs ``trackledger migrate`` as a one-shot container that
must complete before the API and workers start
(``TECHNICAL_ARCHITECTURE.md`` §3: "Use one migration task before workers become
ready, with a schema-version readiness gate").

Two behaviours matter for that to be reliable on a NAS:

**Wait for the database, do not just fail.** PostgreSQL and the migration task
start together, and the database takes a few seconds to accept connections.
Exiting immediately would rely on the restart policy to retry, which turns an
ordinary startup into a crash loop in the logs — and the migration container is
``restart: "no"`` precisely so a genuine failure stays visible. So it waits, with
a bounded timeout.

**Exit codes are meaningful.** A one-shot container's status is the only signal
Compose has, and the only thing an operator sees without reading logs.
"""

from __future__ import annotations

import sys
import time
from typing import TYPE_CHECKING

from alembic import command
from sqlalchemy.orm import Session

from trackledger.logging import get_logger
from trackledger.persistence.engine import create_database_engine, ping
from trackledger.persistence.library import ensure_library
from trackledger.persistence.markers import ensure_deployment_marker
from trackledger.persistence.roles import ensure_roles
from trackledger.persistence.schema import (
    MigrationState,
    alembic_config,
    expected_head,
    migration_status,
)
from trackledger.planning.policies import ensure_policies

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

__all__ = ["apply_migrations", "report_status", "wait_for_database"]

_logger = get_logger(__name__)

#: How long to wait for the database before giving up, and the gap between
#: attempts. Generous enough for a cold NAS start, short enough that a genuine
#: misconfiguration is not mistaken for slow startup.
_DEFAULT_WAIT_SECONDS = 60.0
_RETRY_INTERVAL_SECONDS = 2.0


def wait_for_database(
    engine: Engine,
    *,
    timeout_seconds: float = _DEFAULT_WAIT_SECONDS,
    interval_seconds: float = _RETRY_INTERVAL_SECONDS,
) -> bool:
    """Wait until the database accepts connections, or the timeout elapses.

    Returns whether the database became reachable. Logs once when it starts
    waiting and once when it succeeds, rather than on every attempt, so a slow
    start produces two lines rather than thirty.
    """
    if ping(engine):
        return True

    _logger.info(
        "waiting_for_database",
        timeout_seconds=timeout_seconds,
        interval_seconds=interval_seconds,
    )
    deadline = time.monotonic() + timeout_seconds
    attempts = 1
    while time.monotonic() < deadline:
        time.sleep(interval_seconds)
        attempts += 1
        if ping(engine):
            _logger.info("database_available", attempts=attempts)
            return True

    _logger.error(
        "database_unavailable",
        attempts=attempts,
        timeout_seconds=timeout_seconds,
        hint=(
            "Check that the database service is healthy and that DB_HOST, DB_PORT, "
            "DB_USER, DB_NAME and DB_PASSWORD are correct. Run 'trackledger "
            "config-check' to see the effective configuration."
        ),
    )
    return False


def apply_migrations(settings: Settings, *, wait_seconds: float = _DEFAULT_WAIT_SECONDS) -> int:
    """Bring the database to the expected head, then ensure the marker exists.

    Returns a process exit code. Idempotent: running it against an already
    current database applies nothing and succeeds, which is what makes it safe
    as a one-shot container that may be re-run on redeployment.
    """
    engine = create_database_engine(settings)
    try:
        if not wait_for_database(engine, timeout_seconds=wait_seconds):
            return 3

        before = migration_status(engine)
        head = expected_head()
        _logger.info(
            "migration_starting",
            current_revision=before.current,
            expected_revision=head,
            state=before.state.value,
        )

        if before.state is MigrationState.AHEAD:
            # Refuse rather than attempt it. The database was migrated by a newer
            # build, so this image's schema expectations are a subset of what is
            # there; "upgrading" would do nothing while the application went on
            # to query columns it believes exist. Per
            # TECHNICAL_ARCHITECTURE.md §3.1, rollback is only valid when
            # schema-compatible, otherwise restore the matching backup.
            _logger.error(
                "migration_refused_database_ahead",
                current_revision=before.current,
                expected_revision=head,
                hint=(
                    "The database is at a revision this image does not know about, so it was "
                    "migrated by a newer version of TrackLedger. Deploy the matching version, "
                    "or restore the database backup that matches this one. Do not downgrade a "
                    "database to roll back an application version."
                ),
            )
            return 4

        config = alembic_config(settings.sqlalchemy_url.get_secret_value())
        command.upgrade(config, "head")

        after = migration_status(engine)
        if not after.is_ready:
            _logger.error(
                "migration_did_not_reach_head",
                current_revision=after.current,
                expected_revision=after.expected,
                state=after.state.value,
            )
            return 5

        # Runtime roles, after the schema exists so the grants have something to
        # apply to. Skipped when credentials are absent, so a 0.1-style
        # single-role deployment keeps working rather than failing to start -
        # but the API and workers will refuse to run as a non-owner role without
        # their own credentials, so the separation cannot be half-applied
        # silently.
        if settings.db_api_password is not None and settings.db_worker_password is not None:
            ensure_roles(engine, settings)
        else:
            _logger.warning(
                "database_roles_not_configured",
                detail=(
                    "DB_API_PASSWORD and DB_WORKER_PASSWORD are not both set, so the "
                    "least-privilege roles were not created. The stack will run with a "
                    "single shared role, as in release 0.1. See .env.example section 4."
                ),
            )

        # The marker is created here rather than by the API, so the installation
        # identity exists from the first successful migration onward — before
        # anything serves traffic, and in the one container guaranteed to run
        # exactly once per deployment. A local Session bound to this task's own
        # engine, not the process-wide cached one.
        #
        # The library row is provisioned in the same transaction, for the same
        # reason: there is no setup UI, so without this a fresh deployment comes
        # up with nothing to scan and no way to create it. Releases 0.2.0 and
        # 0.2.1 shipped without it and were unusable on first install.
        with Session(engine) as session, session.begin():
            marker = ensure_deployment_marker(
                session, version=settings.version, build_sha=settings.build_sha
            )
            library = ensure_library(session, settings)
            ensure_policies(session, library, settings)
            library_id = library.id
            library_root = library.root_path

        _logger.info(
            "migration_complete",
            revision=after.current,
            installation_id=str(marker.installation_id),
            installation_first_seen=marker.created_at.isoformat(),
            library_id=str(library_id),
            library_root=library_root,
        )
    finally:
        engine.dispose()
    return 0


def report_status(settings: Settings) -> int:
    """Report migration state without changing anything.

    Returns 0 when the schema is current, 6 when it is not, so a deployment
    script can gate on it.
    """
    engine = create_database_engine(settings)
    try:
        if not ping(engine):
            sys.stderr.write(
                "Database unreachable. Run 'trackledger config-check' to review "
                "the effective configuration.\n"
            )
            return 3
        status = migration_status(engine)
        sys.stdout.write(
            f"state:    {status.state.value}\n"
            f"current:  {status.current or '(none)'}\n"
            f"expected: {status.expected or '(unknown)'}\n"
        )
    finally:
        engine.dispose()
    return 0 if status.is_ready else 6
