"""Integration tests for least-privilege database roles.

Closes technical debt D1 and known issue K8 from release 0.1, where a single
shared role meant the API could execute DDL.

These ask **PostgreSQL** what each role can do, rather than checking that the
right GRANT statements were issued. The distinction matters: a grant that looks
correct but is overridden elsewhere would pass the second kind of test and fail
in production.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

from trackledger.config import ConfigurationError
from trackledger.persistence.roles import ensure_roles

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

pytestmark = pytest.mark.integration

API_PASSWORD = "test-api-password"
WORKER_PASSWORD = "test-worker-password"


@pytest.fixture
def role_settings(integration_settings: Settings) -> Settings:
    return integration_settings.model_copy(
        update={
            "db_api_password": _secret(API_PASSWORD),
            "db_worker_password": _secret(WORKER_PASSWORD),
        }
    )


def _secret(value: str) -> object:
    from pydantic import SecretStr

    return SecretStr(value)


def _connect_as(migrated_engine: Engine, user: str, password: str) -> Engine:
    """An engine connecting as ``user``, derived from the test database URL."""
    url = migrated_engine.url.set(username=user, password=password)
    return create_engine(
        url, poolclass=__import__("sqlalchemy.pool", fromlist=["NullPool"]).NullPool
    )


class TestEnsureRoles:
    def test_creates_both_runtime_roles(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        _drop_roles(migrated_engine)
        outcome = ensure_roles(migrated_engine, role_settings)
        assert outcome == {
            "trackledger_api": "created",
            "trackledger_worker": "created",
        }

    def test_is_idempotent(self, migrated_engine: Engine, role_settings: Settings) -> None:
        """Runs on every deployment, so a second run must be harmless."""
        _drop_roles(migrated_engine)
        ensure_roles(migrated_engine, role_settings)
        outcome = ensure_roles(migrated_engine, role_settings)
        assert set(outcome.values()) == {"password updated"}

    def test_requires_both_passwords(self, integration_settings: Settings) -> None:
        """The owner role is deliberately not a fallback."""
        settings = integration_settings.model_copy(update={"db_api_password": None})
        with pytest.raises(ConfigurationError, match="DB_API_PASSWORD"):
            settings.credentials_for("api")


class TestPrivilegesAreEnforced:
    """What PostgreSQL actually permits. The point of the whole exercise."""

    def test_api_role_cannot_execute_ddl(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        """D1/K8: in release 0.1 the API could create and drop tables."""
        _drop_roles(migrated_engine)
        ensure_roles(migrated_engine, role_settings)
        engine = _connect_as(migrated_engine, "trackledger_api", API_PASSWORD)
        try:
            with (
                engine.connect() as connection,
                pytest.raises(Exception, match="permission denied"),
            ):
                connection.execute(text("CREATE TABLE should_not_exist (id int)"))
        finally:
            engine.dispose()

    def test_worker_role_cannot_execute_ddl(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        _drop_roles(migrated_engine)
        ensure_roles(migrated_engine, role_settings)
        engine = _connect_as(migrated_engine, "trackledger_worker", WORKER_PASSWORD)
        try:
            with (
                engine.connect() as connection,
                pytest.raises(ProgrammingError, match="must be owner"),
            ):
                connection.execute(text("DROP TABLE job"))
        finally:
            engine.dispose()

    def test_api_role_can_read_and_enqueue(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        _drop_roles(migrated_engine)
        ensure_roles(migrated_engine, role_settings)
        engine = _connect_as(migrated_engine, "trackledger_api", API_PASSWORD)
        try:
            with engine.begin() as connection:
                connection.execute(text("SELECT count(*) FROM job"))
                connection.execute(
                    text(
                        "INSERT INTO job (id, kind, pool, state, max_attempts) "
                        "VALUES (gen_random_uuid(), 'synthetic_noop', 'analysis', 'queued', 3)"
                    )
                )
        finally:
            engine.dispose()

    def test_api_role_cannot_modify_the_installation_marker(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        """The persistence proof must not be rewritable by the web-facing role."""
        _drop_roles(migrated_engine)
        ensure_roles(migrated_engine, role_settings)
        engine = _connect_as(migrated_engine, "trackledger_api", API_PASSWORD)
        try:
            with (
                engine.connect() as connection,
                pytest.raises(Exception, match="permission denied"),
            ):
                connection.execute(
                    text("UPDATE deployment_marker SET created_by_version = 'tampered'")
                )
        finally:
            engine.dispose()

    def test_worker_role_can_write_operational_data(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        _drop_roles(migrated_engine)
        ensure_roles(migrated_engine, role_settings)
        engine = _connect_as(migrated_engine, "trackledger_worker", WORKER_PASSWORD)
        try:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO job (id, kind, pool, state, max_attempts) "
                        "VALUES (gen_random_uuid(), 'synthetic_noop', 'analysis', 'queued', 3)"
                    )
                )
        finally:
            engine.dispose()


def _drop_roles(engine: Engine) -> None:
    """Remove the runtime roles so a test starts from a known state.

    Checks existence first rather than catching the failure. Dropping a role
    that does not exist aborts the transaction, and the next statement then
    raises InFailedSqlTransaction - an InternalError, not a ProgrammingError -
    which escapes a narrow except clause. That passed locally, where the roles
    already existed, and failed in CI, where they did not.
    """
    with engine.begin() as connection:
        present = [
            row
            for row in ("trackledger_api", "trackledger_worker")
            if connection.execute(
                text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": row}
            ).scalar()
        ]

    for role in present:
        with engine.begin() as connection:
            connection.execute(text(f'DROP OWNED BY "{role}"'))
            connection.execute(text(f'DROP ROLE "{role}"'))
