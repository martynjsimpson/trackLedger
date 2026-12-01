"""Observing a single file: hash, tags and technical properties.

One read produces everything release 0.2 records about a file. The file is
opened read-only and never modified — this module contains no write, no rename
and no `os.utime`, and the automated safety tests assert the library's bytes are
unchanged after a full scan.

Two details worth knowing:

**Identity is verified either side of the read.** A file can change while it is
being hashed, especially on a NAS with other software running. If size or mtime
differ after the read, the observation is discarded rather than stored, because
a hash that covers two different states of a file describes neither
(``TECHNICAL_ARCHITECTURE.md`` §6.2).

**Parse failures are recorded, not dropped.** CAT-02 requires "explicit errors
rather than silent omissions". A file that Mutagen cannot read still produces a
revision, carrying its hash and the reason the metadata is missing.

Technical properties come from Mutagen's reading of the MPEG frame headers,
not from tags — which is what "bitrate is measured from audio" means. See
[ADR-0009](../../../docs/adr/0009-no-ffmpeg-in-release-0-2.md).
"""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from trackledger.logging import get_logger
from trackledger.persistence.catalogue import ParseStatus

__all__ = [
    "OBSERVER_VERSION",
    "ArtworkObservation",
    "FileObservation",
    "normalise_text",
    "observe_file",
]

_logger = get_logger(__name__)

#: Bumped when the meaning of anything this module produces changes, so a later
#: improvement can identify observations worth redoing.
OBSERVER_VERSION = "0.2.0"

#: Read size for hashing. Large enough to be efficient, small enough that a
#: worker's memory does not scale with file size.
_CHUNK_BYTES = 1024 * 1024

#: Refuse to buffer an artwork image larger than this. A malformed or hostile
#: ID3 frame can claim an enormous picture; the limit is what stops that
#: exhausting a NAS's memory.
MAX_ARTWORK_BYTES = 16 * 1024 * 1024

#: Tag fields copied into typed columns. Everything else still reaches
#: ``raw_frames``; this is only the subset that gets its own column.
_TEXT_FRAMES: dict[str, str] = {
    "TPE1": "artist",
    "TIT2": "title",
    "TALB": "album",
    "TPE2": "album_artist",
    "TCON": "genre",
    "TDRC": "year",
    "TYER": "year",
    "TRCK": "track_number",
    "TPOS": "disc_number",
    "TBPM": "bpm",
    "TKEY": "musical_key",
}


@dataclass(frozen=True, slots=True)
class ArtworkObservation:
    """One embedded image, as read."""

    data: bytes
    sha256: str
    mime_type: str | None
    picture_type: int | None
    description: str | None
    position: int


@dataclass
class FileObservation:
    """Everything observed about a file in one read."""

    sha256: str
    size_bytes: int
    mtime_ns: int
    inode: int | None
    parse_status: ParseStatus
    parse_error: str | None = None

    duration_seconds: float | None = None
    bitrate_bps: int | None = None
    bitrate_mode: str | None = None
    sample_rate_hz: int | None = None
    channels: int | None = None
    codec: str | None = None

    tags: dict[str, str | None] = field(default_factory=dict)
    raw_frames: list[dict[str, Any]] = field(default_factory=list)
    tag_versions: list[str] = field(default_factory=list)
    has_tags: bool = False
    artwork: list[ArtworkObservation] = field(default_factory=list)

    observer_version: str = OBSERVER_VERSION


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
    )

    if path.suffix.lower() != ".mp3":
        observation.parse_status = ParseStatus.UNSUPPORTED_FORMAT
        return observation

    _read_metadata(path, observation, read_artwork=read_artwork)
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


def _read_metadata(path: Path, observation: FileObservation, *, read_artwork: bool) -> None:
    """Populate tags, technical properties and artwork. Never raises."""
    try:
        from mutagen import MutagenError
        from mutagen.mp3 import MP3
    except ImportError as exc:  # pragma: no cover - mutagen is a hard dependency
        observation.parse_status = ParseStatus.UNREADABLE
        observation.parse_error = f"mutagen unavailable: {exc}"
        return

    # An untagged file is not an error: MP3() returns with tags=None, and the
    # technical properties are still worth having.
    try:
        audio = MP3(path)  # type: ignore[no-untyped-call]
    except MutagenError as exc:
        observation.parse_status = ParseStatus.MALFORMED
        observation.parse_error = f"{type(exc).__name__}: {exc}"
        return
    except Exception as exc:
        observation.parse_status = ParseStatus.MALFORMED
        observation.parse_error = f"{type(exc).__name__}: {exc}"
        return

    _read_technical_properties(audio, observation)

    tags = getattr(audio, "tags", None)
    if tags is None:
        observation.has_tags = False
        return

    observation.has_tags = True
    _read_tag_versions(tags, observation)
    _read_frames(tags, observation, read_artwork=read_artwork)


