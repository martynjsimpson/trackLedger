"""Scanning: turning a walk of the library into catalogue rows.

Owner-initiated only. ``PRD.md`` §8.2 is explicit that there is **no scan on
deployment** — a background process that starts reading 20,000 files the moment
a container comes up is not something to do without being asked.

The three rules this module exists to honour:

**Incremental scans trust size and mtime; full scans do not.** An incremental
scan skips a file whose size and mtime match its current revision, which makes
a rescan of an unchanged library fast. That is a hint, not proof — a file can
change without its mtime moving — so a full verification scan rehashes
everything (CAT-02).

**Missing is only inferred from complete coverage.** If any directory could not
be read, the run is incomplete and nothing is marked missing, however many
files were not seen. "I could not look there" is not "it is not there".

**Nothing is written to the library.** The scanner opens files read-only and
never creates, moves, renames or touches anything. Artwork extracted from tags
is written to the *assets* mount, which is separate.

**A file whose format became supported is re-read, even though it has not
changed.** This is the one case where size and mtime are not enough. When 0.2.5
added FLAC and M4A, the owner already held 1,702 of them inventoried as
unsupported, and their size and mtime will never change — so an incremental scan
that trusted mtime alone would skip them for ever. Two things prevent that: such
a file has no revision at all, so the skip below cannot fire; and the skip also
requires the stored reader version to match what the file's format currently
needs. The second is what every later parser improvement will use.

The promotion is counted as ``files_promoted``, separately from
``files_added``, because the file did not appear and its bytes did not change.
Only what this application can read about it changed.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import delete, func, select, update

from trackledger.analysis.mount import identity_of
from trackledger.catalogue.artwork import ArtworkStore
from trackledger.catalogue.formats import reader_version_for
from trackledger.catalogue.observer import (
    CATALOGUE_READER_VERSION,
    FileChangedDuringReadError,
    FileObservation,
    normalise_text,
    observe_file,
)
from trackledger.catalogue.text import clean_json, column_limit, fit
from trackledger.catalogue.traversal import (
    ExclusionRules,
    TraversalResult,
    WalkEntry,
    normalise_path,
    walk_library,
)
from trackledger.logging import get_logger
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import (
    File,
    FileArtwork,
    FileKind,
    FileRevision,
    FileState,
    FileTags,
    Library,
    ParseStatus,
    ScanMode,
    ScanRun,
    ScanStatus,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from uuid import UUID

    from sqlalchemy.orm import Session, sessionmaker

__all__ = ["ScanProgress", "ScanResult", "Scanner", "run_scan"]

_logger = get_logger(__name__)

#: How many files to process between commits. Bounded so a cancelled or crashed
#: scan loses at most this much work, and so a 50,000-file library does not
#: accumulate one enormous transaction.
_COMMIT_EVERY = 50


@dataclass
class ScanProgress:
    """Live counts, reported through the job's checkpoint."""

    files_seen: int = 0
    files_added: int = 0
    files_updated: int = 0
    files_unchanged: int = 0
    files_failed: int = 0
    #: Inventoried without parsing, because the format is unsupported. Counted
    #: so that seen == added + updated + unchanged + unsupported + failed.
    files_unsupported: int = 0
    #: Re-read because what this release can read about the file changed —
    #: a newly supported format, or an improved reader — rather than because
    #: the file itself changed. Kept apart from ``files_added`` and
    #: ``files_updated``, both of which describe the file changing.
    files_promoted: int = 0
    bytes_seen: int = 0
    artwork_stored: int = 0


@dataclass
class ScanResult:
    """Outcome of one scan."""

    scan_run_id: UUID
    status: ScanStatus
    progress: ScanProgress
    traversal: TraversalResult
    files_missing: int = 0
    duration_seconds: float = 0.0
    errors: list[str] = field(default_factory=list)


