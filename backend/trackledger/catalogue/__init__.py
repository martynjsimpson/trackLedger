"""Catalogue: traversal, observation and scanning.

Release 0.2 reads the library and records what is there. It does not match,
compare, enrich or change anything, and nothing in this package writes to the
music library.
"""

from trackledger.catalogue.observer import (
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
    "DEFAULT_QUARANTINE_DIR",
    "OBSERVER_VERSION",
    "ArtworkObservation",
    "ExclusionRules",
    "FileChangedDuringReadError",
    "FileObservation",
    "SkipReason",
    "TraversalResult",
    "WalkEntry",
    "normalise_path",
    "normalise_text",
    "observe_file",
    "walk_library",
]