def _read_technical_properties(audio: Any, observation: FileObservation) -> None:
    """Copy the MPEG frame-header values. Measured from audio, not from tags."""
    info = getattr(audio, "info", None)
    if info is None:
        return

    observation.duration_seconds = _positive_float(getattr(info, "length", None))
    observation.bitrate_bps = _positive_int(getattr(info, "bitrate", None))
    observation.sample_rate_hz = _positive_int(getattr(info, "sample_rate", None))
    observation.channels = _positive_int(getattr(info, "channels", None))

    mode = getattr(info, "bitrate_mode", None)
    if mode is not None:
        # mutagen's BitrateMode.UNKNOWN has `.name is None`, so reading `.name`
        # alone silently discards the one value that is always present. Derive
        # it from the repr instead: "unknown" is a real answer, not a missing
        # one, and CAT-04 requires distinguishing the two.
        name = getattr(mode, "name", None) or str(mode).rsplit(".", 1)[-1]
        observation.bitrate_mode = str(name).lower() or None

    layer = getattr(info, "layer", None)
    version = getattr(info, "version", None)
    if layer is not None and version is not None:
        observation.codec = f"mp3-mpeg{version}-layer{layer}"
    else:
        observation.codec = "mp3"


def _read_tag_versions(tags: Any, observation: FileObservation) -> None:
    version = getattr(tags, "version", None)
    if isinstance(version, tuple):
        observation.tag_versions.append("ID3v" + ".".join(str(part) for part in version[:2]))


def _read_frames(tags: Any, observation: FileObservation, *, read_artwork: bool) -> None:
    """Capture every frame, typed where known and raw always.

    The raw capture is the point: CAT-03 requires preserving unknown and custom
    frames with their multiplicity, because a DJ's library is full of them and
    discarding one is a silent loss of the owner's own data.
    """
    position = 0
    for key, frame in _iter_frames(tags):
        frame_id = key.split(":")[0]

        if frame_id == "APIC":
            if read_artwork:
                artwork = _read_artwork_frame(frame, position)
                if artwork is not None:
                    observation.artwork.append(artwork)
                    position += 1
            observation.raw_frames.append(
                {
                    "id": frame_id,
                    "key": key,
                    "kind": "picture",
                    "mime": getattr(frame, "mime", None),
                    "picture_type": _picture_type(frame),
                    "description": getattr(frame, "desc", None),
                    "size_bytes": len(getattr(frame, "data", b"") or b""),
                }
            )
            continue

        text = _frame_text(frame)
        observation.raw_frames.append({"id": frame_id, "key": key, "value": text})

        column = _TEXT_FRAMES.get(frame_id)
        if column and text and not observation.tags.get(column):
            observation.tags[column] = text

    comment = observation.tags.get("comment")
    if comment is None:
        for entry in observation.raw_frames:
            if entry.get("id") == "COMM" and entry.get("value"):
                observation.tags["comment"] = str(entry["value"])
                break


def _iter_frames(tags: Any) -> list[tuple[str, Any]]:
    try:
        return [(str(key), tags[key]) for key in tags]
    except Exception:
        return []


def _frame_text(frame: Any) -> str | None:
    text = getattr(frame, "text", None)
    if text is None:
        value = str(frame).strip()
        return value or None
    if isinstance(text, list):
        joined = "; ".join(str(part) for part in text if str(part).strip())
        return joined or None
    return str(text).strip() or None


def _picture_type(frame: Any) -> int | None:
    raw = getattr(frame, "type", None)
    if raw is None:
        return None
    return _positive_int(getattr(raw, "value", raw), allow_zero=True)


def _read_artwork_frame(frame: Any, position: int) -> ArtworkObservation | None:
    """Extract one embedded image, refusing anything implausibly large."""
    data = getattr(frame, "data", None)
    if not data:
        return None
    if len(data) > MAX_ARTWORK_BYTES:
        _logger.warning("artwork_too_large", size_bytes=len(data), limit_bytes=MAX_ARTWORK_BYTES)
        return None
    return ArtworkObservation(
        data=bytes(data),
        sha256=hashlib.sha256(data).hexdigest(),
        mime_type=getattr(frame, "mime", None),
        picture_type=_picture_type(frame),
        description=getattr(frame, "desc", None) or None,
        position=position,
    )


def _positive_int(value: Any, *, allow_zero: bool = False) -> int | None:
    """Coerce to a positive int, or ``None``.

    ``None`` means unavailable, which CAT-04 requires be distinguishable from
    zero — so a reported zero bitrate becomes ``None`` rather than ``0``.
    """
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    if parsed < 0 or (parsed == 0 and not allow_zero):
        return None
    return parsed


def _positive_float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None
