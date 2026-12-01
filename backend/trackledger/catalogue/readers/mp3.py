"""Reading MP3: ID3 frames and MPEG frame-header properties.

Moved out of ``observer.py`` in 0.2.5 unchanged. That is deliberate and it is
the reason ``.mp3`` keeps reader version ``0.2.0``: the owner's 43,502 existing
MP3 observations stay valid, and the upgrade does not re-read a single one of
them. Any change to the behaviour in this module must bump that version in
:mod:`trackledger.catalogue.formats`, which will cause every MP3 to be re-read
on the next incremental scan — so it is a decision, not a detail.

The container and codec classification added below is new, but it is constant
for this format, and migration ``0003`` backfills exactly the same values onto
existing revisions from the ``codec`` column they already carry. A migrated
revision is therefore indistinguishable from a freshly read one, which is what
makes holding the version at ``0.2.0`` honest rather than merely convenient.

Technical properties come from Mutagen's reading of the MPEG frame headers, not
from tags — which is what "bitrate is measured from audio" means. See
[ADR-0009](../../../../docs/adr/0009-no-ffmpeg-in-release-0-2.md).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from trackledger.catalogue.formats import AudioCodec, BitrateSource, Container
from trackledger.catalogue.readers.base import (
    FileObservation,
    artwork_from_bytes,
    positive_float,
    positive_int,
)
from trackledger.logging import get_logger
from trackledger.persistence.catalogue import ParseStatus

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["read"]

_logger = get_logger(__name__)

#: Tag frames copied into typed columns. Everything else still reaches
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


def read(path: Path, observation: FileObservation, *, read_artwork: bool) -> None:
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
    # Identified, not assumed: these are set because MP3() parsed the stream,
    # so a malformed file returns above with them left NULL.
    observation.container = Container.MP3.value
    observation.audio_codec = AudioCodec.MP3.value
    observation.lossless = False
    # MP3 has no bit depth: it is a lossy transform codec, and a decoder's
    # output precision is the decoder's property, not the file's.
    observation.bit_depth = None

    info = getattr(audio, "info", None)
    if info is None:
        return

    observation.duration_seconds = positive_float(getattr(info, "length", None))
    observation.bitrate_bps = positive_int(getattr(info, "bitrate", None))
    observation.sample_rate_hz = positive_int(getattr(info, "sample_rate", None))
    observation.channels = positive_int(getattr(info, "channels", None))
    if observation.bitrate_bps is not None:
        observation.bitrate_source = BitrateSource.FRAME_HEADER.value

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
                artwork = artwork_from_bytes(
                    getattr(frame, "data", None),
                    position=position,
                    source="id3-apic",
                    mime_type=getattr(frame, "mime", None),
                    picture_type=_picture_type(frame),
                    description=getattr(frame, "desc", None),
                )
                if artwork is not None:
                    observation.artwork.append(artwork)
                    position += 1
                elif getattr(frame, "data", None):
                    _logger.warning("artwork_rejected", frame=key)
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
        if column:
            observation.set_tag(column, text)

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
    return positive_int(getattr(raw, "value", raw), allow_zero=True)
