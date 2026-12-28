"""Engine and session lifecycle, offline migrations, and the branched-history guard.

What these cover is the plumbing every request and every worker stands on, none
of which a test would otherwise reach except by accident:

* ``session_scope`` commits on success and rolls back, and re-raises, on failure;
* the process-wide engine and session factory are cached, and ``dispose_engine``
  really lets go of them;
* ``pool_pre_ping`` recovers a connection the server closed while the stack sat
  idle, which is the normal overnight state of a NAS deployment;
* ``alembic upgrade --sql`` works. The documented upgrade procedure tells the
  operator to read the generated SQL before applying it to a database holding
  real data, so a broken offline mode breaks the procedure at the one step meant
  to make it safe;
* migrations can be driven with an explicit URL and no application configuration
  at all, which is how the production migration container is invoked;
* a branched migration history fails loudly rather than letting ``upgrade head``
  pick a branch.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING, Any

import pytest
from alembic import command as alembic_command
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from trackledger.jobs import queue
from trackledger.persistence import engine as engine_module
from trackledger.persistence import schema as schema_module
from trackledger.persistence.engine import (
    create_database_engine,
    dispose_engine,
    get_engine,
    get_sessionmaker,
    session_scope,
)
from trackledger.persistence.models import Job
from trackledger.persistence.schema import alembic_config, expected_head

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy.engine import Engine

    from trackledger.config import Settings


@pytest.fixture
def process_engine(
    migrated_engine: Engine, test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Point the process-wide engine at the test database, and let go of it after."""
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    dispose_engine()
    yield
    dispose_engine()


