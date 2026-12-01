"""Reading FLAC: Vorbis comments, PICTURE blocks and lossless properties.

Three things about FLAC shape this reader.

**Vorbis comments repeat, and the repeats are the data.** A file with two
``ARTIST`` fields has two artists. Mutagen's ``dict(tags)`` groups and lowercases
them; iterating the tag object instead yields ``(key, value)`` pairs with the
original case and every repeat in order, which is what ``raw_frames`` records.
Verified against Mutagen 1.48.1 rather than assumed: ``list(tags)`` returned
``[('ARTIST', 'Primary Artist'), ('ARTIST', 'Second Artist'), ...]``.

**Lossless is a statement about the codec, not about the audio.** FLAC encodes
without loss, so ``lossless`` is ``True``. That says nothing about where the
samples came from: an MP3 decoded and re-encoded to FLAC is lossless from that
moment and carries every artefact of the MP3 it came from. Nothing in this
release ranks a FLAC above an MP3 on the strength of this field, and 0.3 must
not either.

**A bitrate is not a quality score here.** Mutagen derives FLAC's bitrate from
actual compressed frame sizes, so it is a true measure of what is stored — but
comparing it with an MP3's is meaningless, and comparing it against the 192 kbps
threshold would be worse than meaningless. ``bitrate_source`` records where it
came from so that cannot happen by accident.
"""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING, Any

from trackledger.catalogue.formats import AudioCodec, BitrateSource, Container
from trackledger.catalogue.readers.base import (
    MAX_ARTWORK_BYTES,
    FileObservation,
    artwork_from_bytes,
    join_values,
    positive_float,
    positive_int,
)
from trackledger.logging import get_logger
from trackledger.persistence.catalogue import ParseStatus

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["read"]

_logger = get_logger(__name__)

#: Vorbis field names copied into typed columns, by their conventional
#: uppercase spelling. Comparison is case-insensitive: the specification says
#: field names are case-insensitive, and real taggers write all three cases.
_FIELDS: dict[str, str] = {
    "ARTIST": "artist",
    "TITLE": "title",
    "ALBUM": "album",
    "ALBUMARTIST": "album_artist",
    "ALBUM ARTIST": "album_artist",
    "GENRE": "genre",
    "DATE": "year",
    "YEAR": "year",
    "TRACKNUMBER": "track_number",
    "DISCNUMBER": "disc_number",
    "COMMENT": "comment",
    "DESCRIPTION": "comment",
    "BPM": "bpm",
    "INITIALKEY": "musical_key",
    "KEY": "musical_key",
}

#: FLAC metadata block codes this reader captures in full. Anything else is
#: recorded as present-but-not-captured rather than passed over in silence,
#: because CAT-03 requires parser limits to be disclosed instead of implied.
_CAPTURED_BLOCKS = frozenset({0, 1, 4, 6})

_BLOCK_NAMES: dict[int, str] = {
    0: "STREAMINFO",
    1: "PADDING",
    2: "APPLICATION",
    3: "SEEKTABLE",
    4: "VORBIS_COMMENT",
    5: "CUESHEET",
    6: "PICTURE",
}


def read(path: Path, observation: FileObservation, *, read_artwork: bool) -> None:
    """Populate tags, technical properties and artwork. Never raises."""
    try:
        from mutagen import MutagenError
        from mutagen.flac import FLAC
    except ImportError as exc:  # pragma: no cover - mutagen is a hard dependency
        observation.parse_status = ParseStatus.UNREADABLE
        observation.parse_error = f"mutagen unavailable: {exc}"
        return

    try:
        audio = FLAC(path)  # type: ignore[no-untyped-call]
    except MutagenError as exc:
        # A WAV named `.flac` lands here as FLACNoHeaderError, as does a
        # truncated file. A supported extension over an unparseable stream is
        # an accountable outcome, never a successful parse.
        observation.parse_status = ParseStatus.MALFORMED
        observation.parse_error = f"{type(exc).__name__}: {exc}"
        return
    except Exception as exc:
        observation.parse_status = ParseStatus.MALFORMED
        observation.parse_error = f"{type(exc).__name__}: {exc}"
        return

    _read_technical_properties(audio, observation)
    _read_blocks(audio, observation)

    position = _read_pictures(audio, observation, read_artwork=read_artwork)

    tags = getattr(audio, "tags", None)
    if tags is None:
        observation.has_tags = False
        return

    observation.has_tags = True
    observation.tag_versions.append("Vorbis Comment")
    _read_comments(tags, observation, read_artwork=read_artwork, position=position)


def _read_technical_properties(audio: Any, observation: FileObservation) -> None:
    """Copy the STREAMINFO values, which describe the audio itself."""
    observation.container = Container.FLAC.value
    observation.audio_codec = AudioCodec.FLAC.value
    observation.lossless = True
    observation.codec = "flac"

    info = getattr(audio, "info", None)
    if info is None:
        return

    observation.duration_seconds = positive_float(getattr(info, "length", None))
    observation.sample_rate_hz = positive_int(getattr(info, "sample_rate", None))
    observation.channels = positive_int(getattr(info, "channels", None))
    #: Genuinely meaningful here, unlike for a lossy codec: FLAC stores samples
    #: at this precision and reproduces them exactly.
    observation.bit_depth = positive_int(getattr(info, "bits_per_sample", None))

    observation.bitrate_bps = positive_int(getattr(info, "bitrate", None))
    if observation.bitrate_bps is not None:
        observation.bitrate_source = BitrateSource.FRAME_SIZES.value

    # `bitrate_mode` is left unset. FLAC declares no mode, and every FLAC
    # stream is variable by construction, so filling this in would record a
    # property of the codec as though it had been measured from the file.


