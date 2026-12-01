"""Upgrading to 0.2.5 must find the FLAC and M4A files already in the catalogue.

This is the one requirement in the release that could fail silently and stay
failed. The owner holds 1,702 FLAC and M4A files inventoried as unsupported by
release 0.2. Their size and mtime will never change, so an incremental scan that
trusted mtime alone would skip them for ever, the dashboard would keep reporting
them as unsupported, and nothing would look broken.

The tests below reproduce the upgrade by its real mechanism: scan a library with
the format registry restricted to MP3, exactly as 0.2.4 behaved, then restore it
and scan again. What must hold afterwards is that the FLAC and M4A files are
parsed, that their file IDs and history survived, and that the 43,502 MP3s were
*not* re-read — because re-reading them means a full rehash of the owner's
library on a NAS to learn nothing.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from trackledger.catalogue import formats, traversal
from trackledger.catalogue.scanner import Scanner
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
)
from trackledger.persistence.library import ensure_library

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.engine import Engine

pytestmark = pytest.mark.integration

_MUSIC = Path(__file__).resolve().parents[2] / "fixtures" / "music"


def _source(relative: str) -> Path:
    path = _MUSIC / relative
    if not path.exists():
        pytest.skip(f"fixture absent: {relative}")
    return path


@pytest.fixture
def library_root(tmp_path: Path) -> Path:
    """A mixed library: supported, unsupported audio, and ancillary files."""
    root = tmp_path / "library"
    root.mkdir()

    copies = {
        "track.mp3": "Synthetic Artist/Tone Album/01 - First Tone.mp3",
        "lossless.flac": "Synthetic Artist/Lossless Album/01 - Lossless Tone.flac",
        "UPPER.FLAC": "Synthetic Artist/Lossless Album/03 - Upper Case.FLAC",
        "lossy.m4a": "Synthetic Artist/MP4 Album/01 - Lossy Tone.m4a",
        "applelossless.m4a": "Synthetic Artist/MP4 Album/02 - Apple Lossless.m4a",
        "shared.flac": "Various/shared-artwork.flac",
        "shared.mp3": "Various/shared-artwork.mp3",
        "liar.flac": "Various/not-really-a-flac.flac",
        "master.wav": "tone-440hz.wav",
        "notes.txt": "notes.txt",
    }
    for name, relative in copies.items():
        shutil.copy(_source(relative), root / name)
    return root


@pytest.fixture
def scan(
    migrated_engine: Engine, test_database_url: str, tmp_path: Path, library_root: Path
) -> Callable[..., Any]:
    """Scan ``library_root``, reusing the same library row across calls.

    Reusing the row is the point: a promotion is only observable across two
    scans of the same catalogue.
    """
    factory = sessionmaker(migrated_engine)
    settings = load_settings(
        _env_file=None,
        DATABASE_URL=test_database_url,
        TRACKLEDGER_MUSIC_DIR=str(library_root),
    )
    with factory() as session, session.begin():
        library_id = ensure_library(session, settings).id

    def run(mode: ScanMode = ScanMode.INCREMENTAL) -> Any:
        scanner = Scanner(factory, assets_dir=tmp_path / "assets")
        return scanner.scan(library_id, mode=mode)

    return run


class _Release024:
    """Restricts the format registry to MP3, and puts it back.

    Patched rather than simulated by hand, so what the first scan writes is
    genuinely what 0.2.4 would have written: FLAC and M4A reach the scanner as
    non-audio and are recorded with no revision at all. ``upgrade()`` then
    restores the real registry, which is the event under test.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._monkeypatch = monkeypatch

    def apply(self) -> None:
        mp3_only = {".mp3": formats.SUPPORTED_FORMATS[".mp3"]}
        self._monkeypatch.setattr(formats, "SUPPORTED_FORMATS", mp3_only)
        self._monkeypatch.setattr(formats, "SUPPORTED_SUFFIXES", frozenset(mp3_only))
        self._monkeypatch.setattr(traversal, "SUPPORTED_SUFFIXES", frozenset(mp3_only))

    def upgrade(self) -> None:
        self._monkeypatch.undo()


@pytest.fixture
def as_release_0_2_4(monkeypatch: pytest.MonkeyPatch) -> _Release024:
    return _Release024(monkeypatch)


def _revision(session: Session, revision_id: Any) -> FileRevision:
    """The revision, asserted to exist.

    ``Session.get`` is typed as optional, and every call here follows an
    assertion that the file has a current revision — so the absence is a test
    failure rather than a case to handle.
    """
    revision = session.get(FileRevision, revision_id)
    assert revision is not None
    return revision


