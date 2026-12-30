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
import uuid
from typing import TYPE_CHECKING, Any

import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from tests import database_probe
from tests.planning_catalogue import PASSWORD as PLANNING_PASSWORD
from tests.planning_catalogue import Catalogue
from trackledger.config import Settings, get_settings, load_settings
from trackledger.persistence.analysis import (
    DuplicateEdge,
    DuplicateGroup,
    DuplicateGroupMember,
    EdgeClassification,
    EvidenceMechanism,
    GroupRelation,
    InheritanceSuggestion,
    KeeperOutcome,
    KeeperRecommendation,
)
from trackledger.persistence.catalogue import (
    File,
    FileKind,
    FileRevision,
    FileState,
    FileTags,
    Library,
)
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

REVIEW_PASSWORD = "api-review-password"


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


# ---------------------------------------------------------------------------
# The duplicate-review catalogue, signed in
# ---------------------------------------------------------------------------
#
# A module that defines its own `client` overrides the one here.


@pytest.fixture
def api_settings(test_database_url: str) -> Settings:
    return load_settings(
        _env_file=None,
        DATABASE_URL=test_database_url,
        TRACKLEDGER_OWNER_USERNAME="owner",
        TRACKLEDGER_OWNER_PASSWORD=REVIEW_PASSWORD,
        TRACKLEDGER_ALLOW_INSECURE_COOKIES="true",
    )


@pytest.fixture
def seeded(migrated_engine: Engine, api_settings: Settings) -> dict[str, Any]:
    """A catalogue with one equality group, one candidate pair and suggestions."""
    with Session(migrated_engine) as session, session.begin():
        library = Library(name="API", root_path="/music")
        session.add(library)
        session.flush()

        built: dict[str, Any] = {}
        for name, path, tags in (
            ("keeper", "Album/keeper.mp3", {"artist": "A", "title": "T", "album": "Album"}),
            ("copy", "Elsewhere/copy.mp3", {"artist": "A", "title": "T"}),
            ("other", "Other/other.mp3", {"artist": "B", "title": "U"}),
        ):
            record = File(
                library_id=library.id,
                relative_path=path,
                normalised_path=path.casefold(),
                state=FileState.PRESENT.value,
                kind=FileKind.AUDIO_SUPPORTED.value,
            )
            session.add(record)
            session.flush()
            revision = FileRevision(
                file_id=record.id,
                size_bytes=4_000_000,
                mtime_ns=1,
                sha256=uuid.uuid4().hex * 2,
                parse_status="ok",
                container="mp3",
                audio_codec="mp3",
                bitrate_bps=320_000,
                bitrate_source="frame_header",
                sample_rate_hz=44_100,
                channels=2,
                duration_seconds=210.0,
                observer_version="0.2.0",
            )
            session.add(revision)
            session.flush()
            record.current_revision_id = revision.id
            session.add(
                FileTags(
                    revision_id=revision.id,
                    has_tags=True,
                    **tags,
                    artist_normalised=(tags.get("artist") or "").casefold() or None,
                    title_normalised=(tags.get("title") or "").casefold() or None,
                    album_normalised=(tags.get("album") or "").casefold() or None,
                )
            )
            session.flush()
            built[name] = (record, revision)

        group_key = "bytes:sha256:" + "a" * 64
        group = DuplicateGroup(
            library_id=library.id,
            group_key=group_key,
            relation=GroupRelation.BYTES.value,
            relation_version="v1",
            comparison_domain="sha256",
            shared_value="a" * 64,
            member_count=2,
            total_bytes=8_000_000,
        )
        session.add(group)
        session.flush()
        for name in ("keeper", "copy"):
            record, revision = built[name]
            session.add(
                DuplicateGroupMember(group_id=group.id, file_id=record.id, revision_id=revision.id)
            )
        session.add(
            KeeperRecommendation(
                library_id=library.id,
                group_key=group_key,
                outcome=KeeperOutcome.RECOMMENDED.value,
                recommended_file_id=built["keeper"][0].id,
                reason_code="metadata_completeness",
                explanation={"summary": "Better tagged, identical audio."},
            )
        )
        session.add(
            InheritanceSuggestion(
                library_id=library.id,
                group_key=group_key,
                target_file_id=built["keeper"][0].id,
                target_revision_id=built["keeper"][1].id,
                source_file_id=built["copy"][0].id,
                source_revision_id=built["copy"][1].id,
                field="genre",
                proposed_value="Electronic",
                rationale="The keeper has no genre.",
            )
        )

        first, second = sorted(
            (built["keeper"][1], built["other"][1]), key=lambda revision: str(revision.id)
        )
        session.add(
            DuplicateEdge(
                library_id=library.id,
                revision_a_id=first.id,
                revision_b_id=second.id,
                file_a_id=first.file_id,
                file_b_id=second.file_id,
                method=EvidenceMechanism.FINGERPRINT.value,
                method_version="v1",
                config_hash="deadbeef",
                classification=EdgeClassification.PROBABLE_RECORDING.value,
                score=0.93,
                evidence={
                    "coverage": 0.95,
                    "offset": 0,
                    "thresholds": {"fingerprint_match": 0.85},
                },
            )
        )
        session.flush()
        library_id = library.id
        # Identifiers captured inside the transaction. Reading them from the
        # ORM objects afterwards raises DetachedInstanceError, because the
        # session that loaded them has closed.
        identifiers = {name: (record.id, revision.id) for name, (record, revision) in built.items()}

    return {
        "library_id": library_id,
        "group_key": group_key,
        "files": identifiers,
        "engine": migrated_engine,
        "settings": api_settings,
    }


@pytest.fixture
def client(seeded: dict[str, Any]) -> Iterator[TestClient]:
    from trackledger.api.app import create_app

    app = create_app(seeded["settings"], engine=seeded["engine"])
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/v1/auth/login", json={"username": "owner", "password": REVIEW_PASSWORD}
        )
        assert response.status_code == 200
        yield test_client
