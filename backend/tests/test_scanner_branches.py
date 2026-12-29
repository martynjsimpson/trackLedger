"""The scanner's own branches, one at a time.

``Scanner`` was verified end to end against a fixture library and through the API,
and the smoke gate runs it on every release, but no test isolated the decisions it
makes: what an incremental scan skips, what a changed file turns into, when a file
may be called missing, what a cancelled scan leaves behind, and where a commit
boundary falls. Those are the properties that decide whether the catalogue can be
trusted after a scan that did not go perfectly, which on a 20,000-file library is
most of them.

Every scan here is against a throwaway directory of copies of a committed
synthetic fixture. The unreadable-directory and unreadable-file cases use ``chmod``
on that directory; they skip when the permission is not enforced (running as root).
"""

# mypy: disable-error-code="no-untyped-call"
# mutagen ships no type information; calls into it from this file are untyped.
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import sessionmaker

from trackledger.catalogue import observer as observer_module
from trackledger.catalogue import scanner as scanner_module
from trackledger.catalogue.scanner import Scanner, ScanProgress
from trackledger.catalogue.traversal import WalkEntry
from trackledger.config import load_settings
from trackledger.persistence.catalogue import (
    Asset,
    File,
    FileArtwork,
    FileKind,
    FileRevision,
    FileState,
    FileTags,
    ParseStatus,
    ScanMode,
    ScanRun,
    ScanStatus,
)
from trackledger.persistence.catalogue import (
    Library as LibraryRow,
)
from trackledger.persistence.library import ensure_library

if TYPE_CHECKING:
    from collections.abc import Callable
    from uuid import UUID

    from sqlalchemy.engine import Engine

pytestmark = pytest.mark.integration

_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "music"
_FLAC_WITH_ART = _FIXTURES / "Various" / "shared-artwork.flac"


def _sample_mp3() -> Path:
    for candidate in sorted(_FIXTURES.rglob("*.mp3")):
        if "_quarantine" not in candidate.parts and "malformed" not in candidate.name:
            return candidate
    pytest.skip("no usable fixture MP3")


class Library:
    """A throwaway library, a catalogue for it, and a way to scan it repeatedly."""

    def __init__(self, engine: Engine, url: str, root: Path, assets: Path) -> None:
        self.engine = engine
        self.root = root
        self.assets = assets
        self.factory = sessionmaker(engine)
        settings = load_settings(_env_file=None, DATABASE_URL=url, TRACKLEDGER_MUSIC_DIR=str(root))
        with self.factory() as session, session.begin():
            self.library_id: UUID = ensure_library(session, settings).id

    def add(self, name: str, source: Path | None = None) -> Path:
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source or _sample_mp3(), target)
        return target

    def scan(self, mode: ScanMode = ScanMode.INCREMENTAL, **kwargs: Any) -> Any:
        return Scanner(self.factory, assets_dir=self.assets, **kwargs).scan(
            self.library_id, mode=mode
        )

    def file(self, relative: str) -> File:
        with self.factory() as session:
            return session.execute(select(File).where(File.relative_path == relative)).scalar_one()

    def revisions(self, relative: str) -> list[FileRevision]:
        with self.factory() as session:
            file_id = session.execute(
                select(File.id).where(File.relative_path == relative)
            ).scalar_one()
            return list(
                session.execute(
                    select(FileRevision)
                    .where(FileRevision.file_id == file_id)
                    .order_by(FileRevision.observed_at)
                ).scalars()
            )

    def run(self, scan_run_id: UUID) -> ScanRun:
        with self.factory() as session:
            return session.get_one(ScanRun, scan_run_id)

    def count(self, model: Any) -> int:
        with self.factory() as session:
            return int(session.scalar(select(func.count()).select_from(model)) or 0)


@pytest.fixture
def library(migrated_engine: Engine, test_database_url: str, tmp_path: Path) -> Library:
    root = tmp_path / "library"
    root.mkdir()
    (tmp_path / "assets").mkdir()
    return Library(migrated_engine, test_database_url, root, tmp_path / "assets")


def _skip_if_still_readable(path: Path) -> None:
    """After ``chmod 000``: skip when the filesystem did not enforce it (running as root)."""
    if os.access(path, os.R_OK):
        pytest.skip("filesystem permissions are not enforced here (running as root?)")


# ---------------------------------------------------------------------------
# Incremental scans, changed files
# ---------------------------------------------------------------------------


