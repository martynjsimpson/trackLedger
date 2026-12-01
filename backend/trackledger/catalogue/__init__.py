"""Catalogue: traversal, observation and scanning.

Release 0.2 reads the library and records what is there. It does not match,
compare, enrich or change anything, and nothing in this package writes to the
music library.

Release 0.2.5 extended the formats read from MP3 alone to MP3, FLAC and M4A.
The structure that made that cheap is worth keeping: traversal, hashing, file
identity, the scan lifecycle and the asset store are format-neutral, and
everything format-specific lives in :mod:`trackledger.catalogue.readers` behind
one shared observation contract, declared once in
:mod:`trackledger.catalogue.formats`.
"""

from trackledger.catalogue.formats import (
    SUPPORTED_FORMATS,
    SUPPORTED_SUFFIXES,
    AudioCodec,
    BitrateSource,
    Container,
    FormatSupport,
    classify_suffix,
    reader_version_for,
    support_for,
)
from trackledger.catalogue.observer import (
    CATALOGUE_READER_VERSION,
    OBSERVER_VERSION,
    ArtworkObservation,
    FileChangedDuringReadError,
    FileObservation,
    normalise_text,
    observe_file,
)
from trackledger.catalogue.traversal import (
    DEFAULT_QUARANTINE_DIR,
    ExclusionRules,
    SkipReason,
    TraversalResult,
    WalkEntry,
    normalise_path,
    walk_library,
)

__all__ = [
    "CATALOGUE_READER_VERSION",
    "DEFAULT_QUARANTINE_DIR",
    "OBSERVER_VERSION",
    "SUPPORTED_FORMATS",
    "SUPPORTED_SUFFIXES",
    "ArtworkObservation",
    "AudioCodec",
    "BitrateSource",
    "Container",
    "ExclusionRules",
    "FileChangedDuringReadError",
    "FileObservation",
    "FormatSupport",
    "SkipReason",
    "TraversalResult",
    "WalkEntry",
    "classify_suffix",
    "normalise_path",
    "normalise_text",
    "observe_file",
    "reader_version_for",
    "support_for",
    "walk_library",
]