def _tags(session: Session, revision_id: Any) -> FileTags:
    row = session.get(FileTags, revision_id)
    assert row is not None
    return row


def _files(engine: Engine) -> dict[str, File]:
    with Session(engine) as session:
        return {record.relative_path: record for record in session.query(File).all()}


class TestTheUpgradeFindsThem:
    """The requirement that could have failed silently."""

    def test_release_0_2_4_recorded_them_as_unsupported(
        self, scan: Callable[..., Any], as_release_0_2_4: _Release024, migrated_engine: Engine
    ) -> None:
        """Establishes the starting state rather than assuming it."""
        as_release_0_2_4.apply()
        scan()

        records = _files(migrated_engine)
        for name in ("lossless.flac", "lossy.m4a", "applelossless.m4a", "UPPER.FLAC"):
            assert records[name].state == FileState.UNSUPPORTED.value, name
            # No revision, so nothing about them was ever read.
            assert records[name].current_revision_id is None, name

    def test_the_next_incremental_scan_promotes_them(
        self, scan: Callable[..., Any], as_release_0_2_4: _Release024, migrated_engine: Engine
    ) -> None:
        """The whole release in one assertion: unchanged files, newly read."""
        as_release_0_2_4.apply()
        scan()
        before = {path: record.id for path, record in _files(migrated_engine).items()}
        first_seen = {
            path: record.first_seen_at for path, record in _files(migrated_engine).items()
        }

        # The upgrade itself: the registry now knows FLAC and M4A.
        as_release_0_2_4.upgrade()
        result = scan(ScanMode.INCREMENTAL)

        records = _files(migrated_engine)
        for name in ("lossless.flac", "lossy.m4a", "applelossless.m4a", "UPPER.FLAC"):
            assert records[name].state == FileState.PRESENT.value, name
            assert records[name].current_revision_id is not None, name
            # The file did not move, so its identity and history must survive.
            assert records[name].id == before[name], name
            assert records[name].first_seen_at == first_seen[name], name

        # Six files, not four: every non-MP3 supported extension in the
        # fixture. The four above, plus shared.flac and liar.flac — and
        # liar.flac counts, because being promoted means being *read*, and what
        # reading it established is that it is malformed.
        assert result.progress.files_promoted == 6

    def test_a_promotion_is_not_reported_as_a_new_file(
        self, scan: Callable[..., Any], as_release_0_2_4: _Release024
    ) -> None:
        """Counted apart from files_added, because nothing appeared and no
        bytes changed. Only what this application can read about them did."""
        as_release_0_2_4.apply()
        scan()
        as_release_0_2_4.upgrade()
        result = scan()

        assert result.progress.files_promoted == 6
        assert result.progress.files_added == 0
        assert result.progress.files_updated == 0
        # The two MP3s were already parsed and are untouched.
        assert result.progress.files_unchanged == 2

    def test_existing_mp3_observations_are_not_re_read(
        self, scan: Callable[..., Any], as_release_0_2_4: _Release024, migrated_engine: Engine
    ) -> None:
        """The reason reader versions are per format.

        A single global version would have invalidated all 43,502 of the owner's
        MP3 observations and forced a full rehash of the library.
        """
        as_release_0_2_4.apply()
        scan()
        with Session(migrated_engine) as session:
            record = session.execute(
                select(File).where(File.relative_path == "track.mp3")
            ).scalar_one()
            original_revision = record.current_revision_id
            original_observed = _revision(session, original_revision).observed_at

        as_release_0_2_4.upgrade()
        scan()

        with Session(migrated_engine) as session:
            record = session.execute(
                select(File).where(File.relative_path == "track.mp3")
            ).scalar_one()
            assert record.current_revision_id == original_revision
            assert _revision(session, original_revision).observed_at == original_observed
            # And no second revision was written for it.
            assert (
                session.execute(
                    select(func.count())
                    .select_from(FileRevision)
                    .where(FileRevision.file_id == record.id)
                ).scalar_one()
                == 1
            )

    def test_the_promoted_files_carry_real_codec_detail(
        self, scan: Callable[..., Any], as_release_0_2_4: _Release024, migrated_engine: Engine
    ) -> None:
        as_release_0_2_4.apply()
        scan()
        as_release_0_2_4.upgrade()
        scan()

        with Session(migrated_engine) as session:
            detail = {}
            for record in session.query(File).all():
                if record.current_revision_id is None:
                    continue
                revision = _revision(session, record.current_revision_id)
                detail[record.relative_path] = (revision.container, revision.audio_codec)

        assert detail["lossless.flac"] == ("flac", "flac")
        assert detail["lossy.m4a"] == ("mp4", "aac")
        # Same container, opposite codec. The distinction this release exists for.
        assert detail["applelossless.m4a"] == ("mp4", "alac")
        assert detail["track.mp3"] == ("mp3", "mp3")


