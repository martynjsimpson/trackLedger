"""Making real-world text safe to store, without pretending it was clean.

PostgreSQL will not accept everything a music library contains. Three things in
particular come back from a real collection and are rejected outright:

- **NUL characters.** ID3 uses NUL to separate multiple values in one frame, and
  non-conforming taggers leave them embedded in the text. PostgreSQL rejects
  ``\\x00`` in ``text`` and ``jsonb`` with no way to escape it.
- **Lone surrogates.** A filename whose bytes are not valid UTF-8 comes back from
  the filesystem with ``surrogateescape`` markers in it. Those are not characters
  and cannot be encoded for transmission to the server.
- **Values longer than the column.** ``genre`` is ``varchar(256)``; a file with
  sixty genre values joined for display is not unusual, and is longer than that.

Before release 0.2.3 none of this was handled. The values went straight from
Mutagen into fixed-width columns, so the first awkward file in a real library
raised ``DataError`` — which is not an ``OSError``, so it escaped the scanner's
per-file handler, failed the whole scan and discarded the uncommitted batch with
it. A 20,000-file library stopped at whatever the last commit happened to be.

The fixture library never triggered it because its tags were written by this
project and were well-behaved. That is the same mistake as the missing library
row in 0.2.1: the test data was too polite to find the bug.

**Nothing is lost by cleaning.** ``file_tags.raw_frames`` keeps every frame as it
was read (CAT-03), so the typed columns are a searchable, display-sized copy —
and a copy being lossy is the existing design, not a new compromise. What is
*not* acceptable is losing the file, which is what happened before.

Column limits are read from the models themselves rather than repeated here, so
widening a column cannot leave a stale constant behind.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING, Any

from sqlalchemy import String

if TYPE_CHECKING:
    from trackledger.persistence.base import Base

__all__ = ["REPLACEMENT", "clean", "clean_json", "column_limit", "fit"]

#: What an unrepresentable character becomes. U+FFFD is the standard signal for
#: "something was here that could not be decoded", so it is visible in the
#: interface rather than silently dropped.
REPLACEMENT = "�"


def clean(value: str | None) -> str | None:
    """Return ``value`` with anything PostgreSQL cannot store removed.

    Strips NUL characters and replaces lone surrogates. Returns ``None`` for
    ``None`` and for a value that is empty once cleaned, so an all-NUL frame
    reads as absent rather than as an empty string.
    """
    if value is None:
        return None

    if "\x00" in value:
        # NUL is ID3's multi-value separator; treat it as one.
        value = value.replace("\x00", " ")

    # Cheap test first: the vast majority of values are already clean, and this
    # runs once per tag per file.
    if not value.isascii():
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            value = value.encode("utf-8", "replace").decode("utf-8", "replace")

    value = value.strip()
    return value or None


def fit(value: str | None, limit: int | None) -> str | None:
    """Clean ``value`` and truncate it to ``limit`` characters.

    Truncation is by character, not byte: the column is ``varchar(n)``, which
    PostgreSQL counts in characters.
    """
    cleaned = clean(value)
    if cleaned is None or limit is None or len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].strip() or None


def clean_json(value: Any) -> Any:
    """Recursively clean a structure destined for a ``jsonb`` column.

    ``raw_frames`` holds whatever the file contained, so it is exactly where a
    stray NUL arrives. Keys are cleaned too: a frame id is text as well.
    """
    match value:
        case str():
            # Not `clean`: an empty string inside a JSON document is meaningful
            # and must not become null.
            cleaned = clean(value)
            return "" if cleaned is None else cleaned
        case dict():
            return {str(clean(str(k)) or ""): clean_json(v) for k, v in value.items()}
        case list():
            return [clean_json(item) for item in value]
        case _:
            return value


@cache
def column_limit(model: type[Base], name: str) -> int | None:
    """The declared length of a ``String`` column, or ``None`` if unbounded.

    Read from the model so that widening a column takes effect here with no
    second place to remember.
    """
    column = model.__table__.columns.get(name)
    if column is None:  # pragma: no cover - defensive
        return None
    return column.type.length if isinstance(column.type, String) else None
