"""Encoded-audio payload extraction, one rule per container.

The registry mirrors :mod:`trackledger.catalogue.readers`, and for the same
reason: which formats exist is declared once, in
:mod:`trackledger.catalogue.formats`, and everything format-specific lives
behind a shared contract. Adding a container means adding a module here and an
entry in that registry — nothing in the analysis engine, the grouping code or
the review interface knows which containers can be hashed.

Each rule is versioned independently of the others, because they will not change
together. If the MP4 sample walk improves, MP4 evidence is recomputed and the
owner's MP3 payload hashes stay valid — the same discipline per-format reader
versions apply to scanning ([ADR-0014](../../../../docs/adr/0014-per-format-reader-versions.md)).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from trackledger.analysis.payload import flac, mp3, mp4
from trackledger.analysis.payload.base import (
    PayloadResult,
    PayloadUncertainError,
    PayloadUnsupportedError,
)
from trackledger.catalogue.formats import Container

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

__all__ = [
    "PAYLOAD_ALGORITHMS",
    "PayloadResult",
    "PayloadUncertainError",
    "PayloadUnsupportedError",
    "algorithm_for",
    "extract_payload",
]

#: Container to extractor.
_EXTRACTORS: dict[Container, Callable[..., PayloadResult]] = {
    Container.MP3: mp3.extract,
    Container.FLAC: flac.extract,
    Container.MP4: mp4.extract,
}

#: The algorithm and version each container's rule currently uses. Read by the
#: engine to decide whether stored evidence is stale, so a version bump here is
#: the single action that invalidates exactly that container's payload hashes.
PAYLOAD_ALGORITHMS: dict[Container, tuple[str, str]] = {
    Container.MP3: (mp3.ALGORITHM, mp3.VERSION),
    Container.FLAC: (flac.ALGORITHM, flac.VERSION),
    Container.MP4: (mp4.ALGORITHM, mp4.VERSION),
}


def algorithm_for(container: str | None) -> tuple[str, str] | None:
    """The algorithm and version for ``container``, or ``None`` if there is none.

    Takes the stored string rather than the enum, because that is what a
    revision row holds and ``NULL`` is a real value there: a file that failed to
    parse has no container, and asking for its payload rule must answer
    "there isn't one" rather than raise.
    """
    if container is None:
        return None
    try:
        resolved = Container(container)
    except ValueError:
        return None
    return PAYLOAD_ALGORITHMS.get(resolved)


def extract_payload(path: Path, container: str, *, file_size: int) -> PayloadResult:
    """Extract ``path``'s encoded-audio payload hash.

    Args:
        path: The file, opened read-only. Nothing here writes, renames or
            touches anything.
        container: The container the scan detected — not the extension. An
            ``.m4a`` that turned out to be something else was recorded as
            malformed and has no container, and so reaches no extractor.
        file_size: The size the scan observed, used to find trailing tags and
            to bound reads.

    Raises:
        PayloadUnsupportedError: No rule applies to this container or codec.
        PayloadUncertainError: A rule applies but could not establish the boundaries.
        OSError: The file could not be read.
    """
    try:
        resolved = Container(container)
    except ValueError as exc:
        raise PayloadUnsupportedError(f"no payload rule for container '{container}'") from exc

    extractor = _EXTRACTORS.get(resolved)
    if extractor is None:  # pragma: no cover - the registry and _EXTRACTORS agree
        raise PayloadUnsupportedError(f"no payload rule for container '{container}'")
    return extractor(path, file_size=file_size)