class TestReaderVersionInvalidation:
    """The general mechanism, which every later parser improvement will use."""

    def test_an_outdated_reader_version_forces_a_re_read(
        self, scan: Callable[..., Any], migrated_engine: Engine
    ) -> None:
        """Size and mtime say the bytes are the same. They say nothing about
        whether this release would read them the same way."""
        scan(ScanMode.FULL)

        with Session(migrated_engine) as session, session.begin():
            record = session.execute(
                select(File).where(File.relative_path == "lossless.flac")
            ).scalar_one()
            _revision(session, record.current_revision_id).observer_version = "0.2.4-older"

        result = scan(ScanMode.INCREMENTAL)

        assert result.progress.files_promoted == 1
        with Session(migrated_engine) as session:
            record = session.execute(
                select(File).where(File.relative_path == "lossless.flac")
            ).scalar_one()
            revision = _revision(session, record.current_revision_id)
            # The stale version is gone, and the re-read produced real detail.
            assert revision.observer_version == "0.2.5"
            assert revision.container == "flac"
            # The same bytes are still one observation, not two: ADR-0014.
            assert (
                session.execute(
                    select(func.count())
                    .select_from(FileRevision)
                    .where(FileRevision.file_id == record.id)
                ).scalar_one()
                == 1
            )

    def test_a_refreshed_revision_converges(
        self, scan: Callable[..., Any], migrated_engine: Engine
    ) -> None:
        """Leaving the stale version in place would re-read the file on every
        scan for ever, because the condition that triggered it never clears."""
        scan(ScanMode.FULL)
        with Session(migrated_engine) as session, session.begin():
            record = session.execute(
                select(File).where(File.relative_path == "lossless.flac")
            ).scalar_one()
            _revision(session, record.current_revision_id).observer_version = "ancient"

        assert scan(ScanMode.INCREMENTAL).progress.files_promoted == 1
        # Second time round there is nothing left to redo.
        assert scan(ScanMode.INCREMENTAL).progress.files_promoted == 0

    def test_a_refresh_replaces_rather_than_merges_tags(
        self, scan: Callable[..., Any], migrated_engine: Engine
    ) -> None:
        """A field the old reader misread must not survive beside its
        replacement, so the derived rows are replaced rather than merged."""
        scan(ScanMode.FULL)
        with Session(migrated_engine) as session, session.begin():
            record = session.execute(
                select(File).where(File.relative_path == "lossless.flac")
            ).scalar_one()
            revision = _revision(session, record.current_revision_id)
            revision.observer_version = "ancient"
            _tags(session, revision.id).artist = "Wrongly Read Artist"

        scan(ScanMode.INCREMENTAL)

        with Session(migrated_engine) as session:
            record = session.execute(
                select(File).where(File.relative_path == "lossless.flac")
            ).scalar_one()
            rows = (
                session.execute(
                    select(FileTags).where(FileTags.revision_id == record.current_revision_id)
                )
                .scalars()
                .all()
            )
            assert len(rows) == 1
            assert rows[0].artist == "Synthetic Artist; Guest Collaborator"

    def test_a_current_reader_version_is_left_alone(self, scan: Callable[..., Any]) -> None:
        scan(ScanMode.FULL)
        result = scan(ScanMode.INCREMENTAL)
        # Every supported file matched on size, mtime and reader version.
        assert result.progress.files_updated == 0
        assert result.progress.files_promoted == 0


class TestIdempotence:
    """An unchanged rescan must converge, with no duplicate rows or assets."""

    def test_repeated_scans_add_no_revisions(
        self, scan: Callable[..., Any], migrated_engine: Engine
    ) -> None:
        scan(ScanMode.FULL)
        with Session(migrated_engine) as session:
            first = session.execute(select(func.count()).select_from(FileRevision)).scalar_one()

        scan(ScanMode.INCREMENTAL)
        scan(ScanMode.FULL)

        with Session(migrated_engine) as session:
            assert (
                session.execute(select(func.count()).select_from(FileRevision)).scalar_one()
                == first
            )

    def test_repeated_scans_add_no_assets(
        self, scan: Callable[..., Any], migrated_engine: Engine
    ) -> None:
        scan(ScanMode.FULL)
        with Session(migrated_engine) as session:
            first = session.execute(select(func.count()).select_from(Asset)).scalar_one()
            links = session.execute(select(func.count()).select_from(FileArtwork)).scalar_one()

        scan(ScanMode.FULL)

        with Session(migrated_engine) as session:
            assert session.execute(select(func.count()).select_from(Asset)).scalar_one() == first
            assert (
                session.execute(select(func.count()).select_from(FileArtwork)).scalar_one() == links
            )

    def test_a_full_scan_still_recalculates_hashes(self, scan: Callable[..., Any]) -> None:
        """Incremental trusts mtime; full verification must not."""
        scan(ScanMode.FULL)
        result = scan(ScanMode.FULL)
        # Every file was re-read and found identical, rather than skipped on mtime.
        assert result.progress.files_unchanged > 0
        assert result.progress.files_added == 0


