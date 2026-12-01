"""Integration tests for the ``trackledger migrate`` command.

This is the module that runs as the production one-shot migration container. Its
exit codes are the only signal Compose has about whether the stack may proceed,
and the only thing an operator sees without reading logs, so each one is tested
rather than assumed.

The most important test here is :meth:`TestApplyMigrations.test_refuses_when_the_database_is_ahead`.
Refusing to run against a database migrated by a newer build is a data-safety
behaviour: "upgrading" would silently do nothing while the application went on to
query columns it believes exist.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from sqlalchemy import inspect, text

from trackledger.migrate import apply_migrations, report_status, wait_for_database
from trackledger.persistence.markers import read_deployment_marker
from trackledger.persistence.schema import current_revision, expected_head

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

pytestmark = pytest.mark.integration

#: Exit codes, mirrored from trackledger.cli so a change there fails here.
EXIT_OK = 0
EXIT_DATABASE_UNAVAILABLE = 3
EXIT_SCHEMA_AHEAD = 4
EXIT_SCHEMA_NOT_CURRENT = 6


@pytest.fixture
def unreachable_settings() -> Settings:
    """Settings pointing at a port nothing listens on, so connecting fails fast."""
    from trackledger.config import load_settings

    return load_settings(
        _env_file=None,
        DB_PASSWORD="unused-no-connection-will-be-made",
        DB_HOST="127.0.0.1",
        DB_PORT="1",
        TRACKLEDGER_DB_CONNECT_TIMEOUT_SECONDS="1",
    )


class TestWaitForDatabase:
    def test_returns_immediately_when_reachable(self, clean_engine: Engine) -> None:
        assert wait_for_database(clean_engine, timeout_seconds=5) is True

    def test_returns_false_after_the_timeout(self, unreachable_settings: Settings) -> None:
        """Bounded, so a misconfiguration is not mistaken for slow startup."""
        from trackledger.persistence.engine import create_database_engine

        engine = create_database_engine(unreachable_settings)
        try:
            assert wait_for_database(engine, timeout_seconds=1.0, interval_seconds=0.2) is False
        finally:
            engine.dispose()

    def test_respects_a_short_timeout(self, unreachable_settings: Settings) -> None:
        """It must not block a container start for minutes."""
        import time

        from trackledger.persistence.engine import create_database_engine

        engine = create_database_engine(unreachable_settings)
        try:
            started = time.monotonic()
            wait_for_database(engine, timeout_seconds=1.0, interval_seconds=0.2)
            assert time.monotonic() - started < 10.0
        finally:
            engine.dispose()


class TestApplyMigrations:
    def test_migrates_an_empty_database_and_creates_the_marker(
        self, clean_engine: Engine, integration_settings: Settings, db_cleanup: None
    ) -> None:
        assert apply_migrations(integration_settings, wait_seconds=10) == EXIT_OK

        assert current_revision(clean_engine) == expected_head()
        assert {"deployment_marker", "job", "job_event", "worker_heartbeat"} <= set(
            inspect(clean_engine).get_table_names()
        )

    def test_is_idempotent_and_preserves_the_installation_identity(
        self, clean_engine: Engine, integration_settings: Settings, db_cleanup: None
    ) -> None:
        """The migration container may re-run on every redeployment.

        A second run must not mint a new installation identity, or the marker
        would prove nothing about persistence.
        """
        from sqlalchemy.orm import Session

        assert apply_migrations(integration_settings, wait_seconds=10) == EXIT_OK
        with Session(clean_engine) as session:
            first = read_deployment_marker(session)

        assert apply_migrations(integration_settings, wait_seconds=10) == EXIT_OK
        with Session(clean_engine) as session:
            second = read_deployment_marker(session)

        assert first is not None
        assert second is not None
        assert second.installation_id == first.installation_id
        assert second.created_at == first.created_at

    def test_refuses_when_the_database_is_ahead(
        self, clean_engine: Engine, integration_settings: Settings, db_cleanup: None
    ) -> None:
        """A rollback to an older image against a newer schema must be refused.

        Proceeding would be the dangerous outcome: ``upgrade head`` has nothing
        to apply, so it would succeed, and the application would then query a
        schema it does not actually understand. The remedy is to deploy the
        matching version or restore the matching backup — never to migrate on.
        """
        assert apply_migrations(integration_settings, wait_seconds=10) == EXIT_OK
        with clean_engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num = '9999'"))

        assert apply_migrations(integration_settings, wait_seconds=10) == EXIT_SCHEMA_AHEAD

        # And it must not have altered the version it refused to act on.
        with clean_engine.connect() as connection:
            remaining = connection.execute(text("SELECT version_num FROM alembic_version"))
            assert remaining.scalar_one() == "9999"

    def test_reports_database_unavailable(self, unreachable_settings: Settings) -> None:
        assert apply_migrations(unreachable_settings, wait_seconds=1) == EXIT_DATABASE_UNAVAILABLE

    def test_exit_codes_are_distinct(self) -> None:
        """A one-shot container's status is the only signal without logs."""
        codes = [EXIT_OK, EXIT_DATABASE_UNAVAILABLE, EXIT_SCHEMA_AHEAD, EXIT_SCHEMA_NOT_CURRENT]
        assert len(codes) == len(set(codes))

    def test_exit_codes_match_the_cli(self) -> None:
        from trackledger import cli

        assert cli.EXIT_OK == EXIT_OK
        assert cli.EXIT_DATABASE_UNAVAILABLE == EXIT_DATABASE_UNAVAILABLE
        assert cli.EXIT_SCHEMA_AHEAD == EXIT_SCHEMA_AHEAD
        assert cli.EXIT_SCHEMA_NOT_CURRENT == EXIT_SCHEMA_NOT_CURRENT


