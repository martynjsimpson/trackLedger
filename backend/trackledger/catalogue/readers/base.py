"""The shared contract every format reader fills in.

A reader is handed an open-able path and a :class:`FileObservation` that already
carries the file's identity — hash, size, mtime — and fills in what reading its
metadata revealed. It returns nothing and raises nothing: a failure is recorded
on the observation, because CAT-02 requires "explicit errors rather than silent
omissions" and a reader that raises would turn one awkward file into a failed
scan.

The contract is deliberately shared rather than per-format. Three formats
produce three native metadata vocabularies, and the catalogue's job is to record
each as it was found *and* to answer "what is the artist" across all of them.
Those pull in opposite directions, so both are stored: ``raw_frames`` keeps the
native entries with their original keys and multiplicity, and the normalised
columns beside it exist for search. The lossy one is never the only copy
(CAT-03).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from trackledger.persistence.catalogue import ParseStatus

__all__ = [
    "MAX_ARTWORK_BYTES",
    "MULTI_VALUE_SEPARATOR",
    "ArtworkObservation",
    "FileObservation",
    "artwork_from_bytes",
    "join_values",
    "positive_float",
    "positive_int",
    "sniff_mime",
    "text_of",
]

#: Refuse to buffer an artwork image larger than this. A malformed or hostile
#: picture block can claim an enormous image; the limit is what stops that
#: exhausting a NAS's memory.
MAX_ARTWORK_BYTES = 16 * 1024 * 1024

#: How multiple values of one field are joined for the searchable column. The
#: originals keep their multiplicity in ``raw_frames``; this is the lossy
#: rendering, and it matches what release 0.2 already did for multi-value ID3
#: text frames, so an MP3's normalised columns do not change meaning.
MULTI_VALUE_SEPARATOR = "; "


@dataclass(frozen=True, slots=True)
class ArtworkObservation:
    """One embedded image, as read."""

    data: bytes
    sha256: str
    mime_type: str | None
    #: ID3/FLAC picture type, e.g. 3 for front cover. ``None`` where the format
    #: does not encode one: an MP4 ``covr`` atom carries bytes and nothing else,
    #: and asserting a front cover it never claimed would be an invention.
    picture_type: int | None
    description: str | None
    position: int
    #: Which native structure the image came from.
    source: str | None = None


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

    # -- container, codec and quality classification (0.2.5) -----------------
    #: Set only once a reader has actually identified the container. A file
    #: that failed to parse leaves these ``None`` rather than claiming the
    #: container its extension advertised.
    container: str | None = None
    audio_codec: str | None = None
    lossless: bool | None = None
    bit_depth: int | None = None
    bitrate_source: str | None = None

    tags: dict[str, str | None] = field(default_factory=dict)
    raw_frames: list[dict[str, Any]] = field(default_factory=list)
    tag_versions: list[str] = field(default_factory=list)
    has_tags: bool = False
    artwork: list[ArtworkObservation] = field(default_factory=list)

    #: Version of the reader that produced this, per format. The scanner
    #: compares it against what the format currently requires to decide whether
    #: an otherwise-unchanged file needs re-reading.
    observer_version: str = "unknown"

    def set_tag(self, column: str, value: str | None) -> None:
        """Record a normalised value, without displacing one already found.

        First writer wins, matching release 0.2's behaviour for repeated ID3
        frames. The displaced values are not lost: every native entry reaches
        ``raw_frames`` regardless.
        """
        if value and not self.tags.get(column):
            self.tags[column] = value


def text_of(value: Any) -> str | None:
    """Render one native value as text, or ``None`` if it is empty.

    Lists are joined rather than truncated to their first element, because a
    two-artist ``ARTIST`` field means both of them.
    """
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return join_values(str(part) for part in value)
    rendered = str(value).strip()
    return rendered or None


def join_values(values: Any) -> str | None:
    """Join several values into one searchable string, dropping the empty ones."""
    parts = [str(value).strip() for value in values]
    joined = MULTI_VALUE_SEPARATOR.join(part for part in parts if part)
    return joined or None


def positive_int(value: Any, *, allow_zero: bool = False) -> int | None:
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


def positive_float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


#: Image magic numbers, checked against the bytes themselves. A declared MIME
#: type is a claim by whoever wrote the tag; these are evidence.
_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"BM", "image/bmp"),
)


def sniff_mime(data: bytes) -> str | None:
    """Identify an image from its leading bytes, or ``None`` if unrecognised.

    Used where a format declares no MIME type — an MP4 ``covr`` atom names only
    a broad image format — and as a cross-check where one is declared.
    """
    for magic, mime in _MAGIC:
        if data.startswith(magic):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def artwork_from_bytes(
    data: bytes | None,
    *,
    position: int,
    source: str,
    mime_type: str | None = None,
    picture_type: int | None = None,
    description: str | None = None,
) -> ArtworkObservation | None:
    """Build one artwork observation, refusing anything implausibly large.

    Returns ``None`` for an empty or oversized image. The bytes are hashed as
    they were found and never re-encoded: the asset store is content-addressed,
    which is what deduplicates the same cover across an album — and, from
    0.2.5, across formats.
    """
    if not data:
        return None
    if len(data) > MAX_ARTWORK_BYTES:
        return None
    payload = bytes(data)
    # The declared type is preferred when present, since it is what the file
    # claims, but a sniffed type is better than none at all.
    declared = (mime_type or "").strip() or None
    return ArtworkObservation(
        data=payload,
        sha256=hashlib.sha256(payload).hexdigest(),
        mime_type=declared or sniff_mime(payload),
        picture_type=picture_type,
        description=(description or "").strip() or None,
        position=position,
        source=source,
    )