class TestMixedInventory:
    """Everything the traversal found, with an outcome for each."""

    def test_every_file_is_accounted_for(
        self, scan: Callable[..., Any], migrated_engine: Engine
    ) -> None:
        result = scan(ScanMode.FULL)
        assert result.progress.files_seen == 10
        assert len(_files(migrated_engine)) == 10

    def test_the_outcome_breakdown_reconciles(self, scan: Callable[..., Any]) -> None:
        """Before 0.2.5 an unsupported file incremented files_seen alone, so the
        owner's 50,140-seen scan reported 43,464 added and 38 unchanged and
        looked as though 6,638 files had gone missing. Nothing was lost; the
        breakdown had nowhere to put them."""
        progress = scan(ScanMode.FULL).progress
        accounted = (
            progress.files_added
            + progress.files_updated
            + progress.files_unchanged
            + progress.files_unsupported
            + progress.files_promoted
            + progress.files_failed
        )
        assert accounted == progress.files_seen

    def test_file_kinds_distinguish_unsupported_audio_from_ancillary(
        self, scan: Callable[..., Any], migrated_engine: Engine
    ) -> None:
        """A WAV master and a text file were both simply "unsupported" before."""
        scan(ScanMode.FULL)
        records = _files(migrated_engine)
        assert records["master.wav"].kind == FileKind.AUDIO_UNSUPPORTED.value
        assert records["notes.txt"].kind == FileKind.ANCILLARY.value
        assert records["track.mp3"].kind == FileKind.AUDIO_SUPPORTED.value

    def test_a_misleading_extension_is_recorded_as_an_error(
        self, scan: Callable[..., Any], migrated_engine: Engine
    ) -> None:
        """It claims to be FLAC, so it is classified as supported audio and
        then recorded as malformed. Never a trusted parse."""
        scan(ScanMode.FULL)
        records = _files(migrated_engine)
        liar = records["liar.flac"]
        assert liar.kind == FileKind.AUDIO_SUPPORTED.value
        with Session(migrated_engine) as session:
            revision = _revision(session, liar.current_revision_id)
            assert revision.parse_status == ParseStatus.MALFORMED.value
            assert revision.container is None
            assert revision.sha256 != "0" * 64

    def test_identical_artwork_across_formats_is_stored_once(
        self, scan: Callable[..., Any], migrated_engine: Engine
    ) -> None:
        """shared.mp3 and shared.flac carry byte-identical covers through two
        different native structures. Content addressing is what makes one row
        serve both."""
        scan(ScanMode.FULL)

        with Session(migrated_engine) as session:
            shared = (
                session.execute(
                    select(FileArtwork)
                    .join(FileRevision, FileRevision.id == FileArtwork.revision_id)
                    .join(File, File.id == FileRevision.file_id)
                    .where(File.relative_path.in_(["shared.mp3", "shared.flac"]))
                )
                .scalars()
                .all()
            )

            assert len(shared) == 2
            assert len({link.asset_sha256 for link in shared}) == 1
            # The provenance of each is still distinguishable.
            assert {link.source for link in shared} == {"id3-apic", "flac-picture"}

    def test_mp4_covers_record_no_picture_type(
        self, scan: Callable[..., Any], migrated_engine: Engine
    ) -> None:
        scan(ScanMode.FULL)
        with Session(migrated_engine) as session:
            links = (
                session.execute(
                    select(FileArtwork)
                    .join(FileRevision, FileRevision.id == FileArtwork.revision_id)
                    .join(File, File.id == FileRevision.file_id)
                    .where(File.relative_path == "lossy.m4a")
                )
                .scalars()
                .all()
            )

        assert len(links) == 2
        assert all(link.picture_type is None for link in links)
        assert all(link.source == "mp4-covr" for link in links)

    def test_nothing_was_written_to_the_library(
        self, scan: Callable[..., Any], library_root: Path
    ) -> None:
        """The safety property, asserted on bytes rather than on intent."""
        import hashlib

        def digests() -> dict[str, str]:
            return {
                str(path.relative_to(library_root)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(library_root.rglob("*"))
                if path.is_file()
            }

        before = digests()
        scan(ScanMode.FULL)
        assert digests() == before
