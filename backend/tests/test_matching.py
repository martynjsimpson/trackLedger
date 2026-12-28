"""How a candidate recording is judged against a file (ADR-0057)."""

# mypy: disable-error-code="no-untyped-call"

from __future__ import annotations

from typing import Any

import pytest
from mutagen.id3 import UFID

from trackledger.enrichment.matching import FileFacts, judge, status_of
from trackledger.enrichment.question import identifiers, search_queries
from trackledger.providers.contract import Recording

GUESTED = [("David Guetta", " feat. "), ("Sia", "")]


def recording(
    title: str = "Titanium",
    credit: list[tuple[str, str]] = GUESTED,
    length_ms: int | None = 245_000,
    **more: Any,
) -> Recording:
    return Recording(
        recording_id=more.pop("recording_id", "4c49ff0b-4824-423b-bb84-0fa97a5a7679"),
        title=title,
        length_ms=length_ms,
        artist_credit=[
            {"name": name, "artist_name": name, "artist_id": None, "joinphrase": join}
            for name, join in credit
        ],
        **more,
    )


def facts(artist: str, title: str, seconds: float = 245.0, path: str = "a.mp3") -> FileFacts:
    return FileFacts(artist, title, seconds, path)


def one(artist: str) -> list[tuple[str, str]]:
    return [(artist, "")]


GUEST = "David Guetta feat. Sia"


@pytest.mark.parametrize(
    ("file", "candidate", "expected", "verdict"),
    [
        (facts(GUEST, "Titanium"), recording(), "aaaa", "holds_up"),
        (facts("David Guetta", "Titanium (feat. Sia)"), recording(), "aaaa", "holds_up"),
        (facts("David Guetta & Sia", "Titanium"), recording(), "aaaa", "holds_up"),
        (facts("David Guetta", "Titanium"), recording(), "paaa", "holds_up"),
        (facts(GUEST, "Titanium"), recording(credit=one("David Guetta")), "paaa", "holds_up"),
        (facts("David Guetta feat. Rihanna", "Titanium"), recording(), "daaa", "different"),
        (facts(GUEST, "Titanium (Extended Mix)"), recording(), "aada", "different"),
        (facts("David Guetta", "Titanium (Original Mix)"), recording(), "paaa", "holds_up"),
        (
            facts("David Guetta", "Titanium (Alesso Remix)"),
            recording("Titanium (Nicky Romero remix)"),
            "pada",
            "different",
        ),
        (facts(GUEST, "Titanium"), recording("Titanium (Spanish version)"), "aada", "different"),
        (facts(GUEST, "Titanium"), recording(disambiguation="live, 1991"), "aada", "different"),
        (facts(GUEST, "Titanium - Remastered 2011"), recording(), "aaaa", "holds_up"),
        (facts(GUEST, "Titanium", 251), recording(), "aaap", "possible"),
        (facts(GUEST, "カキ"), recording("ガキ"), "apaa", "possible"),
        (facts(GUEST, "Titanium"), recording(length_ms=None), "aaau", "possible"),
        (
            facts(GUEST, "Titanium", path="x/Titanium (Extended Mix).mp3"),
            recording(),
            "aaua",
            "possible",
        ),
        (
            facts("Queen", "Bohemian Rapsody"),
            recording("Bohemian Rhapsody", one("Queen")),
            "apaa",
            "possible",
        ),
        (
            facts("Pink Floyd", "Shine On, Part 1"),
            recording("Shine On, Part 2", one("Pink Floyd")),
            "adaa",
            "different",
        ),
        (
            facts("Florence and the Machine", "Dog Days Are Over"),
            recording("Dog Days Are Over", one("Florence + the Machine")),
            "aaaa",
            "holds_up",
        ),
        (
            facts("Band", "Leaving Ft. Worth"),
            recording("Leaving Ft. Lauderdale", one("Band")),
            "pdaa",
            "different",
        ),
        (
            facts("Band", "A Feat of Arms"),
            recording("A Feat of Daring", one("Band")),
            "ppaa",
            "possible",
        ),
        (
            facts("Band", "A Feat of Arms"),
            recording("A Feat of Arms", one("Band")),
            "aaaa",
            "holds_up",
        ),
        (
            facts("Band", "Leaving Ft. Worth"),
            recording("Leaving", one("Band")),
            "ppaa",
            "possible",
        ),
        (
            facts("David Guetta feat. Rihanna", "Titanium"),
            recording("Titanium (feat. Sia)", one("David Guetta")),
            "daaa",
            "different",
        ),
        (
            facts("David Guetta", "Titanium"),
            recording("Titanium (feat. Sia)", one("David Guetta")),
            "paaa",
            "holds_up",
        ),
        (facts("David Guetta", "Titanium feat. Sia"), recording(), "aaaa", "holds_up"),
    ],
)
def test_a_candidate_is_judged_fact_by_fact(
    file: FileFacts, candidate: Recording, expected: str, verdict: str
) -> None:
    judged = judge(file, candidate, "search")

    found = "".join(judged.comparison[f][0] for f in ("artist", "title", "version", "duration"))
    assert (found, judged.verdict) == (expected, verdict)


