"""Shared test fixtures.

Two things every test here depends on:

**Environment isolation.** Configuration comes from the environment and from
``.env`` files, so without isolation a developer's local ``.env`` would silently
change test outcomes, and tests would pass on one machine and fail on another.
Every test runs with TrackLedger's variables stripped and ``.env`` loading
disabled.

**Secret-registry isolation.** The redaction registry is process-global by
design. One test's fixture password must not survive into another's assertions,
in either direction: a leftover secret could make a redaction test pass for the
wrong reason.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

import pytest
from alembic import command as alembic_command
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from tests import database_probe
from tests.planning_catalogue import PASSWORD as PLANNING_PASSWORD
from tests.planning_catalogue import Catalogue
from trackledger.config import Settings, get_settings, load_settings
from trackledger.persistence.catalogue import Library
from trackledger.persistence.engine import create_database_engine
from trackledger.persistence.schema import alembic_config
from trackledger.planning.policies import ensure_policies
from trackledger.redaction import clear_secrets

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from sqlalchemy.engine import Engine

#: Prefixes and exact names owned by TrackLedger's configuration.
_OWNED_PREFIXES = ("TRACKLEDGER_", "DB_")
_OWNED_NAMES = ("DATABASE_URL",)

#: Names the isolation fixture must NOT strip. TRACKLEDGER_TEST_DATABASE_URL
#: matches the owned prefix but is test harness configuration, not application
#: configuration — stripping it would silently skip every integration test.
_PRESERVED_NAMES = frozenset({"TRACKLEDGER_TEST_DATABASE_URL", "TRACKLEDGER_REQUIRE_TEST_DATABASE"})

#: A password containing every character that breaks a naively assembled
#: connection URL. Used throughout so that percent-encoding is exercised by
#: default rather than only in the test that targets it.
AWKWARD_PASSWORD = "p@ss/w:rd?#%&=+ 1"


@pytest.fixture(autouse=True)
def isolate_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Strip TrackLedger configuration from the environment for every test."""
    for name in list(os.environ):
        if name in _PRESERVED_NAMES:
            continue
        if name.startswith(_OWNED_PREFIXES) or name in _OWNED_NAMES:
            monkeypatch.delenv(name, raising=False)
    clear_secrets()
    get_settings.cache_clear()
    yield
    clear_secrets()
    get_settings.cache_clear()


@pytest.fixture
def make_settings() -> Callable[..., Settings]:
    """Return a factory building validated settings from keyword overrides.

    ``.env`` discovery is disabled so results do not depend on the working
    directory or on files outside the test.
    """

    def factory(**overrides: Any) -> Settings:
        overrides.setdefault("DB_PASSWORD", AWKWARD_PASSWORD)
        return load_settings(_env_file=None, **overrides)

    return factory


@pytest.fixture
def settings(make_settings: Callable[..., Settings]) -> Settings:
    """Valid default settings, with an awkward password already registered."""
    return make_settings()


# ---------------------------------------------------------------------------
# Integration-test database fixtures
# ---------------------------------------------------------------------------
#
# Integration tests need a real PostgreSQL: the queue relies on
# `FOR UPDATE SKIP LOCKED`, partial indexes and JSONB, none of which SQLite can
# stand in for. Testing against a substitute would prove nothing about what runs
# in production.
#
# The database is the one `make dev-db` starts unless TRACKLEDGER_TEST_DATABASE_URL
# points elsewhere. The guard probes reachability within a short timeout, because
# the variable alone proves nothing (the Makefile exports it unconditionally):
#
#   * nothing answers            -> skip with an explanatory message
#   * answers but refuses us     -> FAIL (a specified database that is broken)
#   * nothing answers, and TRACKLEDGER_REQUIRE_TEST_DATABASE is set (CI) -> FAIL
#
# See tests/database_probe.py for the reasoning.


@pytest.fixture(scope="session")
def test_database_url() -> str:
    """The disposable test database URL; skip when absent, fail when broken."""
    url = database_probe.resolve_url()
    outcome, reason = database_probe.decide(url, required=database_probe.database_required())
    if outcome == "skip":
        pytest.skip(str(reason))
    if outcome == "fail":
        pytest.fail(str(reason), pytrace=False)
    return url


@pytest.fixture(scope="session")
def integration_settings(test_database_url: str) -> Settings:
    """Settings pointed at the disposable test database."""
    return load_settings(_env_file=None, DATABASE_URL=test_database_url)


@pytest.fixture
def clean_engine(integration_settings: Settings) -> Iterator[Engine]:
    """An engine against an empty database, with the public schema reset.

    For tests that drive migrations themselves and therefore need to control the
    schema. Resetting the schema rather than dropping the database keeps this
    usable against a database the test runner does not own.
    """
    engine = create_database_engine(integration_settings)
    _reset_schema(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def migrated_engine(clean_engine: Engine, integration_settings: Settings) -> Engine:
    """An engine against a database migrated to the expected head."""
    config = alembic_config(integration_settings.sqlalchemy_url.get_secret_value())
    alembic_command.upgrade(config, "head")
    return clean_engine


@pytest.fixture
def db_session(migrated_engine: Engine) -> Iterator[Session]:
    """A session against a freshly migrated database, rolled back afterwards."""
    with Session(migrated_engine) as session:
        yield session
        session.rollback()


def _reset_schema(engine: Engine) -> None:
    """Drop and recreate the public schema, leaving a genuinely empty database."""
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))


@pytest.fixture
def catalogue(migrated_engine: Engine, test_database_url: str) -> Catalogue:
    settings = load_settings(
        _env_file=None,
        DATABASE_URL=test_database_url,
        TRACKLEDGER_OWNER_USERNAME="owner",
        TRACKLEDGER_OWNER_PASSWORD=PLANNING_PASSWORD,
        TRACKLEDGER_ALLOW_INSECURE_COOKIES="true",
    )
    factory = sessionmaker(migrated_engine, expire_on_commit=False)
    with factory.begin() as session:
        library = Library(name="Planning", root_path="/music")
        session.add(library)
        session.flush()
        ensure_policies(session, library, settings)
        library_id = library.id
    return Catalogue(migrated_engine, settings, factory, library_id)
