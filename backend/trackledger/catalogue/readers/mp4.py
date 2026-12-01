"""Reading M4A: MP4/iTunes metadata atoms, and AAC versus ALAC.

The reason M4A is worth supporting natively is the reason this module is the
most careful of the three: **the extension says nothing about the quality of
what is inside**. An ``.m4a`` is an MP4 container, and it may hold lossy AAC or
lossless ALAC. Treating the two alike would be exactly the mistake the 0.2.5
brief exists to prevent, so the codec is identified from the stream and recorded
separately from the container.

Three findings from probing Mutagen 1.48.1 directly, each of which changed what
this module does:

**AAC and ALAC are distinguishable, reliably.** ``MP4Info.codec`` reports
``mp4a.40.2`` for AAC-LC and ``alac`` for ALAC, with ``codec_description``
giving ``AAC LC`` and ``ALAC``. Anything else — MP4 video, AC-3, a DRM-protected
stream — is recorded as an unsupported outcome rather than parsed into fields
that would imply it had been understood.

**ALAC's reported bitrate is the decoded PCM rate.** A 2-second ALAC fixture
occupying 34,875 bytes reported 1,411,200 bps, which is 44,100 x 16 x 2 — the
uncompressed rate, roughly ten times what the file actually stores. The number
is recorded with ``bitrate_source = container_header`` so it is never read as a
measure of what is on disk, and never compared with an MP3's.

**AAC's reported bit depth is meaningless.** Mutagen reports
``bits_per_sample = 16`` for AAC. A lossy transform codec has no sample
precision; 16 is the decoder's output, not the file's property. Bit depth is
therefore recorded for ALAC only, and left NULL for AAC rather than stored as a
number that looks like evidence.

**MP4 has no picture type and no picture description.** A ``covr`` atom carries
image bytes and a broad format hint, nothing more. ``picture_type`` stays NULL:
recording 3 would assert a front cover the file never claimed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from trackledger.catalogue.formats import AudioCodec, BitrateSource, Container
from trackledger.catalogue.readers.base import (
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

#: Metadata atoms copied into typed columns. The four-character names begin
#: with U+00A9 (the copyright sign), which is the MP4 convention for the
#: standard iTunes text atoms.
_ATOMS: dict[str, str] = {
    "\xa9nam": "title",
    "\xa9ART": "artist",
    "\xa9alb": "album",
    "aART": "album_artist",
    "\xa9gen": "genre",
    "gnre": "genre",
    "\xa9day": "year",
    "\xa9cmt": "comment",
    "trkn": "track_number",
    "disk": "disc_number",
    "tmpo": "bpm",
}

#: Freeform atom names, matched case-insensitively on their final segment,
#: that map to a typed column. Written by Mixed In Key, Rekordbox, Traktor and
#: others — exactly the tools whose output this library is full of.
_FREEFORM_FIELDS: dict[str, str] = {
    "INITIALKEY": "musical_key",
    "KEY": "musical_key",
    "BPM": "bpm",
}

#: Codecs this release reads. The value is the detailed descriptor recorded in
#: ``file_revision.codec``; the codec family goes in ``audio_codec``.
_LOSSLESS_CODEC_PREFIX = "alac"
_AAC_CODEC_PREFIX = "mp4a"

#: Encrypted or DRM-protected streams. Named explicitly so they are refused as
#: a recognised outcome rather than falling through as an unknown codec.
_PROTECTED_CODECS = frozenset({"drms", "drmi", "enca", "encv"})


def read(path: Path, observation: FileObservation, *, read_artwork: bool) -> None:
    """Populate tags, technical properties and artwork. Never raises."""
    try:
        from mutagen import MutagenError
        from mutagen.mp4 import MP4
    except ImportError as exc:  # pragma: no cover - mutagen is a hard dependency
        observation.parse_status = ParseStatus.UNREADABLE
        observation.parse_error = f"mutagen unavailable: {exc}"
        return

    try:
        audio = MP4(path)  # type: ignore[no-untyped-call]
    except MutagenError as exc:
        # Garbage with an `.m4a` name lands here as MP4StreamInfoError.
        observation.parse_status = ParseStatus.MALFORMED
        observation.parse_error = f"{type(exc).__name__}: {exc}"
        return
    except Exception as exc:
        observation.parse_status = ParseStatus.MALFORMED
        observation.parse_error = f"{type(exc).__name__}: {exc}"
        return

    if not _read_technical_properties(audio, observation):
        # An MP4 container holding something this release does not read. The
        # container was identified, so that is recorded; nothing about the
        # audio is claimed.
        return

    tags = getattr(audio, "tags", None)
    if tags is None:
        observation.has_tags = False
        return

    observation.has_tags = True
    observation.tag_versions.append("MP4 iTunes metadata")
    _read_atoms(tags, observation, read_artwork=read_artwork)


def _read_technical_properties(audio: Any, observation: FileObservation) -> bool:
    """Identify the codec and copy the stream properties.

    Returns ``False`` when the container holds a codec this release does not
    read, having recorded why.
    """
    observation.container = Container.MP4.value

    info = getattr(audio, "info", None)
    if info is None:
        observation.parse_status = ParseStatus.MALFORMED
        observation.parse_error = "MP4 container carries no stream information."
        return False

    raw_codec = str(getattr(info, "codec", "") or "").strip()
    description = str(getattr(info, "codec_description", "") or "").strip()
    family = _codec_family(raw_codec)

    if family is None:
        observation.parse_status = ParseStatus.UNSUPPORTED_FORMAT
        reason = (
            "DRM-protected or encrypted audio stream"
            if raw_codec.lower() in _PROTECTED_CODECS
            else "unsupported codec in an MP4 container"
        )
        # The codec is named in the error, because "unsupported" without saying
        # what was found is not an explicit error (CAT-02).
        observation.parse_error = f"{reason}: {raw_codec or 'unknown'}"
        observation.raw_frames.append(
            {
                "id": "CODEC",
                "key": "mp4-codec",
                "kind": "stream",
                "value": raw_codec or None,
                "description": description or None,
                "captured": False,
            }
        )
        return False

    observation.audio_codec = family.value
    observation.lossless = family.is_lossless
    # The descriptor as the container describes it, slugged to fit the column:
    # "AAC LC" becomes "aac-lc", "ALAC" becomes "alac".
    observation.codec = _slug(description) or family.value

    observation.duration_seconds = positive_float(getattr(info, "length", None))
    observation.sample_rate_hz = positive_int(getattr(info, "sample_rate", None))
    observation.channels = positive_int(getattr(info, "channels", None))

    observation.bitrate_bps = positive_int(getattr(info, "bitrate", None))
    if observation.bitrate_bps is not None:
        observation.bitrate_source = BitrateSource.CONTAINER_HEADER.value

    # Recorded for ALAC, where the container's declared sample precision is a
    # real property of the stored audio, and withheld for AAC, where it is not.
    if family.is_lossless:
        observation.bit_depth = positive_int(getattr(info, "bits_per_sample", None))

    # `bitrate_mode` is left unset: MP4 declares no equivalent of MP3's
    # CBR/VBR/ABR flag, and inferring one from a single average would be a
    # guess dressed as a measurement.
    return True


def _codec_family(raw_codec: str) -> AudioCodec | None:
    """Map a container-declared codec to a family this release reads."""
    lowered = raw_codec.lower()
    if lowered in _PROTECTED_CODECS:
        return None
    if lowered.startswith(_LOSSLESS_CODEC_PREFIX):
        return AudioCodec.ALAC
    if lowered.startswith(_AAC_CODEC_PREFIX):
        return AudioCodec.AAC
    return None


def _slug(value: str) -> str | None:
    """Lowercase, hyphenated form of a codec description, bounded to 32 chars."""
    parts = [part for part in value.lower().replace("/", "-").split() if part]
    return "-".join(parts)[:32] or None


def _read_atoms(tags: Any, observation: FileObservation, *, read_artwork: bool) -> None:
    """Capture every atom, typed where known and raw always."""
    position = 0
    collected: dict[str, list[str]] = {}

    for key, value in _iter_atoms(tags):
        if key == "covr":
            position = _read_covers(value, observation, read_artwork=read_artwork, start=position)
            continue

        rendered, entry = _render(key, value)
        observation.raw_frames.append(entry)
        if not rendered:
            continue

        column = _ATOMS.get(key) or _freeform_column(key)
        if column:
            collected.setdefault(column, []).append(rendered)

    for column, values in collected.items():
        observation.set_tag(column, join_values(values))


def _iter_atoms(tags: Any) -> list[tuple[str, Any]]:
    try:
        return [(str(key), value) for key, value in tags.items()]
    except Exception:
        return []


def _freeform_column(key: str) -> str | None:
    """Map a freeform atom to a column by its final segment, if it is known.

    ``----:com.apple.iTunes:initialkey`` is the usual spelling, but the mean
    namespace varies by tagger, so the namespace is recorded and the name is
    what gets matched.
    """
    if not key.startswith("----"):
        return None
    name = key.rsplit(":", 1)[-1].strip().upper()
    return _FREEFORM_FIELDS.get(name)


def _render(key: str, value: Any) -> tuple[str | None, dict[str, Any]]:
    """Render one atom's value as text, and build its raw entry.

    MP4 atom values are heterogeneous in a way ID3's are not: text atoms hold
    lists of strings, ``trkn`` and ``disk`` hold ``(number, total)`` tuples,
    ``tmpo`` and ``cpil`` hold integers and booleans, and freeform atoms hold
    arbitrary bytes. Each is rendered as what it is rather than coerced through
    ``str()``, which would record ``trkn`` as ``[(3, 12)]``.
    """
    entry: dict[str, Any] = {"id": key.rsplit(":", 1)[-1], "key": key}
    if key.startswith("----"):
        segments = key.split(":")
        if len(segments) >= 3:
            entry["namespace"] = segments[1]
        entry["kind"] = "freeform"

    values = value if isinstance(value, list) else [value]
    parts: list[str] = []
    binary = 0

    for item in values:
        if isinstance(item, tuple):
            # (number, total). A zero total means "not stated", so it is
            # omitted rather than rendered as "3/0".
            numbers = [str(part) for part in item if isinstance(part, int)]
            if len(numbers) >= 2 and numbers[1] != "0":
                parts.append(f"{numbers[0]}/{numbers[1]}")
            elif numbers:
                parts.append(numbers[0])
            continue
        if isinstance(item, bool):
            parts.append("true" if item else "false")
            continue
        if isinstance(item, bytes | bytearray):
            text = _decode_freeform(item)
            if text is not None:
                parts.append(text)
            else:
                binary += len(item)
            continue
        rendered = str(item).strip()
        if rendered:
            parts.append(rendered)

    if binary:
        # Opaque bytes are reported with their size rather than mangled into
        # text. The value is not lost from the file; it is simply not something
        # this release can represent, and saying so is the requirement.
        entry["kind"] = entry.get("kind", "binary")
        entry["binary_bytes"] = binary
        entry["captured"] = False

    joined = join_values(parts)
    entry["value"] = joined
    return joined, entry


def _decode_freeform(item: bytes | bytearray) -> str | None:
    """Decode a freeform atom's bytes as text, when it genuinely is text.

    Mutagen tags a freeform atom with its declared data type. UTF-8 and UTF-16
    are decoded; anything else is left as opaque bytes rather than guessed at.
    """
    from mutagen.mp4 import AtomDataType

    declared = getattr(item, "dataformat", None)
    codecs = {AtomDataType.UTF8: "utf-8", AtomDataType.UTF16: "utf-16"}
    encoding = codecs.get(declared) if declared is not None else None
    if encoding is None:
        return None
    try:
        return bytes(item).decode(encoding).strip() or None
    except (UnicodeDecodeError, ValueError):
        return None


def _read_covers(
    value: Any, observation: FileObservation, *, read_artwork: bool, start: int
) -> int:
    """Extract ``covr`` entries, returning the next free artwork position."""
    from mutagen.mp4 import AtomDataType

    formats: dict[int, str] = {
        int(AtomDataType.JPEG): "image/jpeg",
        int(AtomDataType.PNG): "image/png",
    }
    position = start

    for index, cover in enumerate(value if isinstance(value, list) else [value]):
        # The atom declares a broad image format. It is a claim, not
        # evidence, so `artwork_from_bytes` sniffs the bytes when it is absent.
        image_format = getattr(cover, "imageformat", None)
        declared = formats.get(int(image_format)) if isinstance(image_format, int) else None
        observation.raw_frames.append(
            {
                "id": "covr",
                "key": f"covr:{index}",
                "kind": "picture",
                "mime": declared,
                # Stated rather than left to be inferred from a NULL: the format
                # does not carry these, so their absence is not a gap in the file.
                "picture_type": None,
                "description": None,
                "detail": "MP4 cover atoms carry no picture type or description.",
                "size_bytes": len(bytes(cover)) if cover else 0,
            }
        )
        if not read_artwork:
            continue
        artwork = artwork_from_bytes(
            bytes(cover) if cover else None,
            position=position,
            source="mp4-covr",
            # Falls back to sniffing the bytes when the atom declares a format
            # this release does not name.
            mime_type=declared,
            picture_type=None,
            description=None,
        )
        if artwork is not None:
            observation.artwork.append(artwork)
            position += 1
    return position
