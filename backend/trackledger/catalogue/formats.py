"""Which formats the catalogue supports, and what reading one is worth.

Support is declared **once**, here. Before 0.2.5 it was asserted in two places —
a suffix set in :mod:`trackledger.catalogue.traversal` and an equality test in
the observer — which is one place too many for a fact that decides whether a
file is analysed at all.

Three ideas:

**Reader versions are per format, not global.** A single ``OBSERVER_VERSION``
sounds tidier until you upgrade: bumping it would mark all 43,502 of the owner's
existing MP3 observations stale and force a rehash of the whole library to gain
nothing. MP3 therefore stays at ``0.2.0`` through this release, because nothing
about how MP3 is read has changed, while FLAC and M4A start at ``0.2.5``.

**A container is not a codec.** ``.m4a`` is an MP4 container that may hold lossy
AAC or lossless ALAC, and the difference is the whole point of supporting it —
so the two are recorded separately rather than collapsed into one "format"
string. An extension is a hint about the container and no evidence at all about
the codec.

**An extension is not a classification.** :class:`FileKind` is what the metrics
use to tell unsupported *audio* (a WAV master worth knowing about) from an
ancillary file (a cover image that was never going to have an artist). The
extension is the only evidence available without reading the file, and it is
recorded as such.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from trackledger.persistence.catalogue import FileKind

__all__ = [
    "ANCILLARY_SUFFIXES",
    "SUPPORTED_FORMATS",
    "SUPPORTED_SUFFIXES",
    "UNSUPPORTED_AUDIO_SUFFIXES",
    "AudioCodec",
    "BitrateSource",
    "Container",
    "FormatSupport",
    "classify_suffix",
    "media_type_for",
    "reader_version_for",
    "support_for",
]


class Container(StrEnum):
    """The file container, as detected by the reader rather than guessed."""

    MP3 = "mp3"
    FLAC = "flac"
    MP4 = "mp4"


class AudioCodec(StrEnum):
    """The audio codec inside the container.

    ``AAC`` and ``ALAC`` both arrive in an MP4 container and are not
    interchangeable: one is lossy, the other lossless. Recording only the
    container would lose the distinction that makes M4A worth supporting.
    """

    MP3 = "mp3"
    FLAC = "flac"
    AAC = "aac"
    ALAC = "alac"

    @property
    def is_lossless(self) -> bool:
        """Whether this codec encodes without loss.

        A lossless *codec* is not proof of lossless *provenance*: an MP3
        decoded and re-encoded to FLAC is lossless from that point on and still
        carries every artefact of the MP3. This answers the narrow question
        only (PRD §3 of the 0.2.5 brief).
        """
        return self in {AudioCodec.FLAC, AudioCodec.ALAC}


class BitrateSource(StrEnum):
    """How a bitrate was obtained, which decides what it can be compared with.

    This exists because of a measured finding, not for completeness. Mutagen
    reports 1,411,200 bps for a 2-second ALAC file occupying 34,875 bytes on
    disk — about 139 kbps actually stored. 1,411,200 is exactly
    44,100 x 16 x 2: the *decoded* PCM rate declared in the container, not the
    encoded rate. A number like that is actively misleading without its
    provenance, so no bitrate is stored without one.
    """

    #: Read from the MPEG audio frame headers. The encoded rate.
    FRAME_HEADER = "frame_header"
    #: Derived by the reader from actual compressed frame sizes. The encoded rate.
    FRAME_SIZES = "frame_sizes"
    #: Declared by the container. For ALAC this is the decoded PCM rate, so it
    #: describes the stream's uncompressed form rather than its stored size.
    CONTAINER_HEADER = "container_header"


@dataclass(frozen=True, slots=True)
class FormatSupport:
    """What the catalogue can do with one extension."""

    suffix: str
    container: Container
    #: Bumped when the meaning of what this format's reader produces changes.
    #: An incremental scan reprocesses a revision whose stored version differs,
    #: which is how a newly supported format is promoted without the file
    #: having changed on disk.
    reader_version: str
    label: str


#: The three first-class formats. Deliberately not extended to arbitrary MP4
#: video, raw AAC, Ogg, WMA or DRM-protected files: each would need its own
#: verified reader, its own native-metadata mapping and, later, its own writer.
SUPPORTED_FORMATS: dict[str, FormatSupport] = {
    ".mp3": FormatSupport(
        suffix=".mp3",
        container=Container.MP3,
        # Unchanged in 0.2.5. Nothing about reading MP3 has changed, so every
        # existing observation stays valid and no MP3 is re-read on upgrade.
        reader_version="0.2.0",
        label="MP3",
    ),
    ".flac": FormatSupport(
        suffix=".flac",
        container=Container.FLAC,
        reader_version="0.2.5",
        label="FLAC",
    ),
    ".m4a": FormatSupport(
        suffix=".m4a",
        container=Container.MP4,
        reader_version="0.2.5",
        label="M4A",
    ),
}

#: Suffixes the catalogue parses. Lowercase; callers casefold before lookup, so
#: ``.FLAC`` is the same format as ``.flac``.
SUPPORTED_SUFFIXES = frozenset(SUPPORTED_FORMATS)

#: Audio this release inventories but does not parse. Classified separately from
#: ancillary files because the distinction is useful: "you have 132 WAVs" is
#: worth knowing, and counting them beside cover images hides it.
#:
#: ``.mp4`` is included on the reasoning that a file inside a music library is
#: more likely to be audio than video. It is not parsed either way, so the
#: classification affects only which composition figure it lands in.
UNSUPPORTED_AUDIO_SUFFIXES = frozenset(
    {
        ".wav",
        ".wave",
        ".wma",
        ".aiff",
        ".aif",
        ".aifc",
        ".ogg",
        ".oga",
        ".opus",
        ".ape",
        ".wv",
        ".mpc",
        ".dsf",
        ".dff",
        ".aac",
        ".m4b",
        ".m4p",
        ".m4r",
        ".mp4",
        ".mp2",
        ".mpa",
        ".ac3",
        ".au",
        ".ra",
        ".rm",
        ".amr",
        ".tta",
        ".shn",
        ".caf",
    }
)

#: Sidecar and ancillary files: inventoried, and excluded from audio metrics
#: because the questions those metrics ask do not apply (ADR-0013).
ANCILLARY_SUFFIXES = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".webp",
        ".bmp",
        ".tif",
        ".tiff",
        ".txt",
        ".nfo",
        ".cue",
        ".m3u",
        ".m3u8",
        ".pls",
        ".log",
        ".sfv",
        ".md5",
        ".url",
        ".pdf",
    }
)


def support_for(suffix: str) -> FormatSupport | None:
    """What the catalogue can do with ``suffix``, or ``None`` if unsupported.

    Case-insensitive: a library full of ``.MP3`` and ``.Flac`` is ordinary, and
    treating those as unsupported would be a silent omission.
    """
    return SUPPORTED_FORMATS.get(suffix.lower())


def reader_version_for(suffix: str) -> str | None:
    """The reader version a current observation of ``suffix`` must carry.

    The scanner compares this against the stored ``observer_version`` to decide
    whether an unchanged file nonetheless needs re-reading.
    """
    support = support_for(suffix)
    return support.reader_version if support is not None else None


def classify_suffix(suffix: str) -> FileKind:
    """Classify a file by extension alone, which is all traversal knows.

    Extension-based and honestly so. A ``.flac`` that turns out to be a WAV is
    classified here as supported audio and then recorded by the reader as
    malformed; the classification says what the file claims to be, and the
    parse outcome says what it is.
    """
    lowered = suffix.lower()
    if lowered in SUPPORTED_SUFFIXES:
        return FileKind.AUDIO_SUPPORTED
    if lowered in UNSUPPORTED_AUDIO_SUFFIXES:
        return FileKind.AUDIO_UNSUPPORTED
    if lowered in ANCILLARY_SUFFIXES:
        return FileKind.ANCILLARY
    return FileKind.OTHER


#: The HTTP media type for each detected container-and-codec pair.
#:
#: Keyed on what the *reader found*, never on the extension: a ``.m4a`` is an
#: MP4 container whatever it is named, and serving by extension is how a
#: mislabelled file ends up with a type that contradicts its bytes. MP4 holding
#: AAC or ALAC is ``audio/mp4`` in both cases; the browser, not this table,
#: decides whether it can decode ALAC.
_MEDIA_TYPES: dict[tuple[Container, AudioCodec], str] = {
    (Container.MP3, AudioCodec.MP3): "audio/mpeg",
    (Container.FLAC, AudioCodec.FLAC): "audio/flac",
    (Container.MP4, AudioCodec.AAC): "audio/mp4",
    (Container.MP4, AudioCodec.ALAC): "audio/mp4",
}


def media_type_for(container: str | None, codec: str | None) -> str | None:
    """The media type for a detected container and codec, or ``None``.

    ``None`` means the pair is not one this release serves, including the case
    where nothing was detected. The caller must refuse rather than fall back to
    guessing from the path.
    """
    if container is None or codec is None:
        return None
    try:
        key = (Container(container), AudioCodec(codec))
    except ValueError:
        return None
    return _MEDIA_TYPES.get(key)
