"""TrackLedger backend: API, workers and persistence.

Release 0.1 is a deployment proof. It performs no music processing: there is no
scanning, no tag parsing, no fingerprinting and no filesystem mutation anywhere
in this package.
"""

from trackledger.__about__ import __version__

__all__ = ["__version__"]
