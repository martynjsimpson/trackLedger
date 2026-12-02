"""The MP3 encoded-payload rule.

``mp3-frames`` **v1**: the SHA-256 of every MPEG audio frame, in file order,
starting after any leading ID3v2 tag and ending before any trailing ID3v1,
APEv2 or Lyrics3v2 tag — **excluding a leading Xing, Info or VBRI header
frame**.

Three parts of that sentence were decisions.

**Why the VBR header frame is excluded.** A Xing, Info or VBRI frame is a real
MPEG frame structurally, and carries no audio: its data area holds a frame
count, a byte count and a seek table so that a player can seek in a
variable-bitrate stream. It is metadata that happens to live inside the audio.
Several taggers rewrite it — the LAME tag records the encoder's delay and
padding, and tools that alter the file's length update the seek table — so a
digest that included it would change when nothing about the audio had. It is
excluded, and its presence is recorded in the detail so the exclusion is
visible rather than implied.

**Why the frame walk is strict but not brittle.** Real files carry stray bytes:
a truncated tag nobody cleaned up, a partially-overwritten frame, junk a
20-year-old ripper left behind. The walk resynchronises past a bounded amount
of such garbage and records how much it skipped. Beyond
:data:`~trackledger.analysis.payload.base.MAX_RESYNC_BYTES` it gives up, because
at that point the frame boundaries are a guess and a guessed payload hash is
worse than none.

**Why free-format and reserved bitrates are refused.** A free-format stream
declares no bitrate, so a frame's length cannot be computed from its header,
only inferred from where the next sync happens to be. That inference is exactly
the kind of thing that silently produces a confident wrong answer, so these
files are reported unsupported instead.
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, BinaryIO

from trackledger.analysis.payload.base import (
    MAX_RESYNC_BYTES,
    READ_CHUNK_BYTES,
    PayloadResult,
    PayloadUncertainError,
    PayloadUnsupportedError,
    id3v2_length,
    trailing_tag_offset,
)
from trackledger.catalogue.formats import AudioCodec

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["ALGORITHM", "VERSION", "extract"]

ALGORITHM = "mp3-frames"
VERSION = "v1"

#: MPEG version identifiers, from bits 4-3 of the second header byte.
_MPEG1, _MPEG2, _MPEG25 = 3, 2, 0

#: Bitrates in kbps, indexed by [version group][layer][bitrate index].
#: Index 0 is free-format and index 15 is reserved; both are refused, so both
#: are recorded as 0 here and checked before use.
_BITRATES: dict[tuple[int, int], tuple[int, ...]] = {
    # MPEG 1
    (1, 1): (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448, 0),
    (1, 2): (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384, 0),
    (1, 3): (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0),
    # MPEG 2 and 2.5
    (2, 1): (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256, 0),
    (2, 2): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0),
    (2, 3): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0),
}

#: Sample rates in Hz, indexed by [version][sample rate index].
_SAMPLE_RATES: dict[int, tuple[int, ...]] = {
    _MPEG1: (44100, 48000, 32000, 0),
    _MPEG2: (22050, 24000, 16000, 0),
    _MPEG25: (11025, 12000, 8000, 0),
}

#: Samples per frame, by (version, layer).
_SAMPLES_PER_FRAME: dict[tuple[int, int], int] = {
    (_MPEG1, 1): 384,
    (_MPEG1, 2): 1152,
    (_MPEG1, 3): 1152,
    (_MPEG2, 1): 384,
    (_MPEG2, 2): 1152,
    (_MPEG2, 3): 576,
    (_MPEG25, 1): 384,
    (_MPEG25, 2): 1152,
    (_MPEG25, 3): 576,
}

#: Markers a VBR header frame carries in its data area.
_VBR_MARKERS = (b"Xing", b"Info", b"VBRI")


class _Frame:
    """One parsed MPEG frame header."""

    __slots__ = ("channels", "layer", "length", "sample_rate", "version")

    def __init__(self, *, version: int, layer: int, length: int, sample_rate: int, channels: int):
        self.version = version
        self.layer = layer
        self.length = length
        self.sample_rate = sample_rate
        self.channels = channels


def _parse_header(header: bytes) -> _Frame | None:
    """Parse four bytes as an MPEG audio frame header, or return ``None``.

    ``None`` means "these four bytes are not a frame header", which is the
    normal answer while resynchronising. Anything structurally a header but
    unusable — free format, a reserved value — raises instead, because that is
    a real file this rule cannot describe rather than a byte position to skip.
    """
    if len(header) < 4 or header[0] != 0xFF or (header[1] & 0xE0) != 0xE0:
        return None

    version = (header[1] >> 3) & 0x03
    if version == 1:  # reserved
        return None
    layer_bits = (header[1] >> 1) & 0x03
    if layer_bits == 0:  # reserved
        return None
    layer = 4 - layer_bits

    bitrate_index = (header[2] >> 4) & 0x0F
    sample_rate_index = (header[2] >> 2) & 0x03
    if sample_rate_index == 3:  # reserved
        return None

    group = 1 if version == _MPEG1 else 2
    bitrate_kbps = _BITRATES[(group, layer)][bitrate_index]
    sample_rate = _SAMPLE_RATES[version][sample_rate_index]
    if sample_rate == 0:  # pragma: no cover - index 3 is rejected above
        return None
    if bitrate_index == 0:
        raise PayloadUnsupportedError(
            "free-format MPEG audio declares no bitrate, so frame lengths cannot be "
            "computed from the headers and the payload boundaries would be guesswork"
        )
    if bitrate_kbps == 0:
        return None

    padding = (header[2] >> 1) & 0x01
    channels = 1 if ((header[3] >> 6) & 0x03) == 3 else 2
    samples = _SAMPLES_PER_FRAME[(version, layer)]

    # The standard frame-length formula: bytes per frame is the bitrate times
    # the frame's duration, plus a padding slot. Layer 1's slot is four bytes.
    if layer == 1:
        length = ((12 * bitrate_kbps * 1000) // sample_rate + padding) * 4
    else:
        length = (samples // 8) * bitrate_kbps * 1000 // sample_rate + padding

    if length < 8:
        return None
    return _Frame(
        version=version,
        layer=layer,
        length=length,
        sample_rate=sample_rate,
        channels=channels,
    )


def _is_vbr_header_frame(handle: BinaryIO, offset: int, frame: _Frame) -> str | None:
    """Which VBR header a frame carries, or ``None``.

    Located by searching the frame's own data rather than by computing the side
    information size from the version and channel mode. The computed offset is
    the documented position, and the search finds it in files where a tagger
    wrote the frame slightly differently — which, in a collection assembled
    over twenty years, happens.
    """
    handle.seek(offset)
    data = handle.read(min(frame.length, 64))
    for marker in _VBR_MARKERS:
        index = data.find(marker, 4)
        # Within the header and side information, never deep in audio data.
        if 0 <= index <= 40:
            return marker.decode("ascii")
    return None


def extract(path: Path, *, file_size: int) -> PayloadResult:
    """Hash the MPEG audio frames of ``path``.

    Raises:
        PayloadUncertainError: The frame walk could not establish the boundaries.
        PayloadUnsupportedError: The stream is free-format.
        OSError: The file could not be read.
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        audio_start = id3v2_length(handle)
        audio_end, trailing = trailing_tag_offset(handle, file_size)
        if audio_end <= audio_start:
            raise PayloadUncertainError(
                "no audio between the leading and trailing metadata tags; "
                f"ID3v2 ends at {audio_start} and the audio region ends at {audio_end}"
            )

        offset = audio_start
        frames = 0
        payload_bytes = 0
        skipped = 0
        resyncs = 0
        vbr_header: str | None = None
        first_frame_offset: int | None = None
        sample_rate: int | None = None
        channels: int | None = None
        buffer = b""
        buffer_at = offset

        while offset < audio_end:
            # Refill the window. Four bytes is a header; a frame can be up to
            # about 2 KB, so a 1 MiB window amortises the reads heavily.
            if offset - buffer_at + 4 > len(buffer):
                handle.seek(offset)
                buffer = handle.read(min(READ_CHUNK_BYTES, audio_end - offset))
                buffer_at = offset
                if len(buffer) < 4:
                    break

            index = offset - buffer_at
            frame = _parse_header(buffer[index : index + 4])
            if frame is None:
                # Not a header here. Step forward a byte and try again, within
                # the resynchronisation budget.
                skipped += 1
                if skipped > MAX_RESYNC_BYTES:
                    raise PayloadUncertainError(
                        f"gave up after skipping {skipped} bytes looking for MPEG frames; "
                        f"{frames} frames were found, and the frame boundaries of the rest "
                        "cannot be established"
                    )
                if frames:
                    resyncs += 1
                offset += 1
                continue

            if offset + frame.length > audio_end:
                # The last frame is cut short by the trailing tag boundary or
                # by the end of the file. Common in truncated downloads, and
                # the frame is not whole, so it is not hashed.
                break

            if first_frame_offset is None:
                first_frame_offset = offset
                sample_rate = frame.sample_rate
                channels = frame.channels
                vbr_header = _is_vbr_header_frame(handle, offset, frame)
                if vbr_header is not None:
                    # Metadata inside the audio stream. Excluded, so retagging
                    # or rewriting the seek table does not change the digest.
                    offset += frame.length
                    continue

            if offset - buffer_at + frame.length > len(buffer):
                handle.seek(offset)
                chunk = handle.read(frame.length)
                if len(chunk) != frame.length:  # pragma: no cover - bounded above
                    break
            else:
                start = offset - buffer_at
                chunk = buffer[start : start + frame.length]

            digest.update(chunk)
            frames += 1
            payload_bytes += frame.length
            offset += frame.length

    if frames == 0:
        raise PayloadUncertainError(
            "no complete MPEG audio frame was found; this is not usable MP3 audio"
        )
    # A handful of frames is roughly a tenth of a second. A file that short is
    # either damaged or is not music, and either way its payload hash would be
    # a collision waiting to happen.
    if frames < 4:
        raise PayloadUncertainError(
            f"only {frames} MPEG frames were found, which is too little audio to identify a file by"
        )

    return PayloadResult(
        algorithm=ALGORITHM,
        version=VERSION,
        codec=AudioCodec.MP3,
        digest=digest.hexdigest(),
        payload_bytes=payload_bytes,
        comparison_domain=f"{ALGORITHM}:{VERSION}:{AudioCodec.MP3.value}",
        detail={
            "frames": frames,
            "first_frame_offset": first_frame_offset,
            "audio_region": [audio_start, audio_end],
            "sample_rate_hz": sample_rate,
            "channels": channels,
            "vbr_header_frame": vbr_header,
            "vbr_header_excluded": vbr_header is not None,
            "trailing_tags": trailing,
            "leading_id3v2_bytes": audio_start,
            "bytes_skipped_resynchronising": skipped,
            "resynchronisations": resyncs,
            "limitations": [
                "A rewritten Xing, Info or VBRI header does not change this digest, "
                "because that frame is excluded. A re-encode does change it.",
                "Identical encoded audio is not identical decoded audio, and is not "
                "evidence that either file may be removed.",
            ],
        },
    )
