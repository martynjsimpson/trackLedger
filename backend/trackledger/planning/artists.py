"""Finding a credited artist in the tags and writing its chosen name, as pure functions.

An artist is a provider's id on an accepted match (ADR-0076); a chosen name
merges nobody (ADR-0077). Whatever cannot be found for certain is left alone.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from functools import lru_cache
from typing import Final

from trackledger.analysis.text import normalise_for_matching
from trackledger.planning.credits import guest_lists, main_artist

__all__ = [
    "EMPTY",
    "Book",
    "Chosen",
    "Credited",
    "Identity",
    "NameUse",
    "Named",
    "Place",
    "action_of",
    "apply_names",
    "find",
    "locate",
    "name_key",
    "spelling_form",
]

#: ``(provider, artist_id)``.
Identity = tuple[str, str]

#: What may stand between one artist and the next.
_SEPARATOR: Final = re.compile(
    r"[,;&+/()\[\]{}]"
    r"|(?<![^\s()\[\]{}])(?:and|x|with|vs|versus|pres|presents|feat|ft|featuring)(?:\.(?!\S)|(?![^\s(\[]))",
    re.I,
)
#: How many separators one name may hold.
_PARTS: Final = 12


@dataclass(frozen=True, slots=True)
class Credited:
    """One artist of an accepted match's credit."""

    artist_id: str | None
    #: As credited, and the artist's own name.
    name: str
    provider_name: str
    disambiguation: str | None = None


@dataclass(frozen=True, slots=True)
class Place:
    field: str
    start: int
    end: int
    #: Which artist of the credit.
    index: int


@dataclass(frozen=True, slots=True)
class Chosen:
    """The owner's mapping for one artist."""

    name: str
    change: frozenset[str] = frozenset()
    keep: frozenset[str] = frozenset()
    unmatched: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Book:
    """The mappings in force, and who is written how across the library."""

    mappings: Mapping[Identity, Chosen] = dataclass_field(default_factory=dict)
    #: The artists known by each :func:`name_key`.
    known: Mapping[str, set[Identity]] = dataclass_field(default_factory=dict)
    #: Unmatched spellings the owner ticked, with whose they are.
    ticked: Mapping[str, list[Identity]] = dataclass_field(default_factory=dict)

    @classmethod
    def of(
        cls, mappings: Mapping[Identity, Chosen], known: Mapping[str, set[Identity]] | None = None
    ) -> Book:
        ticked: dict[str, list[Identity]] = {}
        for identity, chosen in mappings.items():
            for spelling in chosen.unmatched:
                ticked.setdefault(spelling, []).append(identity)
        return cls(mappings, known or {}, ticked)

    def spellings(self, identity: Identity) -> Sequence[str]:
        """What else to look for when finding this artist."""
        chosen = self.mappings.get(identity)
        return () if chosen is None else (chosen.name, *chosen.change)

    def shared(self, spelling: str, identity: Identity) -> bool:
        """Whether another known artist is written that way too."""
        return bool(self.known.get(name_key(spelling), set()) - {identity})


EMPTY: Final = Book()


@dataclass(frozen=True, slots=True)
class NameUse:
    identity: Identity
    field: str
    written: str
    name: str


@dataclass(frozen=True, slots=True)
class Named:
    """The values with chosen names written into them."""

    values: dict[str, str | None]
    used: tuple[NameUse, ...] = ()
    #: An unmatched spelling was left because another artist has it too.
    shared: bool = False


def spelling_form(value: str) -> str:
    """Case, accents, punctuation, spaces and "and" do not count."""
    value = unicodedata.normalize("NFC", value)
    latin = all("LATIN" in unicodedata.name(c, "") for c in value if c.isalpha())
    # An accent is spelling on a Latin letter and another letter elsewhere.
    form = normalise_for_matching(value) if latin else re.sub(r"[\W_]+", " ", value).casefold()
    return "".join(word for word in form.split() if word != "and")


@lru_cache(maxsize=65536)
def name_key(value: str) -> str:
    # A name may be all punctuation, such as "!!!".
    return spelling_form(value) or unicodedata.normalize("NFC", value).strip().casefold()


def _balanced(value: str) -> bool:
    opened: list[str] = []
    for char in value:
        if char in "([{":
            opened.append(char)
        elif char in ")]}" and (not opened or "([{".index(opened.pop()) != ")]}".index(char)):
            return False
    return not opened


def _trimmed(text: str, start: int, end: int) -> tuple[int, int]:
    part = text[start:end]
    return start + len(part) - len(part.lstrip()), start + len(part.rstrip())


def _unpaired(text: str) -> set[int]:
    """Where a bracket stands without its partner."""
    opened: list[int] = []
    alone = set()
    for position, char in enumerate(text):
        if char in "([{":
            opened.append(position)
        elif char in ")]}":
            if opened and "([{".index(text[opened[-1]]) == ")]}".index(char):
                opened.pop()
            else:
                alone.add(position)
    return alone | set(opened)


