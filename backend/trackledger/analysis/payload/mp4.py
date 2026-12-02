"""The MP4 encoded-payload rule, for AAC and ALAC.

``mp4-samples`` **v1**: the SHA-256 of the audio track's codec configuration
followed by every audio sample, in decode order, located through the sample
tables.

This is the hard one, and the reason it is hard is worth stating: an MP4 file is
not laid out as "metadata, then audio". It is a tree of boxes in which the audio
samples are scattered through one or more `mdat` regions and located only by the
offset and size tables inside `moov`. There is no byte range that *is* the audio,
so the architecture's warning applies with force here — "container headers or
arbitrary atom ranges alone are not a proof of identical audio". The only honest
payload is the samples themselves, found the way a decoder finds them.

**Why the codec configuration is hashed with the samples.** AAC samples are
meaningless without the AudioSpecificConfig that says how to decode them, and
ALAC samples without the magic cookie. Two files with identical sample bytes and
different configurations are not the same audio. Only the configuration proper
is included: the surrounding `esds` descriptor carries buffer sizes and declared
bitrates that differ between muxers for byte-identical audio, and including them
would make two identical files look different.

**What is refused, and why refusing is the right answer.** Encrypted tracks, more
than one audio track, a codec that is neither AAC nor ALAC, and any sample table
that contradicts itself. Each of those could be guessed at. A guessed payload
hash is indistinguishable from a correct one, so the file is reported as a
coverage gap and its other evidence — bytes, fingerprint, text — still applies.

**Edit lists are deliberately ignored here and recorded.** An `elst` can tell a
player to skip an encoder's priming samples. That changes what is *played*, not
what is *stored*, and this rule is about stored encoded audio. Its presence
matters to decoded comparison, so it is noted in the detail rather than acted on.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from typing import TYPE_CHECKING, BinaryIO

from trackledger.analysis.payload.base import (
    PayloadResult,
    PayloadUncertainError,
    PayloadUnsupportedError,
)
from trackledger.catalogue.formats import AudioCodec

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["ALGORITHM", "VERSION", "extract"]

ALGORITHM = "mp4-samples"
VERSION = "v1"

#: Largest `moov` box read into memory. Real ones are tens of kilobytes to a
#: few megabytes; a file claiming more is either damaged or hostile, and an
#: unbounded read of an attacker-supplied length is how a worker dies.
_MAX_MOOV_BYTES = 64 * 1024 * 1024

#: Bound on boxes walked at any one level, so a malformed tree cannot loop.
_MAX_BOXES = 100_000

#: Sample entry formats this rule understands.
_AAC_FORMATS = frozenset({b"mp4a"})
_ALAC_FORMATS = frozenset({b"alac"})
#: Formats that announce the file is encrypted. There is nothing to hash: the
#: stored bytes are ciphertext, and two encryptions of the same audio differ.
_PROTECTED_FORMATS = frozenset({b"drms", b"drmi", b"enca", b"encv", b"aavd"})

#: MPEG-4 descriptor tags inside `esds`.
_ES_DESCRIPTOR = 0x03
_DECODER_CONFIG_DESCRIPTOR = 0x04
_DECODER_SPECIFIC_INFO = 0x05


@dataclass(frozen=True, slots=True)
class _Box:
    """One box's position within its parent's payload."""

    type: bytes
    #: Offset of the box's payload, relative to the buffer it was found in.
    start: int
    #: One past the end of the payload.
    end: int


def _walk(buffer: bytes, start: int, end: int) -> list[_Box]:
    """List the boxes directly inside ``buffer[start:end]``.

    Handles both the 64-bit extended size and the "runs to the end of its
    parent" size of zero. A box that claims to end outside its parent is a
    malformed tree, not something to clamp quietly: clamping would silently
    truncate whatever came after it.
    """
    boxes: list[_Box] = []
    offset = start
    for _ in range(_MAX_BOXES):
        if offset + 8 > end:
            break
        size = int.from_bytes(buffer[offset : offset + 4], "big")
        box_type = buffer[offset + 4 : offset + 8]
        header = 8
        if size == 1:
            if offset + 16 > end:
                raise PayloadUncertainError(
                    f"box '{_name(box_type)}' declares a 64-bit size it lacks"
                )
            size = int.from_bytes(buffer[offset + 8 : offset + 16], "big")
            header = 16
        elif size == 0:
            size = end - offset
        if size < header:
            raise PayloadUncertainError(
                f"box '{_name(box_type)}' declares {size} bytes, less than its own header"
            )
        if offset + size > end:
            raise PayloadUncertainError(
                f"box '{_name(box_type)}' claims to end beyond its parent; the box tree "
                "is malformed"
            )
        boxes.append(_Box(type=box_type, start=offset + header, end=offset + size))
        offset += size
    return boxes


def _name(box_type: bytes) -> str:
    """A box type as readable text, for a message a person has to act on."""
    return box_type.decode("ascii", "replace")


def _find(boxes: list[_Box], box_type: bytes) -> _Box | None:
    for box in boxes:
        if box.type == box_type:
            return box
    return None


def _require(boxes: list[_Box], box_type: bytes, *, within: str) -> _Box:
    box = _find(boxes, box_type)
    if box is None:
        raise PayloadUncertainError(f"no '{_name(box_type)}' box inside {within}")
    return box


def _descend(buffer: bytes, box: _Box, path: tuple[bytes, ...]) -> _Box:
    """Follow a chain of single child boxes, e.g. ``mdia → minf → stbl``."""
    current = box
    trail = ""
    for step in path:
        trail = f"{trail}/{_name(step)}"
        current = _require(_walk(buffer, current.start, current.end), step, within=trail or "trak")
    return current


def _descriptor_length(buffer: bytes, offset: int) -> tuple[int, int]:
    """Decode an MPEG-4 descriptor length: seven bits per byte, top bit continues.

    Returns ``(length, bytes consumed)``. Bounded to four bytes, which is the
    specification's maximum and keeps a malformed descriptor from running away.
    """
    length = 0
    for consumed in range(1, 5):
        byte = buffer[offset + consumed - 1]
        length = (length << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return length, consumed
    raise PayloadUncertainError("an MPEG-4 descriptor length ran past four bytes")


def _audio_specific_config(buffer: bytes, esds: _Box) -> tuple[bytes, int]:
    """Pull the AudioSpecificConfig and object type out of an `esds` box.

    Walks the descriptor chain properly rather than searching for a tag byte:
    ``0x05`` occurs in audio data constantly, and a search would find one.
    """
    # Four bytes of version and flags precede the descriptor chain.
    offset = esds.start + 4
    end = esds.end

    if offset >= end or buffer[offset] != _ES_DESCRIPTOR:
        raise PayloadUncertainError("esds does not begin with an ES_Descriptor")
    offset += 1
    _length, consumed = _descriptor_length(buffer, offset)
    offset += consumed

    # ES_ID, then a flags byte whose optional fields have to be skipped before
    # the decoder configuration begins.
    offset += 2
    if offset >= end:
        raise PayloadUncertainError("esds ended inside its ES_Descriptor")
    flags = buffer[offset]
    offset += 1
    if flags & 0x80:  # streamDependenceFlag: a dependsOn_ES_ID follows
        offset += 2
    if flags & 0x40:  # URL_Flag: a length-prefixed URL follows
        if offset >= end:
            raise PayloadUncertainError("esds ended inside its URL field")
        offset += 1 + buffer[offset]
    if flags & 0x20:  # OCRstreamFlag: an OCR_ES_ID follows
        offset += 2

    if offset >= end or buffer[offset] != _DECODER_CONFIG_DESCRIPTOR:
        raise PayloadUncertainError("esds has no DecoderConfigDescriptor where one is required")
    offset += 1
    _length, consumed = _descriptor_length(buffer, offset)
    offset += consumed
    if offset >= end:
        raise PayloadUncertainError("esds ended inside its DecoderConfigDescriptor")
    object_type = buffer[offset]
    # objectTypeIndication, streamType and bufferSizeDB, maxBitrate, avgBitrate.
    # Deliberately *not* hashed: two muxers write different buffer sizes and
    # declared bitrates for byte-identical audio.
    offset += 13

    if offset >= end or buffer[offset] != _DECODER_SPECIFIC_INFO:
        raise PayloadUncertainError(
            "esds carries no DecoderSpecificInfo, so the AAC configuration needed to "
            "decode its samples is absent"
        )
    offset += 1
    length, consumed = _descriptor_length(buffer, offset)
    offset += consumed
    if length <= 0 or offset + length > end:
        raise PayloadUncertainError(f"DecoderSpecificInfo declares {length} bytes it does not have")
    return buffer[offset : offset + length], object_type


def _sample_sizes(buffer: bytes, stsz: _Box) -> list[int]:
    """Decode `stsz` into one size per sample."""
    if stsz.end - stsz.start < 12:
        raise PayloadUncertainError("stsz is too short to declare a sample count")
    uniform = int.from_bytes(buffer[stsz.start + 4 : stsz.start + 8], "big")
    count = int.from_bytes(buffer[stsz.start + 8 : stsz.start + 12], "big")
    if count == 0:
        raise PayloadUncertainError("the audio track declares no samples")
    if uniform:
        return [uniform] * count
    table = stsz.start + 12
    if table + 4 * count > stsz.end:
        raise PayloadUncertainError(
            f"stsz declares {count} samples but holds {(stsz.end - table) // 4} sizes"
        )
    return list(struct.unpack(f">{count}I", buffer[table : table + 4 * count]))


def _chunk_offsets(buffer: bytes, stbl: list[_Box]) -> list[int]:
    """Decode `stco` or its 64-bit form `co64` into chunk offsets."""
    stco = _find(stbl, b"stco")
    if stco is not None:
        count = int.from_bytes(buffer[stco.start + 4 : stco.start + 8], "big")
        table = stco.start + 8
        if table + 4 * count > stco.end:
            raise PayloadUncertainError(f"stco declares {count} chunks it does not hold")
        return list(struct.unpack(f">{count}I", buffer[table : table + 4 * count]))
    co64 = _find(stbl, b"co64")
    if co64 is None:
        raise PayloadUncertainError(
            "neither stco nor co64 is present, so samples cannot be located"
        )
    count = int.from_bytes(buffer[co64.start + 4 : co64.start + 8], "big")
    table = co64.start + 8
    if table + 8 * count > co64.end:
        raise PayloadUncertainError(f"co64 declares {count} chunks it does not hold")
    return list(struct.unpack(f">{count}Q", buffer[table : table + 8 * count]))


def _samples_per_chunk(buffer: bytes, stsc: _Box, chunk_count: int) -> list[int]:
    """Expand `stsc`'s run-length table into one count per chunk."""
    entries = int.from_bytes(buffer[stsc.start + 4 : stsc.start + 8], "big")
    table = stsc.start + 8
    if table + 12 * entries > stsc.end:
        raise PayloadUncertainError(f"stsc declares {entries} entries it does not hold")
    runs = [
        struct.unpack(">III", buffer[table + 12 * i : table + 12 * (i + 1)]) for i in range(entries)
    ]
    if not runs:
        raise PayloadUncertainError("stsc is empty, so samples cannot be mapped to chunks")

    per_chunk = [0] * chunk_count
    for index, (first_chunk, samples, _description) in enumerate(runs):
        if first_chunk < 1:
            raise PayloadUncertainError("stsc declares a chunk number below one")
        last_chunk = runs[index + 1][0] - 1 if index + 1 < len(runs) else chunk_count
        for chunk in range(first_chunk, min(last_chunk, chunk_count) + 1):
            per_chunk[chunk - 1] = samples
    return per_chunk