def _counts(progress: ScanProgress, traversal: TraversalResult) -> dict[str, int]:
    """The run's counter columns."""
    return {
        "files_seen": progress.files_seen,
        "files_added": progress.files_added,
        "files_updated": progress.files_updated,
        "files_unchanged": progress.files_unchanged,
        "files_unsupported": progress.files_unsupported,
        "files_promoted": progress.files_promoted,
        "files_failed": progress.files_failed,
        "bytes_seen": progress.bytes_seen,
        # `errors` counts per-file failures *and* unreadable directories,
        # which is why `files_failed` is recorded separately: one is a file
        # that could not be catalogued, the other is a subtree whose
        # contents are unknown and which makes coverage incomplete.
        "errors": progress.files_failed + len(traversal.inaccessible),
    }


class Scanner:
    """Scans one library into the catalogue."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        assets_dir: Path,
        should_stop: Callable[[], bool] | None = None,
        on_progress: Callable[[ScanProgress], None] | None = None,
    ) -> None:
        self._factory = factory
        self._artwork = ArtworkStore(assets_dir)
        self._should_stop = should_stop or (lambda: False)
        self._on_progress = on_progress

    def scan(
        self,
        library_id: UUID,
        *,
        mode: ScanMode = ScanMode.INCREMENTAL,
        job_id: UUID | None = None,
    ) -> ScanResult:
        """Scan ``library_id``, returning what happened."""
        started = time.monotonic()
        progress = ScanProgress()
        traversal = TraversalResult()

        with self._factory() as session, session.begin():
            library = session.get(Library, library_id)
            if library is None:
                raise ValueError(f"No such library: {library_id}")
            root = Path(library.root_path)
            rules = ExclusionRules.build(
                quarantine_path=library.quarantine_path,
                previous_quarantine_paths=[str(p) for p in library.previous_quarantine_paths],
                exclusions=[str(p) for p in library.exclusions],
            )
            run = ScanRun(
                library_id=library_id,
                job_id=job_id,
                mode=mode.value,
                status=ScanStatus.RUNNING.value,
            )
            session.add(run)
            session.flush()
            run_id = run.id

        _logger.info("scan_started", scan_run_id=str(run_id), mode=mode.value, root=str(root))

        errors: list[str] = []
        status = ScanStatus.COMPLETED
        mounted = identity_of(root)
        try:
            self._process(library_id, run_id, root, rules, mode, progress, traversal, errors)
            if self._should_stop():
                status = ScanStatus.CANCELLED
        except Exception as exc:
            _logger.exception("scan_failed", scan_run_id=str(run_id))
            errors.append(f"{type(exc).__name__}: {exc}")
            status = ScanStatus.FAILED

        missing = 0
        if status is ScanStatus.COMPLETED and traversal.coverage_complete:
            # The only circumstance in which anything may be marked missing.
            missing = self._mark_missing(library_id, run_id)
        elif status is ScanStatus.COMPLETED:
            _logger.warning(
                "missing_detection_skipped",
                scan_run_id=str(run_id),
                inaccessible_paths=len(traversal.inaccessible),
                detail=(
                    "coverage was incomplete, so no file was marked missing. "
                    "An unreadable directory is not an absent one."
                ),
            )

        # Only a mount that stayed the same throughout is the one scanned.
        covered = status is ScanStatus.COMPLETED and traversal.coverage_complete
        if covered and mounted is not None and mounted == identity_of(root):
            self._record_mount(library_id, mounted, replace=mode is ScanMode.FULL)

        duration = time.monotonic() - started
        self._finalise(run_id, status, progress, traversal, missing, errors)

        _logger.info(
            "scan_finished",
            scan_run_id=str(run_id),
            status=status.value,
            files_seen=progress.files_seen,
            added=progress.files_added,
            updated=progress.files_updated,
            unchanged=progress.files_unchanged,
            unsupported=progress.files_unsupported,
            promoted=progress.files_promoted,
            failed=progress.files_failed,
            missing=missing,
            coverage_complete=traversal.coverage_complete,
            duration_seconds=round(duration, 2),
        )

        return ScanResult(
            scan_run_id=run_id,
            status=status,
            progress=progress,
            traversal=traversal,
            files_missing=missing,
            duration_seconds=duration,
            errors=errors,
        )

    # -- the walk -------------------------------------------------------------

    def _process(
        self,
        library_id: UUID,
        run_id: UUID,
        root: Path,
        rules: ExclusionRules,
        mode: ScanMode,
        progress: ScanProgress,
        traversal: TraversalResult,
        errors: list[str],
    ) -> None:
        session = self._factory()
        pending = 0
        saved = replace(progress)
        try:
            for entry in walk_library(root, rules, result=traversal, should_stop=self._should_stop):
                if self._should_stop():
                    break
                # Each file is written inside its own savepoint. One file that
                # the database refuses must cost that file and nothing else:
                # before 0.2.3 any error other than OSError escaped this loop,
                # failed the scan and discarded the whole uncommitted batch, so
                # a single awkward file could cost fifty good ones.
                savepoint = session.begin_nested()
                try:
                    if not entry.is_audio:
                        # Inventoried as unsupported rather than skipped: CAT-02
                        # requires every applicable entry to appear with an outcome.
                        self._record_unsupported(session, library_id, run_id, entry)
                        progress.files_unsupported += 1
                    else:
                        self._record_audio(session, library_id, run_id, entry, mode, progress)
                    savepoint.commit()
                except FileChangedDuringReadError as exc:
                    # Not a failure of the file; it will be picked up next
                    # scan. Recorded so the count is honest.
                    savepoint.rollback()
                    progress.files_failed += 1
                    _logger.info(
                        "file_changed_during_read", path=entry.relative_path, detail=str(exc)
                    )
                except OSError as exc:
                    savepoint.rollback()
                    progress.files_failed += 1
                    errors.append(f"{entry.relative_path}: {exc.strerror or exc}")
                    self._record_unreadable(session, library_id, run_id, entry, exc)
                except Exception as exc:
                    # Anything else: a value the database would not accept, a
                    # constraint, a decoder giving way. The scan carries on and
                    # says so, rather than stopping on the owner's own library.
                    savepoint.rollback()
                    progress.files_failed += 1
                    errors.append(f"{entry.relative_path}: {type(exc).__name__}: {exc}")
                    _logger.warning(
                        "file_could_not_be_recorded",
                        path=entry.relative_path,
                        error=f"{type(exc).__name__}: {exc}",
                    )

                progress.files_seen += 1
                progress.bytes_seen += entry.size_bytes
                pending += 1

                if pending >= _COMMIT_EVERY:
                    self._commit_batch(session, run_id, progress, traversal)
                    saved = replace(progress)
                    pending = 0
                    if self._on_progress is not None:
                        self._on_progress(progress)
            self._commit_batch(session, run_id, progress, traversal)
        except BaseException:
            # The open batch is rolled back, so its files are not counted.
            vars(progress).update(vars(saved))
            raise
        finally:
            session.close()

    def _commit_batch(
        self,
        session: Session,
        run_id: UUID,
        progress: ScanProgress,
        traversal: TraversalResult,
    ) -> None:
        # The counts go in the same transaction as the files, so they still
        # match if the process is killed before the run is finalised.
        session.execute(
            update(ScanRun).where(ScanRun.id == run_id).values(**_counts(progress, traversal))
        )
        session.commit()

    # -- recording ------------------------------------------------------------

    def _existing_file(self, session: Session, library_id: UUID, relative: str) -> File | None:
        # Matched on the stored spelling, which is the cleaned one, or a file
        # with an unrepresentable name would be re-added on every scan.
        stored = fit(relative, column_limit(File, "relative_path")) or relative[:255]
        return session.execute(
            select(File).where(File.library_id == library_id, File.relative_path == stored)
        ).scalar_one_or_none()

    def _upsert_file(
        self,
        session: Session,
        library_id: UUID,
        run_id: UUID,
        relative: str,
        state: FileState,
        kind: FileKind,
    ) -> tuple[File, str | None]:
        """Create or refresh the file row, returning it and its previous state.

        The previous state is what distinguishes a promotion from an ordinary
        first sighting: a row that was ``unsupported`` and is now being parsed
        is a file this release learned to read, not a new file.
        """
        existing = self._existing_file(session, library_id, relative)
        if existing is not None:
            previous = existing.state
            existing.state = state.value
            existing.kind = kind.value
            existing.last_seen_run_id = run_id
            existing.updated_at = utc_now()
            return existing, previous
        # A filename whose bytes are not valid UTF-8 reaches us with
        # surrogateescape markers that PostgreSQL cannot encode. Store the
        # repaired form so the file is still visible in the catalogue; the file
        # on disk remains the authority for its real name.
        record = File(
            library_id=library_id,
            relative_path=fit(relative, column_limit(File, "relative_path")) or relative[:255],
            normalised_path=fit(normalise_path(relative), column_limit(File, "normalised_path"))
            or "",
            state=state.value,
            kind=kind.value,
            last_seen_run_id=run_id,
        )
        session.add(record)
        session.flush()
        return record, None

    def _record_unsupported(
        self, session: Session, library_id: UUID, run_id: UUID, entry: WalkEntry
    ) -> None:
        self._upsert_file(
            session, library_id, run_id, entry.relative_path, FileState.UNSUPPORTED, entry.kind
        )

    def _record_unreadable(
        self, session: Session, library_id: UUID, run_id: UUID, entry: WalkEntry, exc: OSError
    ) -> None:
        record, _previous = self._upsert_file(
            session, library_id, run_id, entry.relative_path, FileState.PRESENT, entry.kind
        )
        revision = FileRevision(
            file_id=record.id,
            scan_run_id=run_id,
            size_bytes=entry.size_bytes,
            mtime_ns=entry.mtime_ns,
            sha256="0" * 64,
            parse_status=ParseStatus.UNREADABLE.value,
            parse_error=f"{type(exc).__name__}: {exc.strerror or exc}",
            # The version this file's format requires, so a file that could not
            # be opened once is not re-read on every subsequent scan.
            observer_version=(
                reader_version_for(Path(entry.relative_path).suffix) or CATALOGUE_READER_VERSION
            ),
        )
        session.add(revision)

    def _record_audio(
        self,
        session: Session,
        library_id: UUID,
        run_id: UUID,
        entry: WalkEntry,
        mode: ScanMode,
        progress: ScanProgress,
    ) -> None:
        relative = entry.relative_path
        size = entry.size_bytes
        mtime = entry.mtime_ns
        absolute = entry.absolute_path

        record, previous_state = self._upsert_file(
            session, library_id, run_id, relative, FileState.PRESENT, entry.kind
        )
        # A file inventoried as unsupported and now being parsed is one this
        # release learned to read. Captured before anything is observed,
        # because `_upsert_file` has already moved the state to present.
        promoted = previous_state == FileState.UNSUPPORTED.value
        required_version = reader_version_for(absolute.suffix)

        if mode is ScanMode.INCREMENTAL and record.current_revision_id is not None:
            current = session.get(FileRevision, record.current_revision_id)
            if (
                current is not None
                and current.size_bytes == size
                and current.mtime_ns == mtime
                # Size and mtime say the bytes are probably the same. They say
                # nothing about whether this release would read them the same
                # way, which is the question when a reader has improved or a
                # format has become supported.
                and current.observer_version == required_version
            ):
                # Size and mtime are a hint, not proof. A full verification
                # scan is what catches a change that did not move the mtime.
                progress.files_unchanged += 1
                return
            if current is not None and current.observer_version != required_version:
                _logger.info(
                    "reader_version_outdated",
                    path=relative,
                    stored=current.observer_version,
                    required=required_version,
                    detail="re-reading an unchanged file because its reader changed",
                )
                promoted = True

        observation = observe_file(absolute, expected_size=size, expected_mtime_ns=mtime)

        existing = session.execute(
            select(FileRevision).where(
                FileRevision.file_id == record.id,
                FileRevision.sha256 == observation.sha256,
                FileRevision.size_bytes == observation.size_bytes,
            )
        ).scalar_one_or_none()

        if existing is not None and existing.observer_version == observation.observer_version:
            # Same bytes, same reader: a full scan re-reading an unchanged file.
            # Nothing new to store.
            record.current_revision_id = existing.id
            progress.files_unchanged += 1
            return

        if existing is not None:
            # Same bytes, different reader. There is no second revision to
            # create: `unique_observation` declares that the same content hash
            # at the same path *is* one observation, so a newer reading of
            # those bytes refreshes that row rather than duplicating it. A
            # revision is immutable with respect to the file's content, not
            # with respect to how well this application could read it.
            #
            # Refreshing is also what makes the re-read converge. Leaving the
            # stale version in place would re-read the file on every scan for
            # ever, because the condition that triggered it would never clear.
            # See ADR-0014.
            self._refresh_revision(session, existing, observation, run_id, progress)
            record.current_revision_id = existing.id
            progress.files_promoted += 1
            return

        revision = FileRevision(
            file_id=record.id,
            scan_run_id=run_id,
            size_bytes=observation.size_bytes,
            mtime_ns=observation.mtime_ns,
            inode=observation.inode,
            sha256=observation.sha256,
            **self._observed_fields(observation),
        )
        session.add(revision)
        session.flush()

        self._write_tags(session, revision.id, observation)
        self._write_artwork(session, revision.id, observation, progress)

        if promoted:
            # Not "added": the file was already in the catalogue, and its bytes
            # have not changed. Reporting it as added would describe a
            # support-status change as a physical file appearing.
            progress.files_promoted += 1
        elif record.current_revision_id is None:
            progress.files_added += 1
        else:
            progress.files_updated += 1
        record.current_revision_id = revision.id

    # -- writing an observation ----------------------------------------------

    def _observed_fields(self, observation: FileObservation) -> dict[str, object]:
        """The revision columns derived from reading the file.

        Shared by the create and refresh paths, so a refreshed revision carries
        exactly what a freshly created one would. Anything missing here would be
        a field that silently kept its old value after a re-read.
        """
        return {
            "parse_status": observation.parse_status.value,
            "parse_error": fit(observation.parse_error, column_limit(FileRevision, "parse_error")),
            "duration_seconds": observation.duration_seconds,
            "bitrate_bps": observation.bitrate_bps,
            "bitrate_mode": fit(
                observation.bitrate_mode, column_limit(FileRevision, "bitrate_mode")
            ),
            "sample_rate_hz": observation.sample_rate_hz,
            "channels": observation.channels,
            "codec": fit(observation.codec, column_limit(FileRevision, "codec")),
            "container": observation.container,
            "audio_codec": observation.audio_codec,
            "lossless": observation.lossless,
            "bit_depth": observation.bit_depth,
            "bitrate_source": observation.bitrate_source,
            "observer_version": observation.observer_version,
        }

    def _refresh_revision(
        self,
        session: Session,
        revision: FileRevision,
        observation: FileObservation,
        run_id: UUID,
        progress: ScanProgress,
    ) -> None:
        """Re-record an observation of bytes already seen, by a newer reader.

        The tags and artwork rows describe the *old* reading, so they are
        replaced rather than merged: a field the previous reader misread and the
        new one reads correctly must not survive alongside its replacement.
        """
        for key, value in self._observed_fields(observation).items():
            setattr(revision, key, value)
        revision.scan_run_id = run_id
        # When this row's current contents were observed. The file's own first
        # sighting is `file.first_seen_at`, which is untouched.
        revision.observed_at = utc_now()

        session.execute(delete(FileTags).where(FileTags.revision_id == revision.id))
        session.execute(delete(FileArtwork).where(FileArtwork.revision_id == revision.id))
        session.flush()

        self._write_tags(session, revision.id, observation)
        self._write_artwork(session, revision.id, observation, progress)

    def _write_tags(
        self, session: Session, revision_id: UUID, observation: FileObservation
    ) -> None:
        """Store the native metadata, raw and normalised.

        Every value is cleaned and fitted to its column. Real tags contain
        NULs, invalid UTF-8 and values far longer than the column; before 0.2.3
        those raised DataError and took the whole scan down with them. The
        untouched native entries remain in ``raw_frames`` (CAT-03).
        """
        tags = observation.tags

        def column(name: str) -> str | None:
            return fit(tags.get(name), column_limit(FileTags, name))

        def normalised(name: str) -> str | None:
            return fit(normalise_text(tags.get(name)), column_limit(FileTags, f"{name}_normalised"))

        session.add(
            FileTags(
                revision_id=revision_id,
                artist=column("artist"),
                title=column("title"),
                album=column("album"),
                album_artist=column("album_artist"),
                genre=column("genre"),
                year=column("year"),
                track_number=column("track_number"),
                disc_number=column("disc_number"),
                comment=column("comment"),
                bpm=column("bpm"),
                musical_key=column("musical_key"),
                artist_normalised=normalised("artist"),
                title_normalised=normalised("title"),
                album_normalised=normalised("album"),
                raw_frames=clean_json(observation.raw_frames),
                tag_versions=clean_json(observation.tag_versions),
                has_tags=observation.has_tags,
            )
        )

    def _write_artwork(
        self,
        session: Session,
        revision_id: UUID,
        observation: FileObservation,
        progress: ScanProgress,
    ) -> None:
        """Store each embedded image, deduplicated across files and formats.

        The asset store is content-addressed, so the same cover embedded in an
        MP3 as an ID3 ``APIC`` frame and in a FLAC as a ``PICTURE`` block is one
        asset with two associations. The association keeps the native
        provenance, because what a missing picture type means depends on which
        format it is missing from.
        """
        for image in observation.artwork:
            asset = self._artwork.store(session, image)
            if asset is None:
                continue
            session.add(
                FileArtwork(
                    revision_id=revision_id,
                    asset_sha256=asset.sha256,
                    picture_type=image.picture_type,
                    description=fit(image.description, column_limit(FileArtwork, "description")),
                    position=image.position,
                    source=image.source,
                )
            )
            progress.artwork_stored += 1

    # -- completion -----------------------------------------------------------

    def _mark_missing(self, library_id: UUID, run_id: UUID) -> int:
        """Mark files this complete run did not see.

        Only ever called when coverage was complete. CAT-02.
        """
        with self._factory() as session, session.begin():
            result = session.execute(
                update(File)
                .where(
                    File.library_id == library_id,
                    File.state == FileState.PRESENT.value,
                    (File.last_seen_run_id.is_(None)) | (File.last_seen_run_id != run_id),
                )
                .values(state=FileState.MISSING.value, updated_at=func.now())
            )
            return int(getattr(result, "rowcount", 0) or 0)

    def _record_mount(self, library_id: UUID, identity: str, *, replace: bool) -> None:
        """Record what was scanned. Only a full scan accepts a different mount."""
        statement = update(Library).where(Library.id == library_id)
        if not replace:
            statement = statement.where(Library.mount_identity.is_(None))
        with self._factory() as session, session.begin():
            session.execute(statement.values(mount_identity=identity, updated_at=func.now()))

    def _finalise(
        self,
        run_id: UUID,
        status: ScanStatus,
        progress: ScanProgress,
        traversal: TraversalResult,
        missing: int,
        errors: list[str],
    ) -> None:
        with self._factory() as session, session.begin():
            run = session.get(ScanRun, run_id)
            if run is None:  # pragma: no cover - defensive
                return
            run.status = status.value
            # Coverage is a claim about the whole tree. A scan that failed or
            # was cancelled stopped partway, so it cannot make that claim
            # however far the traversal happened to get — and marking files
            # missing depends on this being true only when it really is.
            run.coverage_complete = traversal.coverage_complete and status is ScanStatus.COMPLETED
            for column, value in _counts(progress, traversal).items():
                setattr(run, column, value)
            run.files_missing = missing
            run.inaccessible_paths = [
                {"path": path, "error": reason} for path, reason in traversal.inaccessible
            ]
            run.finished_at = utc_now()
            # Cleared too: a stalled worker may finish a run already closed as
            # interrupted.
            run.error = "; ".join(errors[:5]) if errors else None


def run_scan(
    factory: sessionmaker[Session],
    library_id: UUID,
    *,
    assets_dir: Path,
    mode: ScanMode = ScanMode.INCREMENTAL,
    job_id: UUID | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_progress: Callable[[ScanProgress], None] | None = None,
) -> ScanResult:
    """Convenience wrapper around :class:`Scanner`."""
    scanner = Scanner(
        factory, assets_dir=assets_dir, should_stop=should_stop, on_progress=on_progress
    )
    return scanner.scan(library_id, mode=mode, job_id=job_id)