def _same(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def find(text: str, names: Sequence[str]) -> tuple[int, int] | None:
    """The one place in ``text`` that is one of ``names``, standing between separators.

    Never takes a joiner or a bracket with the name, unless they are part of a
    name as it is known.
    """
    keys = {name_key(name) for name in names if name}
    exact = {_same(name) for name in names}
    separators = list(_SEPARATOR.finditer(text))
    joiners = [found for found in separators if found[0] not in "()[]{}"]
    opening = {found.start() for found in joiners}
    closing = {found.end() for found in joiners}
    alone = _unpaired(text)
    starts = [0, *(found.end() for found in separators)]
    ends = [*(found.start() for found in separators), len(text)]
    hits: set[tuple[int, int]] = set()
    for number, start in enumerate(starts):
        for end in ends[number : number + _PARTS]:
            a, b = _trimmed(text, start, end)
            if a >= b or name_key(text[a:b]) not in keys:
                continue
            if (
                _same(text[a:b]) not in exact
                and (
                    a in opening
                    or b in closing
                    or not _balanced(text[a:b])
                    # A stray bracket beside it may be the rest of the name.
                    or len(text[:a].rstrip()) - 1 in alone
                    or len(text) - len(text[b:].lstrip()) in alone
                )
            ):
                continue
            hits.add((a, b))

    def loses(outer: tuple[int, int], inner: tuple[int, int]) -> bool:
        """Which of two nested places to drop: True for the inner one."""
        longer = text[slice(*outer)]
        return name_key(longer) != name_key(text[slice(*inner)]) or _same(longer) in exact

    nested = [
        (outer, inner)
        for outer in hits
        for inner in hits
        if outer != inner and outer[0] <= inner[0] and inner[1] <= outer[1]
    ]
    hits -= {inner if loses(outer, inner) else outer for outer, inner in nested}
    return hits.pop() if len(hits) == 1 else None


def locate(
    artist: str | None,
    title: str | None,
    album_artist: str | None,
    credit: Sequence[Credited],
    provider: str,
    book: Book = EMPTY,
) -> list[Place]:
    """Where each artist of ``credit`` stands in the values; only the certain places."""
    names = [
        (
            (part.name, part.provider_name, *book.spellings((provider, part.artist_id)))
            if part.artist_id
            else (part.name, part.provider_name)
        )
        for part in credit
    ]
    found: list[Place] = []
    if artist and len(credit) == 1 and not _SEPARATOR.search(artist):
        a, b = _trimmed(artist, 0, len(artist))
        if a < b:
            found.append(Place("artist", a, b, 0))
    else:
        for index in range(len(credit)):
            if artist and (span := find(artist, names[index])):
                found.append(Place("artist", *span, index))
    if title:
        regions = guest_lists(title)
        for index in range(len(credit)):
            spans = [
                (start + span[0], start + span[1])
                for start, end in regions
                if (span := find(title[start:end], names[index]))
            ]
            if len(spans) == 1:
                found.append(Place("title", *spans[0], index))

    # Two artists claiming the same words: neither is certain.
    certain = [
        place
        for place in found
        if not any(
            other is not place
            and other.field == place.field
            and other.start < place.end
            and place.start < other.end
            for other in found
        )
    ]
    if album_artist and (whole := album_artist.strip()):
        wanted = name_key(whole)
        texts = {"artist": artist, "title": title}
        theirs = {
            place.index
            for place in certain
            if wanted
            in {
                name_key(value)
                for value in (
                    *names[place.index],
                    (texts[place.field] or "")[place.start : place.end],
                )
            }
        }
        if len(theirs) == 1:
            a, b = _trimmed(album_artist, 0, len(album_artist))
            certain.append(Place("album_artist", a, b, theirs.pop()))
    return certain


def action_of(spelling: str, chosen: Chosen) -> str:
    """``name``, ``change``, ``keep`` or ``new``."""
    if spelling in chosen.keep:
        return "keep"
    if spelling == chosen.name:
        return "name"
    if spelling in chosen.change or name_key(spelling) == name_key(chosen.name):
        return "change"
    return "new"


def apply_names(
    values: Mapping[str, str | None],
    credit: Sequence[Credited] | None,
    provider: str,
    book: Book,
) -> Named:
    """``values`` with each mapped artist's chosen name; ``credit`` None without a match."""
    after = dict(values)
    used: list[NameUse] = []
    if not book.mappings:
        return Named(after)

    def put(name: str, start: int, end: int, identity: Identity) -> None:
        value = after[name] or ""
        chosen = book.mappings[identity]
        written = value[start:end]
        if action_of(written, chosen) != "change":
            return
        after[name] = value[:start] + chosen.name + value[end:]
        used.append(NameUse(identity, name, written, chosen.name))

    if credit is not None:
        # Finding names costs; only a mapped artist's place is of any use.
        if not any((provider, part.artist_id or "") in book.mappings for part in credit):
            return Named(after)
        places = locate(
            values.get("artist"),
            values.get("title"),
            values.get("album_artist"),
            credit,
            provider,
            book,
        )
        # Two artists of one track written alike could not be told apart afterwards.
        written = [
            {name_key(part.name)}
            | {name_key(c.name) for c in [book.mappings.get((provider, part.artist_id or ""))] if c}
            for part in credit
        ]
        # Last first, so that earlier positions still hold.
        for place in sorted(places, key=lambda p: -p.start):
            artist_id = credit[place.index].artist_id
            chosen = book.mappings.get((provider, artist_id or ""))
            if (
                artist_id
                and chosen is not None
                and not any(
                    name_key(chosen.name) in theirs
                    for other, theirs in zip(credit, written, strict=True)
                    if other.artist_id != artist_id
                )
            ):
                put(place.field, place.start, place.end, (provider, artist_id))
        return Named(after, tuple(reversed(used)))

    shared = False
    for name in ("artist", "album_artist"):
        value = values.get(name)
        if not value:
            continue
        main = main_artist(value)
        owners = book.ticked.get(main)
        if not owners:
            continue
        if len(owners) > 1 or book.shared(main, owners[0]):
            shared = True
            continue
        start = value.find(main)
        if start >= 0 and main != book.mappings[owners[0]].name:
            # Ticked, so it is changed however differently it is spelled.
            chosen = book.mappings[owners[0]]
            if main not in chosen.keep:
                after[name] = value[:start] + chosen.name + value[start + len(main) :]
                used.append(NameUse(owners[0], name, main, chosen.name))
    return Named(after, tuple(used), shared)