def _audio_track(buffer: bytes, moov: _Box) -> _Box:
    """The one audio track, or a refusal saying why there is not exactly one."""
    tracks: list[_Box] = []
    for trak in _walk(buffer, moov.start, moov.end):
        if trak.type != b"trak":
            continue
        mdia = _find(_walk(buffer, trak.start, trak.end), b"mdia")
        if mdia is None:
            continue
        hdlr = _find(_walk(buffer, mdia.start, mdia.end), b"hdlr")
        if hdlr is None or hdlr.end - hdlr.start < 12:
            continue
        if buffer[hdlr.start + 8 : hdlr.start + 12] == b"soun":
            tracks.append(trak)

    if not tracks:
        raise PayloadUnsupportedError(
            "no audio track; an MP4 holding only video or text has no audio payload to hash"
        )
    if len(tracks) > 1:
        raise PayloadUnsupportedError(
            f"{len(tracks)} audio tracks. Which one is 'the audio' is a judgement this "
            "rule will not make, so no payload hash is claimed"
        )
    return tracks[0]


def _codec_and_config(
    buffer: bytes, stsd: _Box
) -> tuple[AudioCodec, bytes, str, dict[str, object]]:
    """Identify the codec and extract the configuration bytes to hash."""
    entries = int.from_bytes(buffer[stsd.start + 4 : stsd.start + 8], "big")
    if entries < 1:
        raise PayloadUncertainError("stsd declares no sample entries")
    sample_entries = _walk(buffer, stsd.start + 8, stsd.end)
    if not sample_entries:
        raise PayloadUncertainError("stsd holds no readable sample entry")
    if entries > 1:
        raise PayloadUnsupportedError(
            f"stsd declares {entries} sample descriptions, so the track changes format "
            "part-way through and has no single codec configuration"
        )

    entry = sample_entries[0]
    if entry.type in _PROTECTED_FORMATS:
        raise PayloadUnsupportedError(
            f"the audio track is '{_name(entry.type)}', which means it is encrypted. "
            "Its stored bytes are ciphertext, so a payload hash would compare "
            "encryptions rather than audio"
        )

    # AudioSampleEntry: 6 reserved bytes, a data reference index, then a
    # version-dependent body before the child boxes begin.
    body = entry.start + 8
    if body + 20 > entry.end:
        raise PayloadUncertainError(f"sample entry '{_name(entry.type)}' is truncated")
    version = int.from_bytes(buffer[body : body + 2], "big")
    channels = int.from_bytes(buffer[body + 8 : body + 10], "big")
    sample_size = int.from_bytes(buffer[body + 10 : body + 12], "big")
    sample_rate = int.from_bytes(buffer[body + 16 : body + 18], "big")
    # QuickTime's version 1 and 2 sound entries carry extra fields before the
    # children. Ignoring the version puts the child walk in the wrong place.
    extra = {0: 0, 1: 16, 2: 36}.get(version)
    if extra is None:
        raise PayloadUnsupportedError(
            f"sample entry version {version} is not one this rule knows how to read"
        )
    children = _walk(buffer, body + 20 + extra, entry.end)

    if _find(children, b"sinf") is not None:
        raise PayloadUnsupportedError(
            "the audio track carries protection information (sinf), so it is encrypted"
        )

    properties: dict[str, object] = {
        "sample_entry": _name(entry.type),
        "sample_entry_version": version,
        "channels": channels or None,
        "declared_sample_size": sample_size or None,
        "sample_rate_hz": sample_rate or None,
    }

    if entry.type in _AAC_FORMATS:
        esds = _find(children, b"esds")
        if esds is None:
            raise PayloadUncertainError(
                "an mp4a track with no esds box: the AAC decoder configuration is absent"
            )
        config, object_type = _audio_specific_config(buffer, esds)
        properties["object_type_indication"] = object_type
        properties["config_bytes"] = len(config)
        # 0x40 is MPEG-4 AAC. Anything else in an .m4a is a format this rule has
        # not been verified against, and 0.2.5 already refuses those at read time.
        if object_type != 0x40:
            raise PayloadUnsupportedError(
                f"objectTypeIndication 0x{object_type:02x} is not MPEG-4 AAC"
            )
        return AudioCodec.AAC, config, "esds-audiospecificconfig", properties

    if entry.type in _ALAC_FORMATS:
        alac = _find(children, b"alac")
        if alac is None:
            raise PayloadUncertainError(
                "an alac track with no alac configuration box: the magic cookie is absent"
            )
        # Four bytes of version and flags, then a 24-byte ALACSpecificConfig.
        cookie = buffer[alac.start + 4 : alac.end]
        if len(cookie) < 24:
            raise PayloadUncertainError(
                f"the ALAC magic cookie is {len(cookie)} bytes; 24 are required"
            )
        properties["config_bytes"] = 24
        return AudioCodec.ALAC, cookie[:24], "alac-magic-cookie", properties

    raise PayloadUnsupportedError(
        f"the audio track is '{_name(entry.type)}', which is neither AAC nor ALAC. "
        "Release 0.3 establishes payload equality for those two only"
    )