class TestReportStatus:
    def test_reports_not_current_on_an_empty_database(
        self,
        clean_engine: Engine,
        integration_settings: Settings,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        del clean_engine
        assert report_status(integration_settings) == EXIT_SCHEMA_NOT_CURRENT
        assert "not_initialised" in capsys.readouterr().out

    def test_reports_current_after_migrating(
        self,
        migrated_engine: Engine,
        integration_settings: Settings,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        del migrated_engine
        assert report_status(integration_settings) == EXIT_OK
        output = capsys.readouterr().out
        assert "up_to_date" in output
        assert expected_head() is not None
        assert str(expected_head()) in output

    def test_reports_unreachable_database(
        self, unreachable_settings: Settings, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert report_status(unreachable_settings) == EXIT_DATABASE_UNAVAILABLE
        assert "unreachable" in capsys.readouterr().err

    def test_output_contains_no_credentials(
        self,
        migrated_engine: Engine,
        integration_settings: Settings,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        del migrated_engine
        report_status(integration_settings)
        captured = capsys.readouterr()
        password = "devpass"
        assert password not in captured.out
        assert password not in captured.err


class TestEngineHelpers:
    """Health-check helpers must report failure, never raise it."""

    def test_ping_succeeds_against_a_live_database(self, clean_engine: Engine) -> None:
        from trackledger.persistence.engine import ping

        assert ping(clean_engine) is True

    def test_ping_returns_false_rather_than_raising(self, unreachable_settings: Settings) -> None:
        """A readiness probe must report an outage, not become one."""
        from trackledger.persistence.engine import create_database_engine, ping

        engine = create_database_engine(unreachable_settings)
        try:
            assert ping(engine) is False
        finally:
            engine.dispose()

    def test_server_version_is_reported(self, clean_engine: Engine) -> None:
        from trackledger.persistence.engine import server_version

        version = server_version(clean_engine)
        assert version is not None
        assert version.startswith("16"), f"expected PostgreSQL 16, got {version}"

    def test_server_version_returns_none_when_unavailable(
        self, unreachable_settings: Settings
    ) -> None:
        from trackledger.persistence.engine import create_database_engine, server_version

        engine = create_database_engine(unreachable_settings)
        try:
            assert server_version(engine) is None
        finally:
            engine.dispose()

    def test_connections_are_set_to_utc(self, clean_engine: Engine) -> None:
        """Timestamps must not depend on the container's timezone."""
        with clean_engine.connect() as connection:
            assert connection.execute(text("SHOW TIME ZONE")).scalar_one() == "UTC"

    def test_connections_carry_a_statement_timeout(self, clean_engine: Engine) -> None:
        """A runaway query holding a pool slot and a lock is worse than a failure."""
        with clean_engine.connect() as connection:
            timeout = connection.execute(text("SHOW statement_timeout")).scalar_one()
        assert timeout not in {"0", 0}

    def test_application_name_is_set_for_diagnosis(self, clean_engine: Engine) -> None:
        """So `pg_stat_activity` identifies TrackLedger's connections."""
        with clean_engine.connect() as connection:
            name = connection.execute(text("SHOW application_name")).scalar_one()
        assert "trackledger" in name


class TestSessionScope:
    def test_commits_on_success(self, migrated_engine: Engine) -> None:
        from sqlalchemy.orm import Session

        from trackledger.persistence.models import Job

        with Session(migrated_engine) as session, session.begin():
            session.add(Job(kind="synthetic_noop", pool="analysis", max_attempts=3))

        with Session(migrated_engine) as session:
            assert session.query(Job).count() == 1

    def test_rolls_back_on_failure(self, migrated_engine: Engine) -> None:
        from sqlalchemy.orm import Session

        from trackledger.persistence.models import Job

        with (
            pytest.raises(RuntimeError, match="deliberate"),
            Session(migrated_engine) as session,
            session.begin(),
        ):
            session.add(Job(kind="synthetic_noop", pool="analysis", max_attempts=3))
            session.flush()
            raise RuntimeError("deliberate failure")

        with Session(migrated_engine) as session:
            assert session.query(Job).count() == 0


@pytest.fixture
def db_cleanup(clean_engine: Engine) -> None:
    """Marker fixture making a test's dependence on a reset schema explicit."""
    del clean_engine
    return


class TestMigrateThroughTheCli:
    """The production entry point, not just the functions behind it.

    The migration container runs ``trackledger migrate``; these cover the
    dispatcher, argument parsing and exit-code propagation together.
    """

    def test_migrate_via_cli_succeeds(
        self,
        clean_engine: Engine,
        test_database_url: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from trackledger.cli import main

        monkeypatch.setenv("DATABASE_URL", test_database_url)
        assert main(["migrate"]) == EXIT_OK
        assert current_revision(clean_engine) == expected_head()

    def test_migrate_status_via_cli_reports_not_current(
        self,
        clean_engine: Engine,
        test_database_url: str,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        del clean_engine
        from trackledger.cli import main

        monkeypatch.setenv("DATABASE_URL", test_database_url)
        assert main(["migrate", "--status"]) == EXIT_SCHEMA_NOT_CURRENT
        assert "not_initialised" in capsys.readouterr().out

    def test_migrate_status_via_cli_reports_current(
        self,
        migrated_engine: Engine,
        test_database_url: str,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        del migrated_engine
        from trackledger.cli import main

        monkeypatch.setenv("DATABASE_URL", test_database_url)
        assert main(["migrate", "--status"]) == EXIT_OK
        assert "up_to_date" in capsys.readouterr().out

    def test_cli_reports_invalid_configuration_before_connecting(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """With no credentials at all, fail on configuration, not connectivity."""
        from trackledger.cli import EXIT_CONFIG_ERROR, main

        assert main(["migrate"]) == EXIT_CONFIG_ERROR
        assert "DB_PASSWORD" in capsys.readouterr().err

    def test_cli_output_contains_no_credentials(
        self,
        migrated_engine: Engine,
        test_database_url: str,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        del migrated_engine
        from trackledger.cli import main

        monkeypatch.setenv("DATABASE_URL", test_database_url)
        main(["migrate", "--status"])
        captured = capsys.readouterr()
        assert "devpass" not in captured.out + captured.err
