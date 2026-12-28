"""What can be asked about a file: its own identifiers, or a search (ADR-0057).

Nothing from the file's name or folder is ever part of a question.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from trackledger.analysis.text import normalise_for_matching
from trackledger.enrichment.matching import JOINING_WORDS, split_title, without_guests

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["identifiers", "rounded_duration", "search_query"]

_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_ISRC = re.compile(r"[A-Z]{2}[A-Z0-9]{3}\d{7}")
_UFID = "ufid:http://musicbrainz.org"
_MAX_WORDS: Final = 12
_DURATION_STEP: Final = 5
_DURATION_WINDOW: Final = 12.5


def identifiers(frames: Sequence[dict[str, Any]]) -> tuple[str | None, str | None]:
    """``(recording id, ISRC)`` from ``file_tags.raw_frames``.

    A kind with more than one distinct value is ignored. "MusicBrainz Release
    Track Id" is not a recording ID and matches none of these names.
    """
    ufid: set[str] = set()
    tagged: set[str] = set()
    isrcs: set[str] = set()
    for frame in frames:
        value = frame.get("value")
        if not isinstance(value, str):
            continue
        name, key = str(frame.get("id", "")).lower(), str(frame.get("key", "")).lower()
        if key == _UFID:
            ufid.update(str(UUID(found)) for found in _UUID.findall(value))
        elif name == "musicbrainz_trackid" or key.endswith(":musicbrainz track id"):
            tagged.update(str(UUID(found)) for found in _UUID.findall(value))
        elif name in ("tsrc", "isrc") or key.endswith(":isrc"):
            code = re.sub(r"[-\s]", "", value).upper()
            if _ISRC.fullmatch(code):
                isrcs.add(code)
    recording_ids = ufid or tagged
    return (
        next(iter(recording_ids)) if len(recording_ids) == 1 else None,
        next(iter(isrcs)) if len(isrcs) == 1 else None,
    )


def rounded_duration(seconds: float | None) -> int | None:
    if not seconds:
        return None
    return _DURATION_STEP * round(seconds / _DURATION_STEP)


def _words(text: str, *, drop_joining: bool) -> list[str]:
    words = [
        word
        for word in text.split()
        if any(char.isalnum() for char in word)
        and not (drop_joining and normalise_for_matching(word) in JOINING_WORDS)
    ]
    return ['"' + w.replace("\\", "\\\\").replace('"', '\\"') + '"' for w in words[:_MAX_WORDS]]


def search_query(artist: str | None, title: str | None, seconds: float | None) -> str | None:
    """The Lucene query, or ``None`` without both an artist and a title."""
    if not artist or not title:
        return None
    title_words = _words(split_title(title)[0], drop_joining=False)
    artist_words = _words(without_guests(artist), drop_joining=True)
    if not title_words or not artist_words:
        return None
    query = f"recording:({' AND '.join(title_words)}) AND artist:({' AND '.join(artist_words)})"
    # Rounded, so copies a second or two apart usually ask the same thing.
    centre = rounded_duration(seconds)
    if centre is not None:
        low = max(0, round((centre - _DURATION_WINDOW) * 1000))
        query += f" AND dur:[{low} TO {round((centre + _DURATION_WINDOW) * 1000)}]"
    return query
