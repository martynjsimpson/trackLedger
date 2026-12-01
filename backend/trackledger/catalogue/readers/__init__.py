"""Per-format readers, behind one shared observation contract.

Adding a format means adding a module here and an entry in
:mod:`trackledger.catalogue.formats`. Nothing else in the catalogue — traversal,
hashing, identity, the scan lifecycle, search, the asset store — needs to know
which formats exist, which is what "format-neutral catalogue" means in practice.
"""

from trackledger.catalogue.readers.base import (
    MAX_ARTWORK_BYTES,
    ArtworkObservation,
    FileObservation,
)

__all__ = [
    "MAX_ARTWORK_BYTES",
    "ArtworkObservation",
    "FileObservation",
]
