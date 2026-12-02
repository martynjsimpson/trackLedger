"""The shared contract every encoded-payload extractor fills in.

An extractor is handed a path and returns the SHA-256 of that file's **encoded
audio**, with its metadata structures excluded, under an explicitly versioned
and codec-specific rule. Two files with the same audio and different tags
produce the same digest; two files with different audio do not.

Three rules, and all three exist because the obvious implementation of each is
wrong:

**A payload hash is comparable only within its own domain.** The same bytes
hashed by two different algorithms, or two different codecs' payloads that
happen to collide, are not evidence of anything. Every result therefore carries
its algorithm, its version and a :attr:`PayloadResult.comparison_domain`, and
the grouping code puts the domain in the group key — so an incomparable pair
cannot be grouped, rather than merely being checked for.

**It fails closed.** A frame walk that desynchronises, a sample table that
contradicts itself, a codec nobody here understands, a truncated file: each
raises, and the caller records that the evidence could not be obtained. It never
returns a hash of "most of" a file. A partial hash would look exactly like a
successful one and would group files that share nothing.

**It never re-encodes.** The digest covers bytes as the file stores them. The
architecture's warning is explicit — "do not hash arbitrary FFmpeg re-encoded
output and call it original payload" — and nothing in this package starts a
decoder.

Reading is streamed and bounded. A worker's memory must not scale with the
largest file in the library, so every extractor hashes in chunks and holds only
its parsing structures.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, BinaryIO

if TYPE_CHECKING:
    from trackledger.catalogue.formats import AudioCodec

__all__ = [
    "MAX_RESYNC_BYTES",
    "READ_CHUNK_BYTES",
    "PayloadResult",
    "PayloadUncertainError",
    "PayloadUnsupportedError",
    "hash_region",
    "read_exactly",
    "syncsafe_int",
    "trailing_tag_offset",
]

#: Streaming read size. Matches the scanner's hashing chunk.
READ_CHUNK_BYTES = 1024 * 1024

#: How much garbage an MP3 frame walk may skip in total before the file is
#: declared unparseable. Real files from real taggers carry stray bytes between
#: frames; a file that needs more skipping than this is one whose frame
#: boundaries we cannot claim to know.
MAX_RESYNC_BYTES = 64 * 1024


class PayloadUncertainError(Exception):
    """The payload boundaries could not be established with confidence.

    Raised rather than returning a partial digest. A hash of an uncertain
    region is indistinguishable from a hash of a correct one, which makes it
    worse than no hash at all.
    """


class PayloadUnsupportedError(Exception):
    """This file's codec or container variant has no payload rule here.

    Distinct from :class:`PayloadUncertainError`: nothing is wrong with the file, and
    nothing will change by trying again. A DRM-protected MP4 and a video track
    are both this. Reported so coverage gaps are visible rather than looking
    like failures.
    """


@dataclass(frozen=True, slots=True)
class PayloadResult:
    """One file's encoded-audio payload hash, with everything needed to read it."""

    #: The rule that produced it, e.g. ``mp3-frames``.
    algorithm: str
    #: Bumped when the rule's meaning changes. Stored with the evidence, so a
    #: change invalidates exactly the rows it should.
    version: str
    #: The codec whose payload this is.
    codec: AudioCodec
    #: Hex SHA-256 of the extracted payload.
    digest: str
    #: Bytes covered by the digest.
    payload_bytes: int
    #: What this digest may be compared with. Two results with different
    #: domains are never grouped together.
    comparison_domain: str
    #: Measurements and limitations: frame counts, offsets, exclusions,
    #: anything that affects how the digest should be read later.
    detail: dict[str, Any] = field(default_factory=dict)


def read_exactly(handle: BinaryIO, count: int, *, what: str) -> bytes:
    """Read exactly ``count`` bytes, or raise.

    A short read in the middle of a structure means the file is truncated, and
    a parser that quietly accepts a short read computes a digest for something
    it did not actually see.
    """
    data = handle.read(count)
    if len(data) != count:
        raise PayloadUncertainError(
            f"file ended while reading {what}: wanted {count} bytes, got {len(data)}"
        )
    return data