# ---------------------------------------------------------------------------
# session_scope
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestSessionScope:
    def test_commits_when_the_block_succeeds(
        self, process_engine: None, migrated_engine: Engine
    ) -> None:
        with session_scope() as session:
            job = queue.enqueue(session, kind="synthetic_noop", pool="analysis")
            job_id = job.id

        with Session(migrated_engine) as check:
            assert check.get(Job, job_id) is not None

    def test_rolls_back_and_reraises_when_the_block_fails(
        self, process_engine: None, migrated_engine: Engine
    ) -> None:
        with pytest.raises(RuntimeError, match="the block failed"), session_scope() as session:
            queue.enqueue(session, kind="synthetic_noop", pool="analysis")
            session.flush()
            raise RuntimeError("the block failed")

        with Session(migrated_engine) as check:
            assert check.execute(select(Job)).scalars().all() == []

    def test_the_connection_goes_back_to_the_pool_either_way(self, process_engine: None) -> None:
        pool = get_engine().pool
        with session_scope():
            pass
        with pytest.raises(ValueError), session_scope():
            raise ValueError
        assert pool.checkedout() == 0  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# The caches
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestEngineCaches:
    def test_one_engine_and_one_factory_per_process(self, process_engine: None) -> None:
        assert get_engine() is get_engine()
        assert get_sessionmaker() is get_sessionmaker()
        assert get_sessionmaker().kw["bind"] is get_engine()

    def test_dispose_lets_go_of_both_so_the_next_call_builds_fresh_ones(
        self, process_engine: None
    ) -> None:
        engine, factory = get_engine(), get_sessionmaker()
        with engine.connect():
            pass
        assert engine.pool.checkedin() >= 1  # type: ignore[attr-defined]

        dispose_engine()

        assert engine.pool.checkedin() == 0  # type: ignore[attr-defined]
        assert get_engine() is not engine
        assert get_sessionmaker() is not factory

    def test_disposing_when_nothing_was_created_does_not_create_an_engine(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Called on shutdown paths where no database was ever needed."""
        dispose_engine()
        built: list[object] = []

        def record(*_args: object, **_kwargs: object) -> None:
            built.append(1)

        monkeypatch.setattr(engine_module, "create_database_engine", record)
        dispose_engine()
        assert built == []


# ---------------------------------------------------------------------------
# pool_pre_ping
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestConnectionRecovery:
    def test_a_connection_the_server_closed_while_idle_is_replaced_not_handed_out(
        self, migrated_engine: Engine, integration_settings: Settings
    ) -> None:
        """The overnight NAS case: the server drops idle connections, the app does not know."""
        engine = create_database_engine(integration_settings.model_copy(update={"db_pool_size": 1}))
        try:
            with engine.connect() as connection:
                victim = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()

            # The server closes the pooled connection from the outside.
            with migrated_engine.connect() as killer:
                killer.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": victim})

            with engine.connect() as connection:
                survivor = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()
            assert survivor != victim
        finally:
            engine.dispose()

    def test_the_control_without_pre_ping_would_have_failed(
        self, migrated_engine: Engine, integration_settings: Settings
    ) -> None:
        """Shows the test above is about pre-ping and not about PostgreSQL being forgiving."""
        from sqlalchemy import create_engine

        engine = create_engine(
            integration_settings.sqlalchemy_url.get_secret_value(),
            pool_size=1,
            max_overflow=0,
            pool_pre_ping=False,
        )
        try:
            with engine.connect() as connection:
                victim = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()
            with migrated_engine.connect() as killer:
                killer.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": victim})
            with pytest.raises(OperationalError), engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        finally:
            engine.dispose()

    def test_every_connection_carries_the_timeout_and_utc(self, migrated_engine: Engine) -> None:
        with migrated_engine.connect() as connection:
            assert connection.execute(text("SHOW statement_timeout")).scalar_one() == "30s"
            assert connection.execute(text("SHOW timezone")).scalar_one() == "UTC"

    def test_a_reused_connection_still_carries_them(
        self, migrated_engine: Engine, integration_settings: Settings
    ) -> None:
        """Settings made inside a transaction would be lost when it is rolled back."""
        engine = create_database_engine(integration_settings.model_copy(update={"db_pool_size": 1}))
        query = text(
            "SELECT pg_backend_pid(), current_setting('statement_timeout'), "
            "current_setting('timezone')"
        )
        try:
            with engine.connect() as connection:
                first = tuple(connection.execute(query).one())
                connection.rollback()
            with engine.connect() as connection:
                second = tuple(connection.execute(query).one())
            assert second == first
            assert second[1:] == ("30s", "UTC")
        finally:
            engine.dispose()


# ---------------------------------------------------------------------------
# Offline migrations and the logging fallback
# ---------------------------------------------------------------------------


class TestOfflineMigrations:
    """``alembic upgrade --sql``: reviewing what would run before it runs."""

    def _emit(self, url: str) -> str:
        config = alembic_config(url)
        buffer = io.StringIO()
        config.output_buffer = buffer
        alembic_command.upgrade(config, "base:head", sql=True)
        return buffer.getvalue()

    def test_emits_the_whole_upgrade_as_sql_without_connecting(self) -> None:
        # Port 1: nothing listens, so any attempt to connect would fail the test.
        sql = self._emit("postgresql+psycopg://nobody:nothing@127.0.0.1:1/none")

        assert "CREATE TABLE alembic_version" in sql
        assert "CREATE TABLE job " in sql or "CREATE TABLE job (" in sql
        assert "CREATE TABLE file " in sql or "CREATE TABLE file (" in sql
        # The last statement moves the recorded revision to the head.
        assert f"SET version_num='{expected_head()}'" in sql.rsplit("UPDATE alembic_version", 1)[-1]
        # Values are written out, not left as bind parameters the reader cannot see.
        assert "%(" not in sql

    def test_the_sql_names_every_revision_in_order(self) -> None:
        sql = self._emit("postgresql+psycopg://nobody:nothing@127.0.0.1:1/none")
        runs = [line for line in sql.splitlines() if line.startswith("-- Running upgrade")]
        assert runs, sql
        assert runs[0].startswith("-- Running upgrade  -> 0001")
        assert runs[-1].endswith(str(expected_head()))

    def test_no_credential_reaches_the_emitted_sql(self) -> None:
        sql = self._emit("postgresql+psycopg://nobody:the-password@127.0.0.1:1/none")
        assert "the-password" not in sql


class TestMigrationsWithoutApplicationConfiguration:
    def test_logging_falls_back_to_defaults_when_settings_are_absent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An operator running a migration against some other database has no app settings.

        Failing to log is not a reason to fail a migration (migrations/env.py). The
        environment-stripping fixture means ``get_settings`` raises here, which is
        the condition, so what is asserted is that the default configuration is what
        ran.
        """
        import trackledger.logging as logging_module

        calls: list[dict[str, Any]] = []
        original = logging_module.configure_logging

        def spy(*args: Any, **kwargs: Any) -> None:
            calls.append({"args": args, "kwargs": kwargs})
            original(*args, **kwargs)

        monkeypatch.setattr(logging_module, "configure_logging", spy)
        config = alembic_config("postgresql+psycopg://nobody:nothing@127.0.0.1:1/none")
        config.output_buffer = io.StringIO()

        alembic_command.upgrade(config, "base:head", sql=True)

        assert calls == [{"args": (), "kwargs": {}}], "expected the argument-free fallback"


# ---------------------------------------------------------------------------
# A branched history
# ---------------------------------------------------------------------------


class _FakeScript:
    def __init__(self, heads: list[str]) -> None:
        self._heads = heads

    def get_heads(self) -> list[str]:
        return self._heads


class TestBranchedHistory:
    @pytest.fixture(autouse=True)
    def _fresh_cache(self) -> Iterator[None]:
        expected_head.cache_clear()
        yield
        expected_head.cache_clear()

    def _history(self, monkeypatch: pytest.MonkeyPatch, heads: list[str]) -> None:
        monkeypatch.setattr(
            ScriptDirectory,
            "from_config",
            lambda _config: _FakeScript(heads),
        )

    def test_two_heads_fail_loudly_naming_both(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._history(monkeypatch, ["0009a", "0009b"])
        with pytest.raises(RuntimeError, match="2 heads") as caught:
            expected_head()
        assert "0009a" in str(caught.value)
        assert "0009b" in str(caught.value)
        assert "merge" in str(caught.value)

    def test_one_head_is_returned(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._history(monkeypatch, ["0009"])
        assert expected_head() == "0009"

    def test_an_empty_history_is_none_not_an_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._history(monkeypatch, [])
        assert expected_head() is None

    def test_unreadable_scripts_are_reported_not_raised(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A status endpoint must say the image is broken, not become a 500."""

        def unreadable(_config: object) -> None:
            raise OSError("scripts missing from the image")

        monkeypatch.setattr(ScriptDirectory, "from_config", unreadable)
        assert expected_head() is None

    def test_the_status_endpoint_input_reports_unknown_for_a_branched_history(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`migration_status` swallows the error so readiness reports it instead of dying."""
        from sqlalchemy import create_engine
        from sqlalchemy.pool import NullPool

        self._history(monkeypatch, ["a", "b"])
        engine = create_engine("postgresql+psycopg://u:p@127.0.0.1:1/none", poolclass=NullPool)
        status = schema_module.migration_status(engine)
        assert status.state is schema_module.MigrationState.UNKNOWN
        assert status.is_ready is False