def test_two_that_hold_up_are_ambiguous() -> None:
    file = facts(GUEST, "Titanium")
    other = recording(recording_id="00000000-0000-0000-0000-000000000001")

    status, reason, kept = status_of(
        [judge(file, recording(), "search"), judge(file, other, "search")], asked=True
    )

    assert (status, reason, len(kept)) == ("ambiguous", "several_matches", 2)


def test_of_equals_the_most_released_comes_before_the_closest_in_length() -> None:
    file = facts(GUEST, "Titanium")
    release: dict[str, Any] = {"secondary_types": []}
    single = recording(recording_id="00000000-0000-0000-0000-000000000001", releases=[release])
    everywhere = recording(length_ms=246_000, releases=[release] * 3)

    _status, reason, kept = status_of(
        [judge(file, single, "search"), judge(file, everywhere, "search")], asked=True
    )

    assert reason == "several_matches"
    assert [c.recording for c in kept] == [everywhere, single]


def test_an_identifier_leading_elsewhere_is_ambiguous() -> None:
    file = facts(GUEST, "Titanium")
    longer = recording(length_ms=252_000, recording_id="00000000-0000-0000-0000-000000000001")

    status, reason, _kept = status_of(
        [judge(file, longer, "recording_id"), judge(file, recording(), "search")], asked=True
    )

    assert (status, reason) == ("ambiguous", "identifier_conflict")


def test_only_real_recording_ids_and_codes_are_read_from_the_file() -> None:
    mbid = "4c49ff0b-4824-423b-bb84-0fa97a5a7679"
    ufid = UFID(owner="http://musicbrainz.org", data=mbid.encode())
    frames = [
        {"id": "UFID", "key": ufid.HashKey, "value": repr(ufid)},
        {"id": "TXXX", "key": "TXXX:MusicBrainz Release Track Id", "value": mbid[::-1]},
        {"id": "TSRC", "key": "TSRC", "value": "gb-28k-11-00036"},
    ]

    assert identifiers(frames) == (mbid, "GB28K1100036")
    assert identifiers(frames[1:2]) == (None, None)
    assert identifiers([frames[2], {"id": "ISRC", "key": "isrc", "value": "USAAA1100001"}]) == (
        None,
        None,
    )


def test_the_search_holds_words_and_a_rounded_duration_only() -> None:
    query = search_queries('Guetta & "Co" feat. Sia', "Titanium (Extended Mix)", 244.0)

    assert query == [
        'recording:("Titanium") AND artist:("Guetta" AND "\\"Co\\"") AND dur:[232500 TO 257500]'
    ]
    assert search_queries(None, "Titanium", 244.0) == []


@pytest.mark.parametrize(
    ("artist", "title", "asked"),
    [
        ("Band", "Leaving Ft. Worth", ['"Leaving" AND "Ft." AND "Worth"', '"Leaving"']),
        ("Guetta feat. Sia", "Titanium feat. Sia", ['"Titanium"']),
    ],
)
def test_words_after_a_bare_ft_are_searched_for_unless_the_artist_names_them(
    artist: str, title: str, asked: list[str]
) -> None:
    queries = search_queries(artist, title, None)

    assert [query.split(" AND artist:")[0] for query in queries] == [
        f"recording:({words})" for words in asked
    ]