class TestIncrementalScan:
    def test_an_unchanged_library_is_skipped_not_read_again(self, library: Library) -> None:
        for n in range(4):
            library.add(f"a{n}.mp3")
        first = library.scan()
        assert first.progress.files_added == 4

        revisions_before = library.count(FileRevision)
        second = library.scan()

        assert second.status is ScanStatus.COMPLETED
        assert second.progress.files_unchanged == 4
        assert second.progress.files_added == 0
        assert second.progress.files_updated == 0
        assert library.count(FileRevision) == revisions_before

    def test_an_unchanged_library_is_not_read_at_all(
        self, library: Library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Skipping on size and mtime is the whole point of an incremental scan."""
        library.add("a.mp3")
        library.scan()

        def forbidden(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("an unchanged file was opened")

        monkeypatch.setattr(scanner_module, "observe_file", forbidden)
        assert library.scan().progress.files_unchanged == 1

    def test_changed_bytes_make_a_new_revision_and_keep_the_old_one(self, library: Library) -> None:
        path = library.add("changing.mp3")
        library.scan()
        original = library.file("changing.mp3").current_revision_id

        with path.open("ab") as handle:
            handle.write(b"\x00" * 64)
        result = library.scan()

        assert result.progress.files_updated == 1
        assert result.progress.files_added == 0
        revisions = library.revisions("changing.mp3")
        assert len(revisions) == 2, "history is kept, not overwritten"
        current = library.file("changing.mp3").current_revision_id
        assert current != original
        assert current in {revision.id for revision in revisions}

    def test_a_touched_but_identical_file_reuses_its_revision(self, library: Library) -> None:
        """The mtime moved, the bytes did not: a re-read, but not a new revision."""
        path = library.add("touched.mp3")
        library.scan()
        before = library.file("touched.mp3").current_revision_id

        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
        result = library.scan()

        assert result.progress.files_unchanged == 1
        assert result.progress.files_updated == 0
        assert library.file("touched.mp3").current_revision_id == before
        assert len(library.revisions("touched.mp3")) == 1

    def test_a_full_scan_reads_everything_but_still_adds_nothing_new(
        self, library: Library
    ) -> None:
        library.add("a.mp3")
        library.scan()
        full = library.scan(ScanMode.FULL)
        assert full.progress.files_unchanged == 1
        assert len(library.revisions("a.mp3")) == 1

    def test_a_new_file_is_added_and_the_rest_left_alone(self, library: Library) -> None:
        library.add("old.mp3")
        library.scan()
        library.add("new.mp3")
        result = library.scan()
        assert (result.progress.files_added, result.progress.files_unchanged) == (1, 1)


# ---------------------------------------------------------------------------
# Missing files
# ---------------------------------------------------------------------------


class TestMissingFiles:
    def test_a_file_that_is_gone_is_marked_missing_and_kept(self, library: Library) -> None:
        library.add("stays.mp3")
        gone = library.add("goes.mp3")
        library.scan()

        gone.unlink()
        result = library.scan()

        assert result.status is ScanStatus.COMPLETED
        assert result.files_missing == 1
        assert library.file("goes.mp3").state == FileState.MISSING.value
        assert library.file("stays.mp3").state == FileState.PRESENT.value
        # Its history survives: "missing" is a state, not a deletion.
        assert len(library.revisions("goes.mp3")) == 1
        assert library.run(result.scan_run_id).files_missing == 1

    def test_a_missing_file_that_comes_back_is_the_same_file(self, library: Library) -> None:
        path = library.add("returns.mp3")
        library.scan()
        identity = library.file("returns.mp3").id
        path.unlink()
        library.scan()
        assert library.file("returns.mp3").state == FileState.MISSING.value

        library.add("returns.mp3")
        library.scan()

        restored = library.file("returns.mp3")
        assert restored.id == identity
        assert restored.state == FileState.PRESENT.value

    def test_an_unreadable_directory_is_not_an_absent_one(self, library: Library) -> None:
        """CAT-02: 'I could not look there' must never become 'it is not there'."""
        library.add("visible.mp3")
        library.add("hidden/inside.mp3")
        library.scan()
        locked = library.root / "hidden"

        locked.chmod(0o000)
        try:
            _skip_if_still_readable(locked)
            result = library.scan()
        finally:
            locked.chmod(0o755)

        assert result.status is ScanStatus.COMPLETED
        assert result.traversal.coverage_complete is False
        assert result.files_missing == 0
        assert library.file("hidden/inside.mp3").state == FileState.PRESENT.value
        run = library.run(result.scan_run_id)
        assert run.coverage_complete is False
        assert [entry["path"] for entry in run.inaccessible_paths] == ["hidden"]

    def test_coverage_is_restored_and_missing_detection_resumes(self, library: Library) -> None:
        library.add("hidden/inside.mp3")
        library.scan()
        locked = library.root / "hidden"
        locked.chmod(0o000)
        try:
            _skip_if_still_readable(locked)
            library.scan()
        finally:
            locked.chmod(0o755)

        (library.root / "hidden" / "inside.mp3").unlink()
        result = library.scan()
        assert result.traversal.coverage_complete is True
        assert result.files_missing == 1


# ---------------------------------------------------------------------------
# Cancellation and the commit boundary
# ---------------------------------------------------------------------------


class TestCancellation:
    def _cancel_after(
        self, files: int
    ) -> tuple[Callable[[], bool], Callable[[ScanProgress], None]]:
        stop = {"now": False}

        def on_progress(progress: ScanProgress) -> None:
            if progress.files_seen >= files:
                stop["now"] = True

        return (lambda: stop["now"]), on_progress

    def test_a_scan_cancelled_part_way_leaves_a_consistent_catalogue(
        self, library: Library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(scanner_module, "_COMMIT_EVERY", 3)
        for n in range(12):
            library.add(f"t{n:02d}.mp3")
        should_stop, on_progress = self._cancel_after(6)

        result = library.scan(should_stop=should_stop, on_progress=on_progress)

        assert result.status is ScanStatus.CANCELLED
        assert result.progress.files_seen == 6
        # What was done is whole: every catalogued file has its revision and tags.
        with library.factory() as session:
            files = session.execute(select(File)).scalars().all()
            assert len(files) == 6
            assert all(record.current_revision_id is not None for record in files)
            revisions = session.scalar(select(func.count()).select_from(FileRevision))
            tags = session.scalar(select(func.count()).select_from(FileTags))
            assert revisions == 6
            assert tags == 6
        run = library.run(result.scan_run_id)
        assert run.status == ScanStatus.CANCELLED.value
        assert run.finished_at is not None
        assert run.files_seen == 6
        assert run.coverage_complete is False

    def test_a_cancelled_scan_marks_nothing_missing(
        self, library: Library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Most of the library was simply not looked at, which is not the same as gone."""
        monkeypatch.setattr(scanner_module, "_COMMIT_EVERY", 3)
        for n in range(12):
            library.add(f"t{n:02d}.mp3")
        library.scan()

        should_stop, on_progress = self._cancel_after(4)
        result = library.scan(should_stop=should_stop, on_progress=on_progress)

        assert result.status is ScanStatus.CANCELLED
        assert result.files_missing == 0
        with library.factory() as session:
            states = set(session.execute(select(File.state)).scalars())
        assert states == {FileState.PRESENT.value}

    def test_the_next_scan_resumes_and_finishes_the_job(
        self, library: Library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(scanner_module, "_COMMIT_EVERY", 3)
        for n in range(12):
            library.add(f"t{n:02d}.mp3")
        should_stop, on_progress = self._cancel_after(6)
        library.scan(should_stop=should_stop, on_progress=on_progress)

        resumed = library.scan()

        assert resumed.status is ScanStatus.COMPLETED
        assert resumed.progress.files_unchanged == 6, "what was done is not redone"
        assert resumed.progress.files_added == 6
        assert library.count(File) == 12

    def test_a_scan_stopped_before_it_starts_catalogues_nothing(self, library: Library) -> None:
        library.add("a.mp3")
        result = library.scan(should_stop=lambda: True)
        assert result.status is ScanStatus.CANCELLED
        assert library.count(File) == 0


class TestPromotionIsInterrupted:
    """A scan cancelled part-way through promoting leaves the rest to the next one."""

    def test_the_remainder_is_promoted_by_the_next_scan_and_then_it_converges(
        self, library: Library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(scanner_module, "_COMMIT_EVERY", 3)
        for n in range(12):
            library.add(f"t{n:02d}.mp3")
        library.scan()
        # What a release that read these files differently would have left behind.
        with library.factory() as session, session.begin():
            session.execute(update(FileRevision).values(observer_version="older-reader"))

        stop = {"now": False}

        def on_progress(progress: ScanProgress) -> None:
            if progress.files_seen >= 6:
                stop["now"] = True

        cancelled = library.scan(should_stop=lambda: stop["now"], on_progress=on_progress)
        assert cancelled.status is ScanStatus.CANCELLED
        assert cancelled.progress.files_promoted == 6
        with library.factory() as session:
            outdated = session.scalar(
                select(func.count())
                .select_from(FileRevision)
                .where(FileRevision.observer_version == "older-reader")
            )
        assert outdated == 6, "the files not reached are still waiting, not half-done"

        resumed = library.scan()
        assert resumed.status is ScanStatus.COMPLETED
        assert resumed.progress.files_promoted == 6, "only what was left"
        assert resumed.progress.files_unchanged == 6, "what was done is not done twice"

        settled = library.scan()
        assert settled.progress.files_promoted == 0
        assert settled.progress.files_unchanged == 12


class TestCommitBoundary:
    @pytest.mark.parametrize(
        ("files", "batch", "expected_reports"), [(10, 5, 2), (12, 5, 2), (4, 5, 0)]
    )
    def test_progress_is_reported_at_each_boundary_and_nothing_is_lost_after_the_last(
        self,
        library: Library,
        monkeypatch: pytest.MonkeyPatch,
        files: int,
        batch: int,
        expected_reports: int,
    ) -> None:
        monkeypatch.setattr(scanner_module, "_COMMIT_EVERY", batch)
        for n in range(files):
            library.add(f"t{n:02d}.mp3")
        seen: list[int] = []

        result = library.scan(on_progress=lambda progress: seen.append(progress.files_seen))

        assert len(seen) == expected_reports
        assert seen == [batch * (index + 1) for index in range(expected_reports)]
        # The remainder after the last boundary is committed too.
        assert library.count(File) == files
        assert result.progress.files_seen == files

    def test_a_failure_late_in_the_scan_costs_one_file_not_the_committed_batches(
        self, library: Library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Before 0.2.3 one failure discarded the whole uncommitted batch, and more."""
        monkeypatch.setattr(scanner_module, "_COMMIT_EVERY", 4)
        for n in range(10):
            library.add(f"t{n:02d}.mp3")

        calls = {"n": 0}
        real = Scanner._record_audio

        def explode_late(self: Scanner, *args: Any, **kwargs: Any) -> None:
            calls["n"] += 1
            if calls["n"] == 9:
                raise RuntimeError("the ninth file is the one that breaks")
            real(self, *args, **kwargs)

        monkeypatch.setattr(Scanner, "_record_audio", explode_late)
        result = library.scan()

        assert result.progress.files_failed == 1
        assert library.count(File) == 9


# ---------------------------------------------------------------------------
# One bad file
# ---------------------------------------------------------------------------


class TestPerFileIsolation:
    def _fail_artwork_on(self, monkeypatch: pytest.MonkeyPatch, which: set[int]) -> None:
        """Fail *after* tags and the revision were written, so a leak would show."""
        calls = {"n": 0}

        def fail(*_args: object, **_kwargs: object) -> None:
            calls["n"] += 1
            if calls["n"] in which:
                raise RuntimeError(f"artwork write {calls['n']} failed")

        monkeypatch.setattr(Scanner, "_write_artwork", fail)

    def test_a_failure_part_way_through_a_file_leaves_nothing_of_it_behind(
        self, library: Library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for n in range(5):
            library.add(f"t{n}.mp3")
        self._fail_artwork_on(monkeypatch, {3})

        result = library.scan()

        assert result.status is ScanStatus.COMPLETED
        assert result.progress.files_failed == 1
        # Not only is the file absent: the revision and tag rows written before the
        # failure are gone too. Five files, one failed, four of everything.
        assert library.count(File) == 4
        assert library.count(FileRevision) == 4
        assert library.count(FileTags) == 4
        with library.factory() as session:
            orphans = session.scalar(
                select(func.count())
                .select_from(FileRevision)
                .where(FileRevision.file_id.not_in(select(File.id)))
            )
        assert orphans == 0

    def test_the_failure_is_reported_where_the_owner_can_read_it(
        self, library: Library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for n in range(3):
            library.add(f"t{n}.mp3")
        self._fail_artwork_on(monkeypatch, {2})

        result = library.scan()

        run = library.run(result.scan_run_id)
        assert run.errors == 1
        assert run.error is not None
        assert "RuntimeError: artwork write 2 failed" in run.error
        assert run.files_seen == 3

    def test_only_the_first_five_messages_are_kept_but_every_failure_is_counted(
        self, library: Library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A library of thousands of bad files reports five, and the true count."""
        for n in range(8):
            library.add(f"t{n}.mp3")
        self._fail_artwork_on(monkeypatch, set(range(1, 9)))

        result = library.scan()

        run = library.run(result.scan_run_id)
        assert run.errors == 8
        assert run.files_failed == 8
        assert run.error is not None
        messages = run.error.split("; ")
        assert len(messages) == 5
        assert all("RuntimeError" in message for message in messages)
        assert len(result.errors) == 8, "the in-memory list is complete"

    def test_an_unreadable_file_is_recorded_as_unreadable_not_dropped(
        self, library: Library
    ) -> None:
        library.add("fine.mp3")
        locked = library.add("locked.mp3")
        locked.chmod(0o000)
        try:
            _skip_if_still_readable(locked)
            result = library.scan()
        finally:
            locked.chmod(0o644)

        assert result.status is ScanStatus.COMPLETED
        assert result.progress.files_failed == 1
        recorded = library.file("locked.mp3")
        assert recorded.state == FileState.PRESENT.value
        (revision,) = library.revisions("locked.mp3")
        assert revision.parse_status == ParseStatus.UNREADABLE.value
        assert revision.parse_error
        assert library.file("fine.mp3").state == FileState.PRESENT.value

    def test_a_file_that_changes_during_the_read_is_counted_and_retried_next_time(
        self, library: Library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        library.add("moving.mp3")

        from trackledger.catalogue.observer import FileChangedDuringReadError

        real = observer_module.observe_file
        calls = {"n": 0}

        def changes_once(*args: Any, **kwargs: Any) -> Any:
            calls["n"] += 1
            if calls["n"] == 1:
                raise FileChangedDuringReadError("moving.mp3 changed while being read")
            return real(*args, **kwargs)

        monkeypatch.setattr(scanner_module, "observe_file", changes_once)

        first = library.scan()
        assert first.progress.files_failed == 1
        assert first.errors == [], "not an error: the file will be picked up next scan"

        second = library.scan()
        assert second.progress.files_added == 1
        assert library.file("moving.mp3").current_revision_id is not None


# ---------------------------------------------------------------------------
# Filenames and text
# ---------------------------------------------------------------------------


class TestAwkwardFilenames:
    def test_a_name_with_undecodable_bytes_is_catalogued_under_a_storable_name(
        self, library: Library, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """What the walk hands over for a filename that is not valid UTF-8.

        ``os.fsdecode`` turns the byte 0xE9 into the lone surrogate U+DCE9, which
        PostgreSQL cannot store. Built here by substituting the walk, because the
        filesystem the development machine uses (APFS) will not create such a file;
        the next test makes the real thing where the filesystem allows it.
        """
        source = library.add("real.mp3")
        stat = source.stat()
        awkward = os.fsdecode(b"caf\xe9.mp3")
        assert "\udce9" in awkward

        def walk(*_args: object, **_kwargs: object) -> Any:
            yield WalkEntry(
                absolute_path=source,
                relative_path=awkward,
                size_bytes=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
                inode=stat.st_ino,
                is_audio=True,
                is_ancillary=False,
                kind=FileKind.AUDIO_SUPPORTED,
            )

        monkeypatch.setattr(scanner_module, "walk_library", walk)
        result = library.scan(ScanMode.FULL)

        assert result.status is ScanStatus.COMPLETED
        assert result.progress.files_failed == 0
        with library.factory() as session:
            (record,) = session.execute(select(File)).scalars().all()
        record.relative_path.encode("utf-8")  # must not raise
        assert record.relative_path.startswith("caf")
        assert record.relative_path.endswith(".mp3")

    def test_a_real_file_with_invalid_utf8_in_its_name(self, library: Library) -> None:
        """Needs a Linux filesystem: macOS refuses to create the file at all."""
        raw = os.fsencode(library.root) + b"/caf\xe9.mp3"
        try:
            with open(raw, "wb") as handle:  # noqa: PTH123 - raw bytes path
                handle.write(_sample_mp3().read_bytes())
        except OSError as exc:
            pytest.skip(f"this filesystem will not create a non-UTF-8 name ({exc.strerror})")

        result = library.scan()

        assert result.status is ScanStatus.COMPLETED
        assert result.progress.files_failed == 0
        assert library.count(File) == 1


class TestArtworkDescriptions:
    def test_a_description_longer_than_its_column_is_fitted_not_fatal(
        self, library: Library
    ) -> None:
        if not _FLAC_WITH_ART.exists():
            pytest.skip("artwork fixture absent")
        from mutagen.flac import FLAC

        path = library.add("long-description.flac", _FLAC_WITH_ART)
        audio = FLAC(path)
        pictures = list(audio.pictures)
        assert pictures, "the fixture is expected to carry a picture"
        audio.clear_pictures()
        pictures[0].desc = "d" * 900
        audio.add_picture(pictures[0])
        audio.save()

        result = library.scan()

        assert result.status is ScanStatus.COMPLETED
        assert result.progress.files_failed == 0
        with library.factory() as session:
            artwork = session.execute(select(FileArtwork)).scalars().all()
            assert len(artwork) == 1
            description = artwork[0].description
            assert description is not None
            assert 0 < len(description) <= 512
            assert description.startswith("ddd")
            assert session.scalar(select(func.count()).select_from(Asset)) == 1


# ---------------------------------------------------------------------------
# The scan job's own wiring: scanner progress becomes the job's progress line
# ---------------------------------------------------------------------------


class _Context:
    """The narrow JobContext a handler is given, recording what it reports."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.checkpoints: list[dict[str, Any]] = []

    def checkpoint(
        self, *, current: int | None = None, total: int | None = None, stage: str | None = None
    ) -> None:
        self.checkpoints.append({"current": current, "total": total, "stage": stage})

    def should_stop(self) -> bool:
        return False


class TestScanJobReportsItsProgress:
    def test_the_stage_a_job_carries_is_the_wording_the_owner_reads(
        self,
        library: Library,
        test_database_url: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from trackledger.jobs.scan_handler import make_scan_handler

        monkeypatch.setattr(scanner_module, "_COMMIT_EVERY", 2)
        for n in range(5):
            library.add(f"t{n}.mp3")
        settings = load_settings(
            _env_file=None,
            DATABASE_URL=test_database_url,
            TRACKLEDGER_MUSIC_DIR=str(library.root),
            TRACKLEDGER_ASSETS_DIR=str(library.assets),
        )
        handler = make_scan_handler(settings, library.factory)
        context = _Context({"library_id": str(library.library_id), "mode": "incremental"})

        result = handler(context)

        assert len(context.checkpoints) >= 2, "a scan that reports nothing looks hung"
        for checkpoint in context.checkpoints:
            assert checkpoint["current"] is not None
            assert str(checkpoint["stage"]).startswith(f"{checkpoint['current']:,} files")
        # Every file so far was new, so the line says so with the same number,
        # and the job's own result then accounts for the whole library.
        for checkpoint in context.checkpoints:
            current = checkpoint["current"]
            assert checkpoint["stage"] == f"{current:,} files \u00b7 {current:,} new"
        assert result["files_added"] == result["files_seen"] == 5

    def test_the_library_is_released_for_the_next_operation_afterwards(
        self, library: Library, test_database_url: str
    ) -> None:
        from trackledger.jobs.scan_handler import make_scan_handler

        library.add("a.mp3")
        settings = load_settings(
            _env_file=None,
            DATABASE_URL=test_database_url,
            TRACKLEDGER_MUSIC_DIR=str(library.root),
            TRACKLEDGER_ASSETS_DIR=str(library.assets),
        )
        handler = make_scan_handler(settings, library.factory)
        payload = {"library_id": str(library.library_id), "mode": "incremental"}
        handler(_Context(payload))
        handler(_Context(payload))  # would raise if the first run still held the reservation


# ---------------------------------------------------------------------------
# The mount the catalogue was read from
# ---------------------------------------------------------------------------


def test_only_a_complete_full_scan_accepts_a_different_mount(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: list[str] = []
    monkeypatch.setattr(scanner_module, "identity_of", lambda _root: observed.pop(0))

    def recorded(mode: ScanMode, start: str, end: str | None = None) -> str | None:
        observed[:] = [start, end or start]
        library.scan(mode)
        with library.factory() as session:
            return session.get_one(LibraryRow, library.library_id).mount_identity

    library.add("a.mp3")
    assert recorded(ScanMode.INCREMENTAL, "1:ext4") == "1:ext4"
    assert recorded(ScanMode.INCREMENTAL, "2:ext4") == "1:ext4"
    assert recorded(ScanMode.FULL, "2:ext4", "3:ext4") == "1:ext4"
    locked = library.root / "locked"
    locked.mkdir()
    locked.chmod(0o000)
    try:
        _skip_if_still_readable(locked)
        assert recorded(ScanMode.FULL, "2:ext4") == "1:ext4"
    finally:
        locked.chmod(0o755)
    assert recorded(ScanMode.FULL, "2:ext4") == "2:ext4"
