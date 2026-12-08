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
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from trackledger.config import load_settings
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import File, FileState, Library
from trackledger.persistence.library import ensure_library, resolve_library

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


class _RecordingLogger:
    """Stands in for the module logger, which is cached and so bypasses capture_logs."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict[str, Any]]] = []

    def _record(self, level: str, event: str, **fields: Any) -> None:
        self.events.append((level, event, fields))

    def info(self, event: str, **fields: Any) -> None:
        self._record("info", event, **fields)

    def warning(self, event: str, **fields: Any) -> None:
        self._record("warning", event, **fields)


class TestMountPointChange:
    @pytest.fixture
    def recorder(self, monkeypatch: pytest.MonkeyPatch) -> _RecordingLogger:
        recorder = _RecordingLogger()
        monkeypatch.setattr("trackledger.persistence.library._logger", recorder)
        return recorder

    def test_a_changed_music_directory_is_updated_and_warned_about(
        self,
        migrated_engine: Engine,
        library_settings: Callable[..., Settings],
        recorder: _RecordingLogger,
    ) -> None:
        """A moved mount invalidates every catalogued relative path, so it must be loud."""
        with Session(migrated_engine) as session, session.begin():
            library_id = ensure_library(
                session, library_settings(TRACKLEDGER_MUSIC_DIR="/music")
            ).id
        recorder.events.clear()
        with Session(migrated_engine) as session, session.begin():
            library = ensure_library(session, library_settings(TRACKLEDGER_MUSIC_DIR="/elsewhere"))
            assert library.id == library_id
            assert library.root_path == "/elsewhere"

        warnings = [e for e in recorder.events if e[1] == "library_root_changed"]
        assert len(warnings) == 1
        level, _, fields = warnings[0]
        assert level == "warning"
        assert fields["previous"] == "/music"
        assert fields["current"] == "/elsewhere"

    def test_an_unchanged_music_directory_says_nothing(
        self,
        migrated_engine: Engine,
        library_settings: Callable[..., Settings],
        recorder: _RecordingLogger,
    ) -> None:
        with Session(migrated_engine) as session, session.begin():
            ensure_library(session, library_settings(TRACKLEDGER_MUSIC_DIR="/music"))
        recorder.events.clear()
        with Session(migrated_engine) as session, session.begin():
            ensure_library(session, library_settings(TRACKLEDGER_MUSIC_DIR="/music"))
        assert not [e for e in recorder.events if e[1] == "library_root_changed"]


class TestResolutionIsDeterministic:
    """One deployment must not disagree with itself about which library it has.

    This is the defect that failed the v0.3.0 release gate. Six call sites each
    ran ``SELECT ... LIMIT 1`` with no ``ORDER BY``, which has no defined result
    once a second row exists: PostgreSQL may return either. An ordinary
    ``UPDATE`` is enough to change which one, because the rewritten tuple moves
    in the heap and a sequential scan reaches a different row first.

    Release 0.3 made that reachable by writing ``library.mount_identity`` for
    the first time. The observed consequence was a deployment holding 45
    catalogued files and 134 pieces of evidence reporting an empty catalogue and
    no duplicate groups — zeros presented as a clean result, which is the one
    thing this project's duplicate review must never do.
    """

    def test_resolves_the_oldest_library_and_keeps_doing_so_after_an_update(
        self, db_session: Session, library_settings: Callable[..., Settings]
    ) -> None:
        settings = library_settings()
        provisioned = ensure_library(db_session, settings)
        # Its own transaction, as the migration task does it. PostgreSQL's
        # now() is the transaction timestamp, so a row added in the same
        # transaction would share created_at and be separated only by id.
        db_session.commit()

        second = Library(
            name="Inserted by hand",
            root_path=str(settings.music_dir),
            quarantine_path="_quarantine",
            previous_quarantine_paths=[],
            exclusions=[],
        )
        db_session.add(second)
        db_session.commit()

        assert resolve_library(db_session) is not None
        first_answer = resolve_library(db_session)
        assert first_answer is not None
        assert first_answer.id == provisioned.id

        # An UPDATE large enough to relocate the row in the heap. Growing a
        # jsonb column and shrinking it again is exactly the shape of the
        # mount_identity write that exposed this, and it is what moved the
        # tuple when this was reproduced against a running stack.
        db_session.execute(
            update(Library)
            .where(Library.id == provisioned.id)
            .values(exclusions=[f"pad-{n}" for n in range(400)])
        )
        db_session.commit()
        db_session.execute(
            update(Library).where(Library.id == provisioned.id).values(exclusions=[])
        )
        db_session.commit()
        db_session.expire_all()

        after = resolve_library(db_session)
        assert after is not None, "the library disappeared after an ordinary update"
        assert after.id == provisioned.id, (
            "resolution moved to a different library after an UPDATE; every "
            "endpoint would then report on a different library than the scan "
            "and the analysis wrote to"
        )

    def test_rows_sharing_a_created_at_still_resolve_to_one_answer(
        self, db_session: Session, library_settings: Callable[..., Settings]
    ) -> None:
        """``created_at`` alone is not a total order, so ``id`` breaks the tie."""
        settings = library_settings()
        shared = utc_now()
        rows = [
            Library(
                name=f"Library {n}",
                root_path=str(settings.music_dir),
                quarantine_path="_quarantine",
                previous_quarantine_paths=[],
                exclusions=[],
                created_at=shared,
                updated_at=shared,
            )
            for n in range(3)
        ]
        db_session.add_all(rows)
        db_session.commit()

        expected = min((row.id for row in rows), key=str)
        answers = {resolve_library(db_session).id for _ in range(5)}  # type: ignore[union-attr]
        assert answers == {expected}