def _hash_samples(
    handle: BinaryIO,
    *,
    config: bytes,
    sizes: list[int],
    offsets: list[int],
    per_chunk: list[int],
    file_size: int,
) -> tuple[str, int, int]:
    """Hash the configuration then every sample, chunk by chunk.

    Read a chunk at a time rather than a sample at a time. Samples are
    contiguous within a chunk by definition, so one read per chunk gives
    exactly the concatenation of its samples — and a 10,000-sample track
    becomes a few hundred reads instead of ten thousand.
    """
    digest = hashlib.sha256()
    digest.update(config)

    sample = 0
    total_samples = len(sizes)
    payload_bytes = 0
    for chunk_index, chunk_offset in enumerate(offsets):
        count = per_chunk[chunk_index]
        if count == 0:
            continue
        if sample + count > total_samples:
            raise PayloadUncertainError(
                f"the sample tables disagree: chunk {chunk_index + 1} wants {count} samples "
                f"but only {total_samples - sample} remain"
            )
        span = sum(sizes[sample : sample + count])
        if chunk_offset + span > file_size:
            raise PayloadUncertainError(
                f"chunk {chunk_index + 1} runs {chunk_offset + span - file_size} bytes past "
                "the end of the file; it is truncated or its tables are wrong"
            )
        handle.seek(chunk_offset)
        remaining = span
        while remaining > 0:
            block = handle.read(min(1024 * 1024, remaining))
            if not block:
                raise PayloadUncertainError(
                    f"the file ended {remaining} bytes inside chunk {chunk_index + 1}"
                )
            digest.update(block)
            remaining -= len(block)
        payload_bytes += span
        sample += count

    if sample != total_samples:
        raise PayloadUncertainError(
            f"the chunk table accounts for {sample} of {total_samples} samples; "
            "the rest could not be located"
        )
    return digest.hexdigest(), payload_bytes, total_samples


