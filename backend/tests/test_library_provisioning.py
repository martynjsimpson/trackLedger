"""Provisioning the library row from configuration.

Release 0.2.0 and 0.2.1 shipped with no code path that created a library row.
Every development stack had one inserted by hand, so nothing ever exercised a
first install, and the deployed application came up with nothing to scan and no
way to create it from the interface.

These tests exist for that reason, and the first one is the one that matters:
from a genuinely empty database, a migration must leave a usable library behind.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from trackledger.config import load_settings
from trackledger.persistence.catalogue import File, FileState, Library
from trackledger.persistence.library import ensure_library

if TYPE_CHECKING:
    from collections.abc import Callable
    from uuid import UUID

    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

pytestmark = pytest.mark.integration


@pytest.fixture
def library_settings(test_database_url: str) -> Callable[..., Settings]:
    """Settings against the test database, with library overrides."""

    def factory(**overrides: Any) -> Settings:
        return load_settings(_env_file=None, DATABASE_URL=test_database_url, **overrides)

    return factory


def _catalogue_file(session: Session, library_id: UUID, relative_path: str) -> File:
    """Add a present file, as a scan would."""
    record = File(
        library_id=library_id,
        relative_path=relative_path,
        normalised_path=relative_path.casefold(),
        state=FileState.PRESENT.value,
    )
    session.add(record)
    session.flush()
    return record


class TestFirstInstall:
    def test_provisions_a_library_from_configuration(
        self, migrated_engine: Engine, library_settings: Callable[..., Settings]
    ) -> None:
        """The case that was broken: an empty database must not stay empty."""
        settings = library_settings(
            TRACKLEDGER_MUSIC_DIR="/music",
            TRACKLEDGER_LIBRARY_NAME="Test library",
            TRACKLEDGER_QUARANTINE_DIR="_quarantine",
            TRACKLEDGER_SCAN_EXCLUSIONS="incoming/unsorted, @eaDir/",
        )
        with Session(migrated_engine) as session, session.begin():
            library = ensure_library(session, settings)

            assert library.name == "Test library"
            assert library.root_path == "/music"
            assert library.quarantine_path == "_quarantine"
            # Trimmed and stripped of slashes, so an operator's spacing does not
            # produce an exclusion that never matches.
            assert library.exclusions == ["incoming/unsorted", "@eaDir"]
            assert library.previous_quarantine_paths == []

    def test_is_idempotent(
        self, migrated_engine: Engine, library_settings: Callable[..., Settings]
    ) -> None:
        """Re-running the migration task must not create a second library."""
        settings = library_settings()
        with Session(migrated_engine) as session, session.begin():
            first = ensure_library(session, settings).id
        with Session(migrated_engine) as session, session.begin():
            second = ensure_library(session, settings).id
        with Session(migrated_engine) as session:
            count = len(list(session.execute(select(Library)).scalars()))

        assert first == second
        assert count == 1


class TestQuarantinePathChange:
    """CAT-11: changing the setting must not silently re-ingest anything."""

    def test_retains_the_previous_quarantine_location(
        self, migrated_engine: Engine, library_settings: Callable[..., Settings]
    ) -> None:
        with Session(migrated_engine) as session, session.begin():
            ensure_library(session, library_settings(TRACKLEDGER_QUARANTINE_DIR="_quarantine"))
        with Session(migrated_engine) as session, session.begin():
            library = ensure_library(session, library_settings(TRACKLEDGER_QUARANTINE_DIR="held"))

            assert library.quarantine_path == "held"
            assert library.previous_quarantine_paths == ["_quarantine"]

    def test_reclassifies_files_already_catalogued_under_the_new_path(
        self, migrated_engine: Engine, library_settings: Callable[..., Settings]
    ) -> None:
        """Otherwise the next scan prunes them and reports them missing.

        They are present; they are just reserved. ``missing`` would be a false
        statement about the library.
        """
        with Session(migrated_engine) as session, session.begin():
            library = ensure_library(session, library_settings())
            _catalogue_file(session, library.id, "held/one.mp3")
            _catalogue_file(session, library.id, "held")
            _catalogue_file(session, library.id, "Artist/two.mp3")

        with Session(migrated_engine) as session, session.begin():
            ensure_library(session, library_settings(TRACKLEDGER_QUARANTINE_DIR="held"))

        with Session(migrated_engine) as session:
            states = {
                record.relative_path: record.state
                for record in session.execute(select(File)).scalars()
            }

        assert states["held/one.mp3"] == FileState.QUARANTINED.value
        assert states["held"] == FileState.QUARANTINED.value
        # Untouched: reclassification is scoped to the quarantine subtree.
        assert states["Artist/two.mp3"] == FileState.PRESENT.value

    def test_underscore_in_the_quarantine_name_is_not_a_wildcard(
        self, migrated_engine: Engine, library_settings: Callable[..., Settings]
    ) -> None:
        """The default is ``_quarantine``, and ``_`` is a LIKE wildcard.

        Without escaping, switching to it would also quarantine every file under
        any seven-character directory followed by "quarantine".
        """
        with Session(migrated_engine) as session, session.begin():
            library = ensure_library(session, library_settings(TRACKLEDGER_QUARANTINE_DIR="held"))
            _catalogue_file(session, library.id, "Xquarantine/decoy.mp3")
            _catalogue_file(session, library.id, "_quarantine/real.mp3")

        with Session(migrated_engine) as session, session.begin():
            ensure_library(session, library_settings(TRACKLEDGER_QUARANTINE_DIR="_quarantine"))

        with Session(migrated_engine) as session:
            states = {
                record.relative_path: record.state
                for record in session.execute(select(File)).scalars()
            }

        assert states["_quarantine/real.mp3"] == FileState.QUARANTINED.value
        assert states["Xquarantine/decoy.mp3"] == FileState.PRESENT.value


class TestReconciliation:
    def test_updates_the_name_and_exclusions_in_place(
        self, migrated_engine: Engine, library_settings: Callable[..., Settings]
    ) -> None:
        with Session(migrated_engine) as session, session.begin():
            ensure_library(session, library_settings(TRACKLEDGER_LIBRARY_NAME="Before"))
        with Session(migrated_engine) as session, session.begin():
            library = ensure_library(
                session,
                library_settings(
                    TRACKLEDGER_LIBRARY_NAME="After",
                    TRACKLEDGER_SCAN_EXCLUSIONS="podcasts",
                ),
            )

            assert library.name == "After"
            assert library.exclusions == ["podcasts"]
            # Unchanged settings must not be disturbed.
            assert library.previous_quarantine_paths == []
