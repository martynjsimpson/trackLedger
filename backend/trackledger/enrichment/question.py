"""What can be asked about a file: its own identifiers, or a search (ADR-0057).

Nothing from the file's name or folder is ever part of a question.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from trackledger.analysis.text import normalise_for_matching
from trackledger.enrichment.matching import (
    JOINING_WORDS,
    split_title,
    unbracketed_guests,
    without_guests,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["identifiers", "rounded_duration", "search_queries"]

_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_ISRC = re.compile(r"[A-Z]{2}[A-Z0-9]{3}\d{7}")
_UFID = "ufid:http://musicbrainz.org"
_MAX_WORDS: Final = 12
_DURATION_STEP: Final = 5
_DURATION_WINDOW: Final = 12.5
_BRACKETED = re.compile(r"[(\[{][^)\]}]*[)\]}]")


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


def search_queries(artist: str | None, title: str | None, seconds: float | None) -> list[str]:
    """Lucene queries to try in order; none without both an artist and a title.

    A bare "feat" or "ft" followed by words the artist does not name may be part
    of the title ("Leaving Ft. Worth"), so the whole title is asked for first.
    """
    if not artist or not title:
        return []
    core = split_title(title)[0]
    titles = [core]
    named = set(normalise_for_matching(artist).split()) | JOINING_WORDS
    guests = unbracketed_guests(title)
    if any(set(normalise_for_matching(guest).split()) - named for guest in guests):
        whole = _BRACKETED.sub(" ", title)
        titles = [whole, core]

    artist_words = _words(without_guests(artist), drop_joining=True)
    # Rounded, so copies a second or two apart usually ask the same thing.
    centre = rounded_duration(seconds)
    span = ""
    if centre is not None:
        low = max(0, round((centre - _DURATION_WINDOW) * 1000))
        span = f" AND dur:[{low} TO {round((centre + _DURATION_WINDOW) * 1000)}]"
    return [
        f"recording:({' AND '.join(words)}) AND artist:({' AND '.join(artist_words)}){span}"
        for text in titles
        if (words := _words(text, drop_joining=False)) and artist_words
    ]
