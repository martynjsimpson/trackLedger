"""The FLAC encoded-payload rule.

``flac-frames`` **v1**: the SHA-256 of the FLAC audio frames — everything after
the last metadata block — ending before any trailing ID3v1, APEv2 or Lyrics3v2
tag.

FLAC is the easy one of the three, because the format puts all its metadata in
a declared, length-prefixed chain at the front. Walking it to the last-block
flag gives the audio start exactly, with no searching and no inference. Two
details still matter:

**A FLAC file can begin with an ID3v2 tag.** It should not — the format has
Vorbis comments and the specification has no place for ID3 — but taggers
written for MP3 do it anyway, and a library assembled over twenty years
contains them. Mutagen reads them; so does this.

**STREAMINFO's MD5 is recorded but is not the decoded evidence.** STREAMINFO
carries the MD5 of the *unencoded* audio, which is tantalisingly close to a
free decoded-audio hash. It is a claim made by whoever encoded the file, not a
measurement made here, and some encoders write zeros. It is recorded in the
detail as corroboration, and
:mod:`trackledger.analysis.decoded` computes the real thing by decoding.
"""

from __future__ import annotations

import struct
from typing import TYPE_CHECKING

from trackledger.analysis.payload.base import (
    PayloadResult,
    PayloadUncertainError,
    hash_region,
    id3v2_length,
    read_exactly,
    trailing_tag_offset,
)
from trackledger.catalogue.formats import AudioCodec

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["ALGORITHM", "VERSION", "extract"]

ALGORITHM = "flac-frames"
VERSION = "v1"

_STREAMINFO = 0
#: FLAC caps a metadata block at 2^24 - 1 bytes, which the 24-bit length field
#: makes structural rather than a policy.
_MAX_BLOCK_BYTES = (1 << 24) - 1
#: A file with more metadata blocks than this is not a FLAC file we understand.
#: The format permits many; real files have a handful.
_MAX_BLOCKS = 1024


def _parse_streaminfo(data: bytes) -> dict[str, object]:
    """Decode a STREAMINFO block.

    The interesting fields are packed across a 64-bit big-endian word: sample
    rate in 20 bits, channels in 3, bits per sample in 5, total samples in 36.
    Reading them as bytes would be wrong at every boundary.
    """
    if len(data) < 34:
        raise PayloadUncertainError(f"STREAMINFO is {len(data)} bytes; the format requires 34")
    packed = struct.unpack(">Q", data[10:18])[0]
    sample_rate = (packed >> 44) & 0xFFFFF
    channels = ((packed >> 41) & 0x07) + 1
    bits_per_sample = ((packed >> 36) & 0x1F) + 1
    total_samples = packed & 0xFFFFFFFFF
    md5 = data[18:34].hex()
    return {
        "sample_rate_hz": sample_rate or None,
        "channels": channels,
        "bit_depth": bits_per_sample,
        "total_samples": total_samples or None,
        # All-zero means the encoder declined to record it, which is permitted.
        # Reporting 32 zero bytes as a hash would be reporting absence as data.
        "declared_unencoded_md5": None if md5 == "0" * 32 else md5,
    }


def extract(path: Path, *, file_size: int) -> PayloadResult:
    """Hash the FLAC audio frames of ``path``.

    Raises:
        PayloadUncertainError: The marker is absent, the block chain is malformed,
            or the file is truncated.
        OSError: The file could not be read.
    """
    with path.open("rb") as handle:
        leading_id3 = id3v2_length(handle)
        handle.seek(leading_id3)
        if read_exactly(handle, 4, what="the fLaC stream marker") != b"fLaC":
            raise PayloadUncertainError(
                "the fLaC stream marker is absent, so this is not FLAC audio however "
                "the file is named"
            )

        blocks: list[dict[str, object]] = []
        streaminfo: dict[str, object] | None = None
        seen_types: list[int] = []

        for _ in range(_MAX_BLOCKS):
            header = read_exactly(handle, 4, what="a metadata block header")
            is_last = bool(header[0] & 0x80)
            block_type = header[0] & 0x7F
            length = int.from_bytes(header[1:4], "big")
            if length > _MAX_BLOCK_BYTES:  # pragma: no cover - structurally impossible
                raise PayloadUncertainError(f"metadata block declares {length} bytes")

            seen_types.append(block_type)
            if block_type == _STREAMINFO:
                streaminfo = _parse_streaminfo(read_exactly(handle, length, what="STREAMINFO"))
            else:
                # Skipped rather than read: a 2 MB PICTURE block has nothing to
                # contribute to an audio payload hash.
                handle.seek(length, 1)
            blocks.append({"type": block_type, "bytes": length})
            if is_last:
                break
        else:
            raise PayloadUncertainError(
                f"more than {_MAX_BLOCKS} metadata blocks with no last-block flag; "
                "the block chain is malformed"
            )

        if streaminfo is None:
            raise PayloadUncertainError(
                "no STREAMINFO block; the format requires it first, so the audio "
                "properties cannot be established"
            )

        audio_start = handle.tell()
        audio_end, trailing = trailing_tag_offset(handle, file_size)
        if audio_end <= audio_start:
            raise PayloadUncertainError(
                "no audio after the metadata blocks; the file is metadata only or truncated"
            )

        digest, payload_bytes = hash_region(handle, audio_start, audio_end)

    return PayloadResult(
        algorithm=ALGORITHM,
        version=VERSION,
        codec=AudioCodec.FLAC,
        digest=digest,
        payload_bytes=payload_bytes,
        comparison_domain=f"{ALGORITHM}:{VERSION}:{AudioCodec.FLAC.value}",
        detail={
            "audio_region": [audio_start, audio_end],
            "metadata_blocks": blocks,
            "leading_id3v2_bytes": leading_id3,
            "trailing_tags": trailing,
            **streaminfo,
            "limitations": [
                "Re-encoding the same audio at a different FLAC compression level "
                "changes this digest, because the stored frames differ. Decoded-audio "
                "comparison is what sees through that.",
                "STREAMINFO's declared MD5 is the encoder's claim about the unencoded "
                "audio, not a measurement made here.",
            ],
        },
    )