def extract(path: Path, *, file_size: int) -> PayloadResult:
    """Hash the audio samples of ``path``.

    Raises:
        PayloadUncertainError: The box tree or sample tables are malformed or
            inconsistent, or the file is truncated.
        PayloadUnsupportedError: Encrypted, multi-track, or not AAC or ALAC.
        OSError: The file could not be read.
    """
    with path.open("rb") as handle:
        top = _top_level_boxes(handle, file_size)
        moov_range = top.get(b"moov")
        if moov_range is None:
            raise PayloadUncertainError(
                "no moov box, so the sample tables that locate the audio are absent"
            )
        start, end = moov_range
        if end - start > _MAX_MOOV_BYTES:
            raise PayloadUncertainError(
                f"the moov box declares {end - start} bytes, beyond the "
                f"{_MAX_MOOV_BYTES}-byte limit this parser will read"
            )
        handle.seek(start)
        buffer = handle.read(end - start)
        if len(buffer) != end - start:
            raise PayloadUncertainError("the file ends inside its moov box")

        # Parsed against a buffer holding the moov payload alone, so every
        # offset below is relative to it.
        moov = _Box(type=b"moov", start=0, end=len(buffer))
        trak = _audio_track(buffer, moov)
        trak_children = _walk(buffer, trak.start, trak.end)

        stbl = _descend(buffer, trak, (b"mdia", b"minf", b"stbl"))
        stbl_children = _walk(buffer, stbl.start, stbl.end)

        codec, config, config_source, properties = _codec_and_config(
            buffer, _require(stbl_children, b"stsd", within="stbl")
        )
        sizes = _sample_sizes(buffer, _require(stbl_children, b"stsz", within="stbl"))
        offsets = _chunk_offsets(buffer, stbl_children)
        per_chunk = _samples_per_chunk(
            buffer, _require(stbl_children, b"stsc", within="stbl"), len(offsets)
        )

        edit_list = _edit_list_present(buffer, trak_children)
        digest, payload_bytes, sample_count = _hash_samples(
            handle,
            config=config,
            sizes=sizes,
            offsets=offsets,
            per_chunk=per_chunk,
            file_size=file_size,
        )

    return PayloadResult(
        algorithm=ALGORITHM,
        version=VERSION,
        codec=codec,
        digest=digest,
        payload_bytes=payload_bytes,
        comparison_domain=f"{ALGORITHM}:{VERSION}:{codec.value}",
        detail={
            "samples": sample_count,
            "chunks": len(offsets),
            "config_source": config_source,
            "edit_list_present": edit_list,
            **properties,
            "limitations": [
                "The digest covers the codec configuration and the stored samples. "
                "It excludes the declared bitrates and buffer sizes in esds, which "
                "differ between muxers for identical audio.",
                "An edit list is recorded but not applied: this is what the file "
                "stores, not what a player would skip.",
                "Identical AAC samples at different bitrates never occur; identical "
                "ALAC samples are identical compressed lossless audio.",
            ],
        },
    )