def _read_blocks(audio: Any, observation: FileObservation) -> None:
    """Record which native metadata blocks exist, including uncaptured ones."""
    blocks = getattr(audio, "metadata_blocks", None) or []
    for block in blocks:
        code = getattr(block, "code", None)
        if not isinstance(code, int) or code in _CAPTURED_BLOCKS:
            continue
        observation.raw_frames.append(
            {
                "id": _BLOCK_NAMES.get(code, f"BLOCK_{code}"),
                "key": f"flac-block:{code}",
                "kind": "block",
                "block_code": code,
                "captured": False,
                "detail": "Present in the file; its contents are not captured by this release.",
            }
        )


def _read_pictures(audio: Any, observation: FileObservation, *, read_artwork: bool) -> int:
    """Extract PICTURE blocks, returning the next free artwork position."""
    position = 0
    for picture in getattr(audio, "pictures", None) or []:
        entry = _picture_entry(picture, key=f"flac-picture:{position}")
        observation.raw_frames.append(entry)
        if not read_artwork:
            continue
        artwork = artwork_from_bytes(
            getattr(picture, "data", None),
            position=position,
            source="flac-picture",
            mime_type=getattr(picture, "mime", None),
            picture_type=positive_int(getattr(picture, "type", None), allow_zero=True),
            description=getattr(picture, "desc", None),
        )
        if artwork is not None:
            observation.artwork.append(artwork)
            position += 1
    return position


def _picture_entry(picture: Any, *, key: str) -> dict[str, Any]:
    """The native descriptors of one PICTURE block, as declared.

    Declared width, height and depth of zero mean "not stated" rather than a
    zero-sized image — Mutagen reports 0 for all three on a block written
    without them. They are recorded as evidence of what the file claims; the
    dimensions actually stored on the asset come from decoding the image.
    """
    return {
        "id": "PICTURE",
        "key": key,
        "kind": "picture",
        "mime": getattr(picture, "mime", None),
        "picture_type": positive_int(getattr(picture, "type", None), allow_zero=True),
        "description": getattr(picture, "desc", None) or None,
        "declared_width": positive_int(getattr(picture, "width", None)),
        "declared_height": positive_int(getattr(picture, "height", None)),
        "declared_depth": positive_int(getattr(picture, "depth", None)),
        "size_bytes": len(getattr(picture, "data", b"") or b""),
    }


def _read_comments(
    tags: Any, observation: FileObservation, *, read_artwork: bool, position: int
) -> None:
    """Capture every comment, in its original case, with repeats preserved."""
    vendor = getattr(tags, "vendor", None)
    if vendor:
        observation.raw_frames.append(
            {"id": "VENDOR", "key": "flac-vendor", "kind": "vendor", "value": str(vendor)}
        )

    #: Accumulated per column so repeats join rather than the first one winning
    #: and the rest being dropped from the searchable field.
    collected: dict[str, list[str]] = {}

    for key, value in _iter_comments(tags):
        name = key.strip().upper()

        if name == "METADATA_BLOCK_PICTURE":
            # Some taggers put a base64 PICTURE block in a comment rather than
            # a real metadata block. It is the owner's artwork either way, so it
            # is decoded rather than passed over.
            entry, artwork = _embedded_picture(value, position=position)
            observation.raw_frames.append(entry)
            if read_artwork and artwork is not None:
                observation.artwork.append(artwork)
                position += 1
            continue

        rendered = str(value).strip()
        observation.raw_frames.append({"id": name, "key": str(key), "value": rendered or None})

        column = _FIELDS.get(name)
        if column and rendered:
            collected.setdefault(column, []).append(rendered)

    for column, values in collected.items():
        observation.set_tag(column, join_values(values))


def _iter_comments(tags: Any) -> list[tuple[str, Any]]:
    """Comment pairs in file order, with original case and repeats intact."""
    try:
        return [(str(key), value) for key, value in tags]
    except Exception:
        return []


def _embedded_picture(value: Any, *, position: int) -> tuple[dict[str, Any], Any]:
    """Decode one base64 ``METADATA_BLOCK_PICTURE`` comment.

    Returns the raw entry and, when the block could be decoded, the artwork.
    A failure is recorded on the entry: a corrupt picture is isolated to itself
    and never fails the file.
    """
    from mutagen import MutagenError
    from mutagen.flac import Picture

    encoded = str(value)
    # Bounded before decoding: base64 inflates by 4/3, so this caps the decoded
    # size at the artwork limit rather than letting a comment claim gigabytes.
    if len(encoded) > MAX_ARTWORK_BYTES // 3 * 4:
        return (
            {
                "id": "METADATA_BLOCK_PICTURE",
                "key": "METADATA_BLOCK_PICTURE",
                "kind": "picture",
                "captured": False,
                "detail": "Refused: larger than the artwork limit.",
            },
            None,
        )
    try:
        picture = Picture(  # type: ignore[no-untyped-call]
            base64.b64decode(encoded, validate=True)
        )
    except (MutagenError, ValueError, TypeError) as exc:
        return (
            {
                "id": "METADATA_BLOCK_PICTURE",
                "key": "METADATA_BLOCK_PICTURE",
                "kind": "picture",
                "captured": False,
                "detail": f"Could not be decoded: {type(exc).__name__}",
            },
            None,
        )

    entry = _picture_entry(picture, key="METADATA_BLOCK_PICTURE")
    artwork = artwork_from_bytes(
        getattr(picture, "data", None),
        position=position,
        source="flac-picture-comment",
        mime_type=getattr(picture, "mime", None),
        picture_type=positive_int(getattr(picture, "type", None), allow_zero=True),
        description=getattr(picture, "desc", None),
    )
    return entry, artwork
