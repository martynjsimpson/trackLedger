"""Catalogue models for release 0.2.

Implements the entities in ``TECHNICAL_ARCHITECTURE.md`` §4 that the read-only
inventory needs. Nothing here concerns duplicates, fingerprints, providers or
proposals — those are 0.3 and later.

Four ideas shape this schema:

**Observation is immutable.** A ``file_revision`` records what was seen at one
moment. New bytes at the same path create a new revision rather than mutating
the old one, so the catalogue can say what changed and when, and so a plan built
against one revision can be invalidated when the file moves underneath it.

**Original and normalised are kept apart** (CAT-03). ``file_tags`` stores the raw
frame list exactly as read — unknown frames, duplicates, odd encodings and all —
alongside separate normalised columns for searching. Normalisation is lossy, and
the lossy version must never be the only copy.

**The database is not where the music lives** (PRD principle 11). It holds
evidence, operational state and search indexes. Everything musically meaningful
is in the file's own ID3 tags and audio. If this database were deleted, the
library would be unchanged.

**Technical properties live on the revision, not in a separate analysis table.**
See [ADR-0010](../../../docs/adr/0010-technical-properties-on-the-revision.md).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from trackledger.persistence.base import Base, JsonDict, utcnow_column

__all__ = [
    "Asset",
    "File",
    "FileArtwork",
    "FileKind",
    "FileRevision",
    "FileState",
    "FileTags",
    "Library",
    "ParseStatus",
    "ScanMode",
    "ScanRun",
    "ScanStatus",
]


class FileState(StrEnum):
    """Where a catalogued file stands.

    ``MISSING`` is only ever set after a scan achieved complete coverage of the
    relevant subtree (CAT-02). A partial scan must never mark anything missing,
    because "I did not look there" and "it is not there" are different facts.
    """

    PRESENT = "present"
    MISSING = "missing"
    QUARANTINED = "quarantined"
    UNSUPPORTED = "unsupported"


class FileKind(StrEnum):
    """What kind of thing a file is, judged by extension during traversal.

    Separate from :class:`FileState`, which says whether the file is *there*.
    This says whether the catalogue was ever going to be able to read it, which
    is what the composition figures need: before 0.2.5 a WAV master and a cover
    image were both ``state = 'unsupported'`` and indistinguishable, so "you
    have 132 WAVs" was a fact the catalogue held and could not report.

    ``AUDIO_SUPPORTED`` together with ``state = 'unsupported'`` is the one
    combination that means something in its own right: a file whose format this
    release can read, inventoried before it could. That is the owner's 1,702
    FLAC and M4A files between upgrading and the next incremental scan, and the
    Overview reports the count so it can be watched reaching zero.
    """

    #: An extension this release parses: MP3, FLAC or M4A.
    AUDIO_SUPPORTED = "audio_supported"
    #: Audio this release inventories but does not parse: WAV, WMA and others.
    AUDIO_UNSUPPORTED = "audio_unsupported"
    #: Sidecars and companions: artwork, playlists, logs, notes.
    ANCILLARY = "ancillary"
    #: Everything else. Project files, partial downloads, strays.
    OTHER = "other"


class ParseStatus(StrEnum):
    """Outcome of reading a file's metadata.

    Failures are recorded rather than dropped (CAT-02: "explicit errors rather
    than silent omissions"). A file that cannot be parsed still appears in the
    catalogue, with the reason.
    """

    OK = "ok"
    UNREADABLE = "unreadable"
    MALFORMED = "malformed"
    UNSUPPORTED_FORMAT = "unsupported_format"


class ScanMode(StrEnum):
    """How much a scan re-examines.

    ``INCREMENTAL`` trusts size and mtime as a hint for skipping unchanged
    files. ``FULL`` re-reads and re-hashes everything, which is the only way to
    detect a file whose contents changed without its mtime moving.
    """

    INCREMENTAL = "incremental"
    FULL = "full"


class ScanStatus(StrEnum):
    """Lifecycle of a scan run."""

    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class Library(Base):
    """A configured music library root.

    One library is exposed in the UI for now, but the entity exists so that
    multi-library support is not precluded (PRD §3).
    """

    __tablename__ = "library"
    __table_args__ = (
        {"comment": "A configured music library root. One is exposed in release 0.2."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False, server_default=text("'Library'"))

    #: Container-internal mount point. The host path is deployment configuration
    #: and is deliberately not stored.
    root_path: Mapped[str] = mapped_column(String(1024), nullable=False)

    #: Device and inode of the root, captured at configuration time. A change
    #: means the mount was replaced, which invalidates path-based assumptions.
    mount_identity: Mapped[str | None] = mapped_column(String(128), nullable=True)

    #: Subtree reserved for quarantine, relative to the root (CAT-11). Pruned
    #: during traversal. Release 0.2 never writes to it; it is reserved so that
    #: nothing is catalogued from it, including files put there by hand.
    quarantine_path: Mapped[str] = mapped_column(
        String(255), nullable=False, server_default=text("'_quarantine'")
    )

    #: Previous quarantine locations, retained so that changing the setting does
    #: not silently re-ingest files quarantined under the old path (CAT-11).
    previous_quarantine_paths: Mapped[list[Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'[]'::jsonb")
    )

    #: Directory patterns excluded from traversal, relative to the root.
    exclusions: Mapped[list[Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'[]'::jsonb")
    )

    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())


class ScanRun(Base):
    """One execution of a scan.

    ``coverage_complete`` is the field that makes missing-file detection safe: a
    run that was cancelled, failed, or could not read part of the tree records
    ``False``, and nothing may be marked missing on its evidence.
    """

    __tablename__ = "scan_run"
    __table_args__ = (
        CheckConstraint("mode IN ('full', 'incremental')", name="mode_is_known"),
        CheckConstraint(
            "status IN ('cancelled', 'completed', 'failed', 'running')", name="status_is_known"
        ),
        Index("ix_scan_run_library_started", "library_id", "started_at"),
        {"comment": "One scan execution, with its coverage and counts."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("job.id", ondelete="SET NULL"), nullable=True
    )

    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'running'")
    )

    #: Whether the run examined every reachable path it was asked to.
    #: **Nothing may be marked missing unless this is true.**
    coverage_complete: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))

    files_seen: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    files_added: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    files_updated: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    files_unchanged: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    files_missing: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))

    #: Inventoried without being parsed, because the format is not supported.
    #: Added in 0.2.5 so the outcome breakdown reconciles: every file seen lands
    #: in exactly one of added, updated, unchanged, unsupported or failed.
    #: Before this existed, an unsupported file incremented ``files_seen`` alone,
    #: which is why the owner's 50,140-seen scan reported 43,464 added and 38
    #: unchanged and appeared to have lost 6,638 files. Nothing was lost; the
    #: breakdown simply had nowhere to put them.
    files_unsupported: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        server_default=text("0"),
        comment="Inventoried without parsing, because the format is unsupported.",
    )

    #: Files this run could not record. Counted separately from ``errors``,
    #: which also includes unreadable directories — a per-file failure and an
    #: unreadable directory are different events with different consequences.
    files_failed: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        server_default=text("0"),
        comment="Files this run could not record. Excludes unreadable directories.",
    )

    #: Files parsed for the first time because the format became supported,
    #: not because the file changed. Reported apart from ``files_added`` so a
    #: support-status change is never misread as physical file replacement.
    files_promoted: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        server_default=text("0"),
        comment="Parsed first time because the format became supported.",
    )

    bytes_seen: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    errors: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))

    #: Directories that could not be read, with the reason. Their contents are
    #: unknown, not absent — which is why coverage_complete goes false.
    inaccessible_paths: Mapped[list[Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'[]'::jsonb")
    )

    started_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    finished_at: Mapped[datetime | None] = mapped_column(nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class File(Base):
    """A file at a path in the library.

    Identity survives moves the application makes, so that history and decisions
    follow the file rather than the path. In 0.2 nothing moves files, but the
    identity is established here.
    """

    __tablename__ = "file"
    __table_args__ = (
        CheckConstraint(
            "state IN ('missing', 'present', 'quarantined', 'unsupported')",
            name="state_is_known",
        ),
        CheckConstraint(
            "kind IN ('ancillary', 'audio_supported', 'audio_unsupported', 'other')",
            name="kind_is_known",
        ),
        Index("ix_file_library_kind", "library_id", "kind"),
        # One active row per path per library. A moved-away path can be
        # reoccupied, so the constraint covers only live states.
        Index(
            "uq_file_library_path_active",
            "library_id",
            "relative_path",
            unique=True,
            postgresql_where=text("state <> 'missing'"),
        ),
        Index("ix_file_library_state", "library_id", "state"),
        Index("ix_file_last_seen_run", "last_seen_run_id"),
        {"comment": "A file at a path in the library. Identity survives moves."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )

    #: Path relative to the library root, in its original spelling.
    relative_path: Mapped[str] = mapped_column(String(4096), nullable=False)

    #: Casefolded and Unicode-normalised path, for collision detection and
    #: case-insensitive search. Kept alongside the original, never instead of it.
    normalised_path: Mapped[str] = mapped_column(String(4096), nullable=False)

    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'present'"))

    #: What kind of file this is, by extension (:class:`FileKind`). Judged
    #: during traversal, before anything is read, so it describes what the file
    #: claims to be; ``file_revision.parse_status`` records what it turned out
    #: to be.
    kind: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        server_default=text("'other'"),
        comment="What kind of file this is, by extension. See FileKind.",
    )

    current_revision_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    last_seen_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    first_seen_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())

    revisions: Mapped[list[FileRevision]] = relationship(
        back_populates="file", cascade="all, delete-orphan"
    )


class FileRevision(Base):
    """An immutable observation of a file's contents at one moment.

    Technical properties live here rather than in a separate analysis table
    because they come from the same single read as the hash and are one-to-one
    with the observation. See
    [ADR-0010](../../../docs/adr/0010-technical-properties-on-the-revision.md).
    """

    __tablename__ = "file_revision"
    __table_args__ = (
        CheckConstraint(
            "parse_status IN ('malformed', 'ok', 'unreadable', 'unsupported_format')",
            name="parse_status_is_known",
        ),
        CheckConstraint("size_bytes >= 0", name="size_not_negative"),
        CheckConstraint(
            "container IS NULL OR container IN ('flac', 'mp3', 'mp4')", name="container_is_known"
        ),
        CheckConstraint(
            "audio_codec IS NULL OR audio_codec IN ('aac', 'alac', 'flac', 'mp3')",
            name="audio_codec_is_known",
        ),
        CheckConstraint(
            "bitrate_source IS NULL OR bitrate_source IN "
            "('container_header', 'frame_header', 'frame_sizes')",
            name="bitrate_source_is_known",
        ),
        CheckConstraint("bit_depth IS NULL OR bit_depth > 0", name="bit_depth_positive"),
        Index("ix_file_revision_container_codec", "container", "audio_codec"),
        # The same content hash at the same path is the same observation.
        UniqueConstraint("file_id", "sha256", "size_bytes", name="unique_observation"),
        Index("ix_file_revision_sha256", "sha256"),
        Index("ix_file_revision_file_observed", "file_id", "observed_at"),
        {"comment": "Immutable observation of a file's contents. Never updated."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    file_id: Mapped[UUID] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), nullable=False)
    scan_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("scan_run.id", ondelete="SET NULL"), nullable=True
    )

    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    #: Nanosecond precision, because second precision is not enough to tell two
    #: writes apart on a fast filesystem.
    mtime_ns: Mapped[int] = mapped_column(BigInteger, nullable=False)
    inode: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    #: Full-content SHA-256. Strong identity evidence, and the basis for exact
    #: duplicate detection in 0.3.
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    parse_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'ok'")
    )
    parse_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    # -- technical properties, read from the MPEG frame headers ---------------
    # Measured from the audio, never trusted from a tag (CAT-03). Nullable
    # throughout, because "unavailable" is distinct from zero (CAT-04).

    duration_seconds: Mapped[float | None] = mapped_column(nullable=True)
    bitrate_bps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bitrate_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sample_rate_hz: Mapped[int | None] = mapped_column(Integer, nullable=True)
    channels: Mapped[int | None] = mapped_column(Integer, nullable=True)

    #: The detailed codec descriptor as the reader found it, e.g.
    #: ``mp3-mpeg1-layer3``, ``flac``, ``aac-lc``, ``alac``. Kept as read.
    codec: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # -- container, codec and quality classification (0.2.5) ------------------
    # Container and codec are separate because an extension tells you neither
    # with certainty, and because M4A/AAC and M4A/ALAC are the case this
    # release exists to distinguish: same container, opposite quality story.

    #: Detected container (:class:`~trackledger.catalogue.formats.Container`).
    container: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
        comment="Detected container: mp3, flac or mp4. NULL when nothing was parsed.",
    )

    #: Detected codec family
    #: (:class:`~trackledger.catalogue.formats.AudioCodec`). Normalised, for
    #: filtering and grouping; ``codec`` above keeps the detailed descriptor.
    audio_codec: Mapped[str | None] = mapped_column(
        String(16), nullable=True, comment="Detected codec family: mp3, flac, aac or alac."
    )

    #: Whether the codec encodes without loss. ``NULL`` means unknown, which is
    #: distinct from ``false`` — and a ``true`` here is a statement about the
    #: codec, never about the audio's provenance. An MP3 decoded and re-encoded
    #: to FLAC reports ``true`` and is no better than the MP3 it came from.
    lossless: Mapped[bool | None] = mapped_column(
        nullable=True, comment="Whether the codec encodes without loss. NULL means unknown."
    )

    #: Bits per sample, for lossless codecs where the container declares it.
    #: ``NULL`` for lossy codecs: AAC reports 16 through Mutagen and it means
    #: nothing, so recording it would be inventing a property the format does
    #: not have.
    bit_depth: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="Bits per sample, for lossless codecs where declared."
    )

    #: How ``bitrate_bps`` was obtained
    #: (:class:`~trackledger.catalogue.formats.BitrateSource`). Required to
    #: read the number safely: an ALAC file's container-declared bitrate is the
    #: decoded PCM rate, roughly ten times what it occupies on disk.
    bitrate_source: Mapped[str | None] = mapped_column(
        String(24),
        nullable=True,
        comment="How bitrate_bps was obtained, which decides what it compares with.",
    )

    #: Version of the code that produced these values, so a later improvement
    #: can identify observations worth redoing.
    observer_version: Mapped[str] = mapped_column(String(32), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())

    file: Mapped[File] = relationship(back_populates="revisions")
    tags: Mapped[FileTags | None] = relationship(
        back_populates="revision", cascade="all, delete-orphan", uselist=False
    )
    artwork: Mapped[list[FileArtwork]] = relationship(
        back_populates="revision", cascade="all, delete-orphan"
    )


class FileTags(Base):
    """Metadata read from a revision.

    ``raw_frames`` is the lossless record: every frame as read, including
    unknown and duplicated ones. The normalised columns beside it exist for
    searching and are deliberately lossy. CAT-03 requires both, and requires
    that the lossy one never be the only copy.
    """

    __tablename__ = "file_tags"
    __table_args__ = (
        Index("ix_file_tags_artist", "artist_normalised"),
        Index("ix_file_tags_title", "title_normalised"),
        Index("ix_file_tags_album", "album_normalised"),
        {"comment": "Tags as observed, raw and normalised. Raw is authoritative."},
    )

    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), primary_key=True
    )

    # -- as observed ----------------------------------------------------------
    artist: Mapped[str | None] = mapped_column(String(512), nullable=True)
    title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    album: Mapped[str | None] = mapped_column(String(512), nullable=True)
    album_artist: Mapped[str | None] = mapped_column(String(512), nullable=True)
    genre: Mapped[str | None] = mapped_column(String(256), nullable=True)
    year: Mapped[str | None] = mapped_column(String(32), nullable=True)
    track_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    disc_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: Existing BPM and key tags are *read* in 0.2. Nothing is calculated;
    #: that is release 0.6.
    bpm: Mapped[str | None] = mapped_column(String(32), nullable=True)
    musical_key: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # -- normalised, for search ----------------------------------------------
    artist_normalised: Mapped[str | None] = mapped_column(String(512), nullable=True)
    title_normalised: Mapped[str | None] = mapped_column(String(512), nullable=True)
    album_normalised: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # -- lossless record ------------------------------------------------------
    #: Every frame as read: id, value, and any descriptor, with duplicates
    #: preserved in order. Parsed JSON alone is not lossless, but it is far
    #: closer than a handful of typed columns.
    raw_frames: Mapped[list[Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'[]'::jsonb")
    )
    #: Which ID3 versions were present, e.g. ``["ID3v2.4", "ID3v1"]``.
    tag_versions: Mapped[list[Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'[]'::jsonb")
    )
    has_tags: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))

    revision: Mapped[FileRevision] = relationship(back_populates="tags")


class Asset(Base):
    """Content-addressed binary storage for embedded artwork.

    Stored once per distinct image, however many files embed it — which on a
    real collection is a large saving, since every track of an album usually
    carries the same cover.
    """

    __tablename__ = "asset"
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="size_positive"),
        {"comment": "Content-addressed binary assets, deduplicated by SHA-256."},
    )

    #: SHA-256 of the original bytes. The storage key is derived from it.
    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)

    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)

    #: Relative path within the assets mount. Original bytes, never re-encoded.
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    #: Relative path to a bounded thumbnail, when one could be produced.
    thumbnail_key: Mapped[str | None] = mapped_column(String(255), nullable=True)

    #: Why no thumbnail exists: a corrupt image, an unsupported format, or one
    #: that exceeded the decode limits. Surfaced rather than hidden.
    thumbnail_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    first_seen_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())


class FileArtwork(Base):
    """Association between a revision and an embedded image."""

    __tablename__ = "file_artwork"
    __table_args__ = (
        UniqueConstraint("revision_id", "position", name="unique_position"),
        Index("ix_file_artwork_asset", "asset_sha256"),
        {"comment": "Embedded artwork per revision, in the order it appeared."},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    asset_sha256: Mapped[str] = mapped_column(
        ForeignKey("asset.sha256", ondelete="RESTRICT"), nullable=False
    )

    #: Picture type, e.g. 3 for front cover, using the ID3/FLAC numbering the
    #: two formats share. Kept as the raw numeric value so an unusual type is
    #: preserved rather than collapsed into "other".
    #:
    #: ``NULL`` for MP4, which has no equivalent: a ``covr`` atom carries image
    #: bytes and nothing else. Recording 3 there would assert a front cover the
    #: file never claimed.
    picture_type: Mapped[int | None] = mapped_column(Integer, nullable=True)

    #: Where the image came from: ``id3-apic``, ``flac-picture`` or
    #: ``mp4-covr``. Retained because the formats do not encode the same roles,
    #: so what a missing picture type means depends on which format it is
    #: missing from.
    source: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        comment="Native structure the image came from: id3-apic, flac-picture, mp4-covr.",
    )
    description: Mapped[str | None] = mapped_column(String(512), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))

    revision: Mapped[FileRevision] = relationship(back_populates="artwork")
