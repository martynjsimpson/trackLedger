"""Over many invented credits: a chosen name changes itself and nothing else, once."""

from __future__ import annotations

import itertools
import random
import uuid

import pytest

from trackledger.planning.answers import Answers, Match, MatchField, answer_proposals, tidy
from trackledger.planning.artists import Book, Chosen, Credited
from trackledger.planning.credits import rewrite

_NAMES = (
    "Sunn O)))",
    "!!!",
    "(G)I-DLE",
    "Earth, Wind & Fire",
    "Tyler, The Creator",
    "Simon & Garfunkel",
    "Above & Beyond",
    "The The",
    "Sia",
    "Sia Furler",
    "Nirvana (UK)",
    "米津玄師",
    "Кино",
    "AC/DC",
    "And One",
    "X Ambassadors",
    "Kaskade",
    "Florence and the Machine",
    "Snoop Lion",
    "Tiësto",
)
#: The name chosen instead, where it is not the credited one.
_OTHER = {
    "Kaskade": "Kaskade (UK)",
    "Snoop Lion": "Snoop Dogg",
    "Sia": "Sia Furler",
    "Кино": "Kino & Co",
}
_JOINERS = (" & ", ", ", " and ", ", and ", " x ", " vs. ", " + ", " / ", " with ")
_GUEST = (" feat. ", " ft ", ", feat. ")
_TITLES = ("Song", "Song - Radio Edit", "Song (Remix)", "Song [Live]")


def _case(rng: random.Random) -> tuple[list[Credited], Book, list[list[str]], list[str]]:
    """``(credit, book, the ways each artist may end up, how each is written)``."""
    names = rng.sample(_NAMES, rng.randint(1, 3))
    credit = [Credited(str(uuid.UUID(int=_NAMES.index(n) + 1)), n, n) for n in names]
    mappings, written, may = {}, [], []
    for part in credit:
        chosen = _OTHER.get(part.name, part.name)
        spelled = rng.choice([part.name, part.name.upper(), part.name.lower(), chosen])
        written.append(spelled)
        if rng.random() < 0.75:
            change = frozenset({part.name}) if chosen != part.name else frozenset()
            mappings[("musicbrainz", part.artist_id or "")] = Chosen(chosen, change)
            may.append(list(dict.fromkeys([spelled, chosen])))
        else:
            may.append([spelled])
    return credit, Book.of(mappings), may, written


def _values(rng: random.Random, count: int) -> tuple[str, str, list[str]]:
    """Templates of an artist and a title, with a slot for each artist."""
    slots = [f"{{{n}}}" for n in range(count)]
    joiners = [rng.choice(_JOINERS) for _ in slots[1:]]
    title = rng.choice(_TITLES)
    if count > 1 and rng.random() < 0.3:
        joiners[-1] = rng.choice(_GUEST)
    elif count > 1 and rng.random() < 0.3:
        slots, guest = slots[:-1], slots[-1]
        joiners = joiners[:-1]
        title = f"{title} (feat. {guest})"
    artist = "".join(a + b for a, b in zip(slots, [*joiners, ""], strict=True))
    return artist, title, joiners


def _run(tags: dict[str, str | None], match: Match, book: Book, on: bool) -> dict[str, str]:
    """Every value the proposals for one file would write."""
    answers = Answers(uuid.UUID(int=1), uuid.UUID(int=2), "a.mp3", tags, {}, frozenset(), match)
    library, policy = uuid.UUID(int=3), uuid.UUID(int=4)
    proposals, _held = answer_proposals(answers, library_id=library, policy_id=policy)
    tidied = tidy(
        answers,
        proposals,
        library_id=library,
        policy_id=policy if on else None,
        book=book,
    )
    changes = [c for p in tidied.proposals for c in p.changes]
    assert len({c["field"] for c in changes}) == len(changes)
    return {c["field"]: c["after"] for c in changes}


def _match(credit: list[Credited], joiners: list[str], fields: tuple[MatchField, ...]) -> Match:
    names = tuple(
        (part.name, joiners[n] if n < len(joiners) else "") for n, part in enumerate(credit)
    )
    return Match(
        "musicbrainz",
        str(uuid.UUID(int=5)),
        "Song",
        "",
        "u",
        fields,
        names=names,
        artists=tuple(credit),
    )


@pytest.mark.parametrize("on", [True, False])
def test_only_the_artists_own_name_changes_and_only_once(on: bool) -> None:
    rng = random.Random(54)  # noqa: S311
    for _ in range(3000):
        credit, book, may, written = _case(rng)
        artist, title, joiners = _values(rng, len(credit))
        tags: dict[str, str | None] = {
            "artist": artist.format(*written),
            "title": title.format(*written),
        }
        match = _match(credit, joiners, ())

        after = {**tags, **_run(tags, match, book, on)}

        allowed: list[tuple[str | None, str | None]] = []
        for names in itertools.product(*may):
            values = (artist.format(*names), title.format(*names))
            allowed.append(values)
            if on:
                result = rewrite(*values, match.names)
                if result.status == "rewrite":
                    allowed.append((result.artist, result.title))
        # Tidying alone reads the credit as written, so it may differ from the above.
        if on:
            plain = rewrite(tags["artist"], tags["title"], match.names)
            if plain.status == "rewrite":
                allowed.append((plain.artist, plain.title))
        assert (after["artist"], after["title"]) in allowed, (tags, book.mappings)
        assert _run(after, match, book, on) == {}, (tags, after, book.mappings)


@pytest.mark.parametrize("on", [True, False])
def test_with_an_accepted_artist_applying_once_is_enough(on: bool) -> None:
    rng = random.Random(540)  # noqa: S311
    for _ in range(3000):
        credit, book, _may, written = _case(rng)
        artist, title, joiners = _values(rng, len(credit))
        tags: dict[str, str | None] = {
            "artist": artist.format(*written),
            "title": title.format(*written),
        }
        accepted = artist.format(*(part.name for part in credit))
        match = _match(credit, joiners, (MatchField("artist", accepted, replace=True),))

        after = {**tags, **_run(tags, match, book, on)}

        assert _run(after, match, book, on) == {}, (tags, accepted, after, book.mappings)


@pytest.mark.parametrize("on", [True, False])
def test_a_guest_under_its_chosen_name_is_not_added_again(on: bool) -> None:
    credit = [
        Credited(str(uuid.UUID(int=1)), "Tiësto", "Tiësto"),
        Credited(str(uuid.UUID(int=2)), "Snoop Lion", "Snoop Lion"),
    ]
    book = Book.of(
        {("musicbrainz", str(uuid.UUID(int=2))): Chosen("Snoop Dogg", frozenset({"Snoop Lion"}))}
    )
    accepted = MatchField("artist", "Tiësto feat. Snoop Lion", replace=True)
    match = _match(credit, [" feat. "], (accepted,))
    tags: dict[str, str | None] = {"artist": "Tiesto ft Snoop Lion", "title": "Song"}

    after = {**tags, **_run(tags, match, book, on)}

    assert after == (
        {"artist": "Tiësto", "title": "Song (feat. Snoop Dogg)"}
        if on
        else {"artist": "Tiësto feat. Snoop Dogg", "title": "Song"}
    )
    assert _run(after, match, book, on) == {}
