"""Resolving a catalogue file ID to bytes this process may read (ADR-0024).

Two consumers ask the same question: the streaming endpoint, and the peak
envelope worker (WORK-005). *Given a file ID, what absolute path may this
process read, and is it still the bytes the catalogue recorded?* There is one
answer, here, so the quarantine, exclusion, containment and identity rules
exist once and have one set of tests.

This module must stay importable from a worker: it raises
:class:`MediaUnavailable` rather than an ``HTTPException`` and imports nothing
from FastAPI.

The checks run in a fixed order, because the order decides which reason the
caller is told: identity and kind, then catalogue state, then path policy
(exclusions and quarantine), then filesystem containment, then byte identity.
A file that is both quarantined and missing reports ``file_quarantined``,
because that is the fact the owner needs.
"""

from __future__ import annotations

import errno
import os
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal

from sqlalchemy import select

from trackledger.catalogue.formats import media_type_for
from trackledger.catalogue.traversal import ExclusionRules, SkipReason, is_contained
from trackledger.logging import get_logger
from trackledger.persistence.catalogue import (
    File,
    FileKind,
    FileRevision,
    FileState,
    Library,
    ParseStatus,
)

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session

    from trackledger.config import Settings

__all__ = ["MediaUnavailable", "ResolvedFile", "UnavailableReason", "resolve_library_file"]

_logger = get_logger(__name__)

UnavailableReason = Literal[
    "not_found",
    "not_audio",
    "unsupported_format",
    "file_missing",
    "file_quarantined",
    "path_excluded",
    "path_escaped",
    "symlink_refused",
    "changed_on_disk",
    "no_revision",
]


class MediaUnavailable(Exception):  # noqa: N818 - named for the domain fact, per ADR-0024
    """The file cannot be served or read, for a stated reason.

    The message is the reason code and nothing else. It never carries a
    filesystem path: callers turn this into a response body or a log line, and
    neither may name one.
    """

    def __init__(self, reason: UnavailableReason) -> None:
        super().__init__(reason)
        self.reason: UnavailableReason = reason


@dataclass(frozen=True, slots=True)
class ResolvedFile:
    """A validated file. Plain data: no ORM object, no session.

    A streaming body runs after the handler returns, and under ADR-0006 the
    session is request-scoped over a pool of five. Anything here that needed
    the database would hold a connection for the length of a track.
    """

    #: Absolute path, for the response or a subprocess argument array. Never
    #: log it and never put it in a response body.
    path: Path
    file_id: UUID
    revision_id: UUID
    #: The revision's content SHA-256, as recorded by the scanner.
    sha256: str
    size_bytes: int
    mtime_ns: int
    container: str
    codec: str
    media_type: str
    #: The ``fstat`` of the descriptor that was validated, so a response's
    #: ``Content-Length`` describes a file that was actually checked.
    stat_result: os.stat_result


def resolve_library_file(session: Session, *, file_id: UUID, settings: Settings) -> ResolvedFile:
    """Resolve ``file_id`` to a validated :class:`ResolvedFile`, or raise.

    Opening is part of resolving: the file is opened ``O_RDONLY | O_NOFOLLOW``
    and the *descriptor* is ``fstat``-ed and compared with the revision.
    Validating a path and opening it separately is a race; validating the thing
    already opened is not. The descriptor is closed before returning, because
    its job is done once the comparison has been made.

    Revalidation is stat identity only (size and ``mtime_ns``), never a
    re-hash. Re-hashing a 60 MB track on every range request would make
    seeking unusable, and "changed on disk does not stream" is what stat
    identity establishes.
    """
    row = session.execute(
        select(File, FileRevision)
        .outerjoin(FileRevision, FileRevision.id == File.current_revision_id)
        .where(File.id == file_id)
    ).first()

    # 1. Identity and kind.
    if row is None:
        raise MediaUnavailable("not_found")
    file, revision = row
    media_type = catalogue_type(file, revision, session.get(Library, file.library_id))
    assert revision and revision.container and revision.audio_codec  # noqa: S101 - catalogue_type checked

    # 4. Containment. The stored path is untrusted until proven otherwise.
    relative = PurePosixPath(file.relative_path)
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        raise MediaUnavailable("path_escaped")
    # Deliberately present-tense: the product is single-library in 0.3.5, so the
    # configured mount IS the root. Exclusions above come from the Library row;
    # with more than one library the root would have to come from that row too.
    root = Path(settings.music_dir).resolve()
    path = root.joinpath(*relative.parts)
    if not is_contained(root, path):
        raise MediaUnavailable("path_escaped")

    # 5. Byte identity, on the descriptor we opened.
    size_bytes, mtime_ns = revision.size_bytes, revision.mtime_ns
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise MediaUnavailable("symlink_refused") from None
        raise MediaUnavailable("file_missing") from None
    try:
        fstat = os.fstat(fd)
    finally:
        os.close(fd)
    if (
        not stat.S_ISREG(fstat.st_mode)
        or fstat.st_size != size_bytes
        or fstat.st_mtime_ns != mtime_ns
    ):
        raise MediaUnavailable("changed_on_disk")

    _logger.debug("media_resolved", file_id=str(file.id), revision_id=str(revision.id))
    return ResolvedFile(
        path=path,
        file_id=file.id,
        revision_id=revision.id,
        sha256=revision.sha256,
        size_bytes=size_bytes,
        mtime_ns=mtime_ns,
        container=revision.container,
        codec=revision.audio_codec,
        media_type=media_type,
        stat_result=fstat,
    )


def catalogue_type(file: File, revision: FileRevision | None, library: Library | None) -> str:
    """Catalogue eligibility shared by row controls and byte resolution."""
    if file.kind != FileKind.AUDIO_SUPPORTED.value:
        raise MediaUnavailable("not_audio")

    # 2. Catalogue state. Quarantine is reported ahead of missing.
    if file.state == FileState.QUARANTINED.value:
        raise MediaUnavailable("file_quarantined")
    if file.state == FileState.MISSING.value:
        raise MediaUnavailable("file_missing")
    if file.state != FileState.PRESENT.value:
        raise MediaUnavailable("unsupported_format")
    if revision is None:
        raise MediaUnavailable("no_revision")
    if revision.parse_status != ParseStatus.OK.value:
        raise MediaUnavailable("unsupported_format")
    # The type comes from the container and codec the reader detected, never
    # from the extension.
    media_type = media_type_for(revision.container, revision.audio_codec)
    if media_type is None or revision.container is None or revision.audio_codec is None:
        raise MediaUnavailable("unsupported_format")

    # 3. Path policy: exclusions and the quarantine subtree, current and former.
    if library is None:
        raise MediaUnavailable("not_found")
    rules = ExclusionRules.build(
        quarantine_path=library.quarantine_path,
        previous_quarantine_paths=[str(p) for p in library.previous_quarantine_paths],
        exclusions=[str(p) for p in library.exclusions],
    )
    reason = rules.reason_for(file.relative_path)
    if reason is SkipReason.QUARANTINED:
        raise MediaUnavailable("file_quarantined")
    if reason is not None:
        raise MediaUnavailable("path_excluded")

    return media_type


def playable(file: File, revision: FileRevision | None, library: Library | None) -> bool:
    try:
        catalogue_type(file, revision, library)
    except MediaUnavailable:
        return False
    return True