def syncsafe_int(data: bytes) -> int:
    """Decode an ID3v2 syncsafe integer: seven bits per byte.

    ID3 sizes are syncsafe so that a size can never contain a byte that looks
    like a frame sync. Reading one as a plain big-endian integer is a classic
    way to land the audio-start offset in the wrong place.
    """
    value = 0
    for byte in data:
        value = (value << 7) | (byte & 0x7F)
    return value


def id3v2_length(handle: BinaryIO) -> int:
    """Length of a leading ID3v2 tag, or 0 if there is none.

    Leaves the handle where it found it.
    """
    start = handle.tell()
    try:
        header = handle.read(10)
        if len(header) < 10 or header[:3] != b"ID3":
            return 0
        size = syncsafe_int(header[6:10])
        flags = header[5]
        # A footer is present when bit 4 of the flags is set, and it is another
        # ten bytes beyond the declared size.
        footer = 10 if flags & 0x10 else 0
        return 10 + size + footer
    finally:
        handle.seek(start)


def trailing_tag_offset(handle: BinaryIO, file_size: int) -> tuple[int, list[str]]:
    """Where the audio ends, and which trailing tags were found.

    Three tags get appended to the end of audio files, and all three are
    metadata that must be excluded from a payload hash, or retagging a file
    would change its "audio" digest:

    - **ID3v1** — exactly 128 bytes, beginning ``TAG``.
    - **APEv2** — a 32-byte footer beginning ``APETAGEX`` whose size field
      covers the tag but, by the specification, not the footer itself.
    - **Lyrics3v2** — ends with ``LYRICS200`` preceded by a six-digit decimal
      length that excludes the trailing keyword and the length field.

    They stack: a file may carry all three. Found from the end inwards, which
    is the only direction in which they can be identified.
    """
    found: list[str] = []
    end = file_size

    # Worth doing more than once: APE sits before ID3v1, and Lyrics3 before
    # both, so one pass could stop at the first and miss the rest.
    for _ in range(4):
        if end >= 128:
            handle.seek(end - 128)
            if handle.read(3) == b"TAG":
                # Guard against a false positive: an ID3v1 tag is the last
                # thing in a file, so this is only reached on the first pass.
                end -= 128
                found.append("id3v1")
                continue
        if end >= 32:
            handle.seek(end - 32)
            footer = handle.read(32)
            if footer[:8] == b"APETAGEX":
                size = int.from_bytes(footer[12:16], "little")
                if 32 <= size <= end:
                    end -= size
                    found.append("apev2")
                    continue
        if end >= 15:
            handle.seek(end - 15)
            tail = handle.read(15)
            if tail[6:] == b"LYRICS200":
                try:
                    size = int(tail[:6].decode("ascii"))
                except (UnicodeDecodeError, ValueError):
                    size = -1
                if 0 < size <= end - 15:
                    end -= size + 15
                    found.append("lyrics3v2")
                    continue
        break

    if end <= 0:
        raise PayloadUncertainError("the file is nothing but trailing metadata tags")
    return end, found


def hash_region(handle: BinaryIO, start: int, end: int) -> tuple[str, int]:
    """SHA-256 of ``[start, end)``, read in bounded chunks.

    Streamed rather than read whole: a 500 MB lossless file must not become 500
    MB of worker memory.
    """
    if end <= start:
        raise PayloadUncertainError(f"empty payload region: {start}..{end}")
    digest = hashlib.sha256()
    handle.seek(start)
    remaining = end - start
    while remaining > 0:
        chunk = handle.read(min(READ_CHUNK_BYTES, remaining))
        if not chunk:
            raise PayloadUncertainError(
                f"file ended {remaining} bytes before the payload region did; it is truncated"
            )
        digest.update(chunk)
        remaining -= len(chunk)
    return digest.hexdigest(), end - start
