"""Observing a single file: hash, native metadata and technical properties.

One read produces everything the catalogue records about a file. The file is
opened read-only and never modified — this module contains no write, no rename
and no `os.utime`, and the automated safety tests assert the library's bytes are
unchanged after a full scan.

This module owns what is true of **every** format: streaming the hash, checking
identity either side of the read, choosing a reader, and recording a failure
rather than dropping it. What differs per format lives in
:mod:`trackledger.catalogue.readers`, and which formats exist lives in
:mod:`trackledger.catalogue.formats`. Before 0.2.5 this file also contained the
ID3 parsing and an ``!= ".mp3"`` test; separating the two is what let FLAC and
M4A be added without touching identity, hashing or the scan lifecycle.

Three details worth knowing:

**Identity is verified either side of the read.** A file can change while it is
being hashed, especially on a NAS with other software running. If size or mtime
differ after the read, the observation is discarded rather than stored, because
a hash that covers two different states of a file describes neither
(``TECHNICAL_ARCHITECTURE.md`` §6.2).

**Parse failures are recorded, not dropped.** CAT-02 requires "explicit errors
rather than silent omissions". A file no reader can read still produces a
revision, carrying its hash and the reason the metadata is missing.

**A supported extension is not a successful parse.** A WAV named ``.flac``
reaches the FLAC reader and is recorded as malformed. The extension decides
which reader is asked; the reader decides what the file actually is.
"""

from __future__ import annotations

import hashlib
import unicodedata
from typing import TYPE_CHECKING

from trackledger.catalogue.formats import Container, support_for
from trackledger.catalogue.readers import flac, mp3, mp4
from trackledger.catalogue.readers.base import (
    MAX_ARTWORK_BYTES,
    ArtworkObservation,
    FileObservation,
)
from trackledger.logging import get_logger
from trackledger.persistence.catalogue import ParseStatus

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

__all__ = [
    "CATALOGUE_READER_VERSION",
    "MAX_ARTWORK_BYTES",
    "OBSERVER_VERSION",
    "ArtworkObservation",
    "FileChangedDuringReadError",
    "FileObservation",
    "normalise_text",
    "observe_file",
]

_logger = get_logger(__name__)

#: Version recorded for an observation that belongs to no format's reader — a
#: file that could not be opened at all, or one whose extension this release
#: does not read. Per-format versions live in
#: :data:`trackledger.catalogue.formats.SUPPORTED_FORMATS`.
CATALOGUE_READER_VERSION = "0.2.5"

#: Retained name for the generic version, for callers that predate per-format
#: reader versions. Prefer
#: :func:`trackledger.catalogue.formats.reader_version_for`, which answers the
#: question that actually matters: what version *this file's format* requires.
OBSERVER_VERSION = CATALOGUE_READER_VERSION

#: Which reader handles which container. The registry maps an extension to a
#: container; this maps a container to the code that reads it.
_READERS: dict[Container, Callable[..., None]] = {
    Container.MP3: mp3.read,
    Container.FLAC: flac.read,
    Container.MP4: mp4.read,
}

#: Read size for hashing. Large enough to be efficient, small enough that a
#: worker's memory does not scale with file size.
_CHUNK_BYTES = 1024 * 1024


class FileChangedDuringReadError(Exception):
    """The file changed while it was being read; the observation is void."""


def normalise_text(value: str | None) -> str | None:
    """Casefolded, NFC-normalised, whitespace-collapsed form, for searching.

    Deliberately lossy, and deliberately stored *alongside* the original rather
    than instead of it (CAT-03).
    """
    if value is None:
        return None
    collapsed = " ".join(unicodedata.normalize("NFC", value).split())
    return collapsed.casefold() or None


def observe_file(
    path: Path,
    *,
    expected_size: int | None = None,
    expected_mtime_ns: int | None = None,
    read_artwork: bool = True,
) -> FileObservation:
    """Read ``path`` once and return everything recorded about it.

    Args:
        path: The file, opened read-only.
        expected_size: Size seen during traversal, re-checked afterwards.
        expected_mtime_ns: Modification time seen during traversal, re-checked.
        read_artwork: Whether to extract embedded images.

    Raises:
        FileChangedDuringReadError: If size or mtime moved during the read. The
            caller should skip the file and pick it up on the next scan.
        OSError: If the file cannot be opened or read.
    """
    before = path.stat()
    digest, size = _hash_file(path)
    after = path.stat()

    if before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns:
        raise FileChangedDuringReadError(
            f"{path.name} changed while being read; discarding the observation"
        )
    if expected_size is not None and expected_size != size:
        raise FileChangedDuringReadError(f"{path.name} size changed since traversal")
    if expected_mtime_ns is not None and expected_mtime_ns != after.st_mtime_ns:
        raise FileChangedDuringReadError(f"{path.name} mtime changed since traversal")

    observation = FileObservation(
        sha256=digest,
        size_bytes=size,
        mtime_ns=after.st_mtime_ns,
        inode=getattr(after, "st_ino", None),
        parse_status=ParseStatus.OK,
        observer_version=CATALOGUE_READER_VERSION,
    )

    support = support_for(path.suffix)
    if support is None:
        observation.parse_status = ParseStatus.UNSUPPORTED_FORMAT
        return observation

    # The version stored is the one this format currently requires, which is
    # what makes an unchanged file re-readable when its reader improves.
    observation.observer_version = support.reader_version

    reader = _READERS.get(support.container)
    if reader is None:  # pragma: no cover - the registry and _READERS agree
        observation.parse_status = ParseStatus.UNSUPPORTED_FORMAT
        observation.parse_error = f"No reader for container {support.container}."
        return observation

    reader(path, observation, read_artwork=read_artwork)
    if observation.parse_status is not ParseStatus.OK:
        _logger.info(
            "file_not_parsed",
            path=path.name,
            format=support.label,
            parse_status=observation.parse_status.value,
            detail=observation.parse_error,
        )
    return observation


def _hash_file(path: Path) -> tuple[str, int]:
    """Stream the file, returning its SHA-256 and size.

    Streamed rather than read whole: a worker's memory must not scale with the
    size of the largest file in the library.
    """
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK_BYTES):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size