def _top_level_boxes(handle: BinaryIO, file_size: int) -> dict[bytes, tuple[int, int]]:
    """Map top-level box types to their payload ranges within the file.

    Read from the file rather than from a buffer, because `mdat` is the bulk of
    the file and must never be loaded. Only the ranges are wanted.
    """
    found: dict[bytes, tuple[int, int]] = {}
    offset = 0
    for _ in range(_MAX_BOXES):
        if offset + 8 > file_size:
            break
        handle.seek(offset)
        header = handle.read(8)
        if len(header) < 8:
            break
        size = int.from_bytes(header[:4], "big")
        box_type = header[4:8]
        payload = offset + 8
        if size == 1:
            extended = handle.read(8)
            if len(extended) < 8:
                raise PayloadUncertainError(
                    f"top-level box '{_name(box_type)}' declares a 64-bit size it lacks"
                )
            size = int.from_bytes(extended, "big")
            payload = offset + 16
        elif size == 0:
            size = file_size - offset
        if size < payload - offset:
            raise PayloadUncertainError(
                f"top-level box '{_name(box_type)}' declares {size} bytes, less than its header"
            )
        end = min(offset + size, file_size)
        found.setdefault(box_type, (payload, end))
        if offset + size <= offset:  # pragma: no cover - guarded above
            break
        offset += size
    if b"ftyp" not in found and b"moov" not in found:
        raise PayloadUncertainError(
            "neither ftyp nor moov at the start of the file, so this is not MP4 however it is named"
        )
    return found


def _edit_list_present(buffer: bytes, trak_children: list[_Box]) -> bool:
    """Whether the audio track carries an edit list.

    Relevant to decoded comparison rather than to this digest, which is why it
    is recorded and not acted on.
    """
    edts = _find(trak_children, b"edts")
    if edts is None:
        return False
    return _find(_walk(buffer, edts.start, edts.end), b"elst") is not None
