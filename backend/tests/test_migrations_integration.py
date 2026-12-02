"""Integration tests for migrations and persistence, against real PostgreSQL.

These need a real database rather than a substitute. The schema relies on
partial indexes, JSONB, `timestamptz` semantics and CHECK constraints, and the
whole point of these tests is to prove *PostgreSQL* enforces what the models
claim. A test against SQLite would pass while proving nothing about production.

Skipped with an explanatory message when no test database is reachable; see
``tests/database_probe.py`` for when that skips and when it fails. They never touch a real music library:
nothing here reads the filesystem.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from alembic import command as alembic_command
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from trackledger.persistence.markers import ensure_deployment_marker, read_deployment_marker
from trackledger.persistence.models import DeploymentMarker, Job, JobEvent, WorkerHeartbeat
from trackledger.persistence.schema import (
    MigrationState,
    alembic_config,
    current_revision,
    expected_head,
    migration_status,
)

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

pytestmark = pytest.mark.integration

EXPECTED_TABLES = {"deployment_marker", "worker_heartbeat", "job", "job_event"}


class TestMigrationLifecycle:
    """The acceptance criteria for work item W3."""

    def test_upgrade_creates_the_expected_schema(
        self, clean_engine: Engine, integration_settings: Settings
    ) -> None:
        config = alembic_config(integration_settings.sqlalchemy_url.get_secret_value())
        alembic_command.upgrade(config, "head")

        tables = set(inspect(clean_engine).get_table_names())
        assert tables >= EXPECTED_TABLES
        assert "alembic_version" in tables

    def test_upgrade_reaches_the_expected_head(self, migrated_engine: Engine) -> None:
        assert current_revision(migrated_engine) == expected_head()

    def test_downgrade_removes_everything_it_created(
        self, migrated_engine: Engine, integration_settings: Settings
    ) -> None:
        """Rollback is part of the documented upgrade procedure, so it must work."""
        config = alembic_config(integration_settings.sqlalchemy_url.get_secret_value())
        alembic_command.downgrade(config, "base")

        tables = set(inspect(migrated_engine).get_table_names())
        assert not EXPECTED_TABLES & tables
        assert current_revision(migrated_engine) is None

    def test_upgrade_downgrade_upgrade_is_repeatable(
        self, clean_engine: Engine, integration_settings: Settings
    ) -> None:
        """A migration that only works once is not reproducible."""
        config = alembic_config(integration_settings.sqlalchemy_url.get_secret_value())
        alembic_command.upgrade(config, "head")
        alembic_command.downgrade(config, "base")
        alembic_command.upgrade(config, "head")

        assert current_revision(clean_engine) == expected_head()
        assert set(inspect(clean_engine).get_table_names()) >= EXPECTED_TABLES

    def test_upgrade_is_idempotent(
        self, migrated_engine: Engine, integration_settings: Settings
    ) -> None:
        """The migration container may re-run on every redeployment."""
        config = alembic_config(integration_settings.sqlalchemy_url.get_secret_value())
        alembic_command.upgrade(config, "head")
        assert current_revision(migrated_engine) == expected_head()

    def test_no_drift_between_models_and_migrations(
        self, migrated_engine: Engine, integration_settings: Settings
    ) -> None:
        """Equivalent to `alembic check`: the migration must match the models.

        Without this, a model change without a migration passes every other test
        and then fails in production on a missing column.
        """
        config = alembic_config(integration_settings.sqlalchemy_url.get_secret_value())
        alembic_command.check(config)


class TestMigrationStatusAgainstRealDatabase:
    def test_reports_not_initialised_on_an_empty_database(self, clean_engine: Engine) -> None:
        status = migration_status(clean_engine)
        assert status.state is MigrationState.NOT_INITIALISED
        assert status.current is None
        assert status.expected == expected_head()
        assert status.is_ready is False

    def test_reports_up_to_date_after_migrating(self, migrated_engine: Engine) -> None:
        status = migration_status(migrated_engine)
        assert status.state is MigrationState.UP_TO_DATE
        assert status.is_ready is True

    def test_reports_ahead_for_an_unknown_revision(self, migrated_engine: Engine) -> None:
        """A rollback to an older image against a newer schema.

        Must be distinguished from PENDING: here the remedy is to deploy the
        matching version or restore a backup, never to migrate further.
        """
        with migrated_engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num = '9999'"))

        status = migration_status(migrated_engine)
        assert status.state is MigrationState.AHEAD
        assert status.current == "9999"
        assert status.is_ready is False

    def test_reports_unknown_when_the_database_is_unreachable(
        self, integration_settings: Settings
    ) -> None:
        """A status endpoint must report an outage, not raise one."""
        from trackledger.config import load_settings
        from trackledger.persistence.engine import create_database_engine

        # Port 1 is reserved and nothing listens on it, so connecting fails fast
        # rather than hanging. Built through validation rather than model_copy,
        # which would bypass it.
        unreachable = load_settings(
            _env_file=None,
            DB_PASSWORD="unused-no-connection-will-be-made",
            DB_HOST="127.0.0.1",
            DB_PORT="1",
            TRACKLEDGER_DB_CONNECT_TIMEOUT_SECONDS="2",
        )
        broken = create_database_engine(unreachable)
        try:
            status = migration_status(broken)
            assert status.state is MigrationState.UNKNOWN
            assert status.is_ready is False
        finally:
            broken.dispose()


class TestDeploymentMarker:
    """The persistence proof required by PRD.md §8.1."""

    def test_creates_the_marker_on_a_fresh_database(self, db_session: Session) -> None:
        assert read_deployment_marker(db_session) is None

        marker = ensure_deployment_marker(db_session, version="0.1.0", build_sha="abc123")
        assert marker.created_by_version == "0.1.0"
        assert marker.created_by_build_sha == "abc123"
        assert marker.created_at.tzinfo is not None

    def test_is_idempotent_and_preserves_the_original_identity(self, db_session: Session) -> None:
        """The whole point: the identity must survive, unchanged, across restarts.

        If a second call produced a new id, the marker would prove nothing — it
        would look identical whether or not the volume had been wiped.
        """
        first = ensure_deployment_marker(db_session, version="0.1.0")
        second = ensure_deployment_marker(db_session, version="0.1.1")

        assert second.installation_id == first.installation_id
        assert second.created_at == first.created_at
        assert second.created_by_version == "0.1.0", "must record the ORIGINAL version"

    def test_survives_a_new_session_and_engine(self, migrated_engine: Engine) -> None:
        """Persistence across connections, which is what container restart is."""
        with Session(migrated_engine) as session, session.begin():
            created = ensure_deployment_marker(session, version="0.1.0")

        with Session(migrated_engine) as session:
            observed = read_deployment_marker(session)

        assert observed is not None
        assert observed.installation_id == created.installation_id
        assert observed.created_at == created.created_at

    def test_database_refuses_a_second_marker_row(self, db_session: Session) -> None:
        """Enforced by the database, not only by application logic."""
        ensure_deployment_marker(db_session, version="0.1.0")
        db_session.add(DeploymentMarker(singleton=1, created_by_version="9.9.9"))
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_database_refuses_a_singleton_other_than_one(self, db_session: Session) -> None:
        db_session.add(DeploymentMarker(singleton=2, created_by_version="0.1.0"))
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_reports_an_age(self, db_session: Session) -> None:
        marker = ensure_deployment_marker(db_session, version="0.1.0")
        assert marker.age_seconds >= 0


class TestJobConstraintsEnforced:
    """CHECK constraints must be enforced by PostgreSQL, not just declared."""

    def test_rejects_an_unknown_state(self, db_session: Session) -> None:
        db_session.add(
            Job(kind="synthetic_noop", pool="analysis", state="not_a_real_state", max_attempts=3)
        )
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_rejects_an_unknown_pool(self, db_session: Session) -> None:
        """Including 'execution', which must not exist before release 0.7."""
        db_session.add(Job(kind="synthetic_noop", pool="execution", state="queued", max_attempts=3))
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_rejects_negative_attempts(self, db_session: Session) -> None:
        db_session.add(
            Job(kind="synthetic_noop", pool="analysis", state="queued", attempts=-1, max_attempts=3)
        )
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_rejects_a_half_set_lease(self, db_session: Session) -> None:
        """Fencing depends on the pair being set or unset together (§5)."""
        db_session.add(
            Job(
                kind="synthetic_noop",
                pool="analysis",
                state="running",
                max_attempts=3,
                lease_token=uuid4(),
                lease_expires_at=None,
            )
        )
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_accepts_a_fully_set_lease(self, db_session: Session) -> None:
        from trackledger.persistence.base import utc_now

        db_session.add(
            Job(
                kind="synthetic_noop",
                pool="analysis",
                state="running",
                max_attempts=3,
                lease_token=uuid4(),
                lease_expires_at=utc_now(),
            )
        )
        db_session.flush()

    def test_enforces_idempotency_key_uniqueness(self, db_session: Session) -> None:
        """Deduplicates logically identical work (§5)."""
        for _ in range(2):
            db_session.add(
                Job(
                    kind="synthetic_noop",
                    pool="analysis",
                    state="queued",
                    max_attempts=3,
                    idempotency_key="same-key",
                )
            )
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_allows_many_jobs_without_an_idempotency_key(self, db_session: Session) -> None:
        """NULL is not equal to NULL, so unenforced keys must not collide."""
        for _ in range(3):
            db_session.add(
                Job(kind="synthetic_noop", pool="analysis", state="queued", max_attempts=3)
            )
        db_session.flush()

    def test_applies_server_defaults(self, db_session: Session) -> None:
        job = Job(kind="synthetic_noop", pool="analysis", max_attempts=3)
        db_session.add(job)
        db_session.flush()
        db_session.refresh(job)

        assert job.state == "queued"
        assert job.payload == {}
        assert job.attempts == 0
        assert job.priority == 0
        assert job.created_at.tzinfo is not None
        assert job.not_before.tzinfo is not None


class TestJobEventCascade:
    def test_events_are_deleted_with_their_job(self, db_session: Session) -> None:
        job = Job(kind="synthetic_noop", pool="analysis", max_attempts=3)
        db_session.add(job)
        db_session.flush()
        db_session.add(JobEvent(job_id=job.id, event="enqueued"))
        db_session.flush()

        db_session.delete(job)
        db_session.flush()

        assert db_session.execute(select(JobEvent)).scalars().all() == []

    def test_rejects_an_event_for_a_nonexistent_job(self, db_session: Session) -> None:
        db_session.add(JobEvent(job_id=uuid4(), event="enqueued"))
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_rejects_an_unknown_event_kind(self, db_session: Session) -> None:
        job = Job(kind="synthetic_noop", pool="analysis", max_attempts=3)
        db_session.add(job)
        db_session.flush()
        db_session.add(JobEvent(job_id=job.id, event="teleported"))
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_event_ids_are_monotonic(self, db_session: Session) -> None:
        """Ordering by id must reproduce the order events happened."""
        job = Job(kind="synthetic_noop", pool="analysis", max_attempts=3)
        db_session.add(job)
        db_session.flush()
        for event in ("enqueued", "claimed", "progress", "succeeded"):
            db_session.add(JobEvent(job_id=job.id, event=event))
            db_session.flush()

        events = (
            db_session.execute(
                select(JobEvent).where(JobEvent.job_id == job.id).order_by(JobEvent.id)
            )
            .scalars()
            .all()
        )
        assert [event.event for event in events] == ["enqueued", "claimed", "progress", "succeeded"]
        assert [event.id for event in events] == sorted(event.id for event in events)


class TestWorkerHeartbeat:
    def test_rejects_an_unknown_pool(self, db_session: Session) -> None:
        db_session.add(
            WorkerHeartbeat(
                worker_id=uuid4(), pool="execution", hostname="h", pid=1, version="0.1.0"
            )
        )
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_stores_probe_results_as_jsonb(self, db_session: Session) -> None:
        """The assets write probe the API cannot perform itself (plan §2.3)."""
        heartbeat = WorkerHeartbeat(
            worker_id=uuid4(),
            pool="analysis",
            hostname="worker-1",
            pid=42,
            version="0.1.0",
            probes={"assets_writable": True, "checked_at": "2026-11-30T00:00:00Z"},
        )
        db_session.add(heartbeat)
        db_session.flush()
        db_session.refresh(heartbeat)

        assert heartbeat.probes is not None
        assert heartbeat.probes["assets_writable"] is True

    def test_timestamps_come_from_the_database_clock(self, db_session: Session) -> None:
        """Comparing freshness across containers needs one clock, not several."""
        heartbeat = WorkerHeartbeat(
            worker_id=uuid4(), pool="analysis", hostname="h", pid=1, version="0.1.0"
        )
        db_session.add(heartbeat)
        db_session.flush()
        db_session.refresh(heartbeat)

        assert heartbeat.last_seen_at.tzinfo is not None
        assert heartbeat.started_at.tzinfo is not None


class TestTimestampRoundTrip:
    def test_naive_datetimes_are_refused_by_the_column_type(self, db_session: Session) -> None:
        """Enforced on the way into a real database, not only in a unit test."""
        from datetime import datetime

        job = Job(
            kind="synthetic_noop",
            pool="analysis",
            max_attempts=3,
            not_before=datetime(2026, 1, 1, 12, 0),  # noqa: DTZ001
        )
        db_session.add(job)
        with pytest.raises((ValueError, DBAPIError, IntegrityError, Exception)):
            db_session.flush()

    def test_aware_datetimes_round_trip_as_utc(self, db_session: Session) -> None:
        from datetime import UTC, datetime, timedelta, timezone

        original = datetime(2026, 6, 1, 12, 0, tzinfo=timezone(timedelta(hours=5)))
        job = Job(kind="synthetic_noop", pool="analysis", max_attempts=3, not_before=original)
        db_session.add(job)
        db_session.flush()
        db_session.expire(job)

        assert job.not_before == original
        assert job.not_before.utcoffset() == UTC.utcoffset(None)


class TestIndexesExist:
    """The claim query's indexes must actually be created, not just declared."""

    def test_partial_claim_index_exists(self, migrated_engine: Engine) -> None:
        indexes = {index["name"] for index in inspect(migrated_engine).get_indexes("job")}
        assert "ix_job_claimable" in indexes
        assert "ix_job_expired_leases" in indexes

    def test_claim_index_is_actually_partial(self, migrated_engine: Engine) -> None:
        """A non-partial index would span every historical job row."""
        with migrated_engine.connect() as connection:
            definition = connection.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_job_claimable'")
            ).scalar_one()
        assert "WHERE" in definition.upper()
        assert "queued" in definition

    def test_heartbeat_lookup_index_exists(self, migrated_engine: Engine) -> None:
        indexes = {
            index["name"] for index in inspect(migrated_engine).get_indexes("worker_heartbeat")
        }
        assert "ix_worker_heartbeat_pool_last_seen_at" in indexes
