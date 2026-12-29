"""Which release an album comes from, and how MusicBrainz's answers about releases are read."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from trackledger.enrichment import albums
from trackledger.providers import http as transport
from trackledger.providers.contract import Outcome
from trackledger.providers.musicbrainz import MusicBrainz, _reply

ARTISTS = ["G", "S"]
ANSWERS = Path(__file__).parent / "musicbrainz"


def release(
    title: str,
    primary: str,
    date: str | None,
    secondary: tuple[str, ...] = (),
    status: str = "Official",
    group: str | None = None,
    form: str = "CD",
    artists: tuple[str, ...] = ("G",),
    disc: int = 1,
    track: int = 1,
    first: str | None = None,
) -> dict[str, Any]:
    return {
        "id": f"{title}|{date}|{form}|{track}",
        "title": title,
        "credit": "/".join(artists),
        "date": date,
        "status": status,
        "group_id": group or title,
        "primary_type": primary,
        "secondary_types": list(secondary),
        "format": form,
        "artist_ids": list(artists),
        "group_first_date": first or date,
        "disc": disc,
        "track": track,
    }


HITS = release("Hits", "Album", "2010", ("Compilation",), artists=(albums.VARIOUS_ARTISTS,))


@pytest.mark.parametrize(
    ("releases", "status", "reason", "chosen"),
    [
        pytest.param(
            [release("T", "Single", "2011-08-05"), release("Beat", "Album", "2011-08-26")],
            "clear",
            "earliest_album",
            "Beat",
            id="album beats earlier single",
        ),
        pytest.param(
            [HITS, release("LP", "Album", "2011")], "clear", "earliest_album", "LP", id="hits"
        ),
        pytest.param(
            [HITS, release("S", "Single", "2011")], "clear", "earliest_single", "S", id="single"
        ),
        pytest.param(
            [release("Remixes", "EP", "2012-01", ("Remix",))],
            "clear",
            "earliest_single",
            "Remixes",
            id="remix EP",
        ),
        pytest.param([HITS], "review", "only_other_releases", None, id="only compilations"),
        pytest.param(
            [release("Live", "Album", "2010", ("Live",))],
            "review",
            "only_other_releases",
            None,
            id="live only",
        ),
        pytest.param(
            [release("A", "Album", "2011"), release("B", "Album", "2011-08-26")],
            "review",
            "dates_unclear",
            None,
            id="year against a day in it",
        ),
        pytest.param(
            [release("A", "Album", "2010"), release("B", "Album", "2011-08-26")],
            "clear",
            "earliest_album",
            "A",
            id="earlier year",
        ),
        pytest.param(
            [release("A", "Album", "2010"), release("B", "Album", None, first="2014")],
            "clear",
            "earliest_album",
            "A",
            id="undated in a later group",
        ),
        pytest.param(
            [release("A", "Album", "2010"), release("B", "Album", None)],
            "review",
            "dates_unclear",
            None,
            id="undated, group unknown",
        ),
        pytest.param(
            [release("Boot", "Album", "2009", status="Bootleg"), release("A", "Album", "2010")],
            "clear",
            "earliest_album",
            "A",
            id="bootleg",
        ),
        pytest.param(
            [release("Theirs", "Album", "2009", artists=("X",)), release("S", "Single", "2010")],
            "clear",
            "earliest_single",
            "S",
            id="another artist",
        ),
        pytest.param(
            [release("A", "Album", None)], "clear", "earliest_album", "A", id="sole undated"
        ),
        pytest.param(
            [
                release("A", "Album", None, first="1990"),
                release("A", "Album", "2010", first="1990"),
            ],
            "review",
            "dates_unclear",
            None,
            id="reissue beside an undated original",
        ),
        pytest.param([], "unresolved", "no_releases", None, id="empty"),
    ],
)
def test_the_policy(
    releases: list[dict[str, Any]], status: str, reason: str, chosen: str | None
) -> None:
    found = albums.choose(releases, ARTISTS)
    assert found[:2] == (status, reason)
    assert (found[2] and found[2]["title"]) == chosen


def test_one_edition_supplies_the_values() -> None:
    vinyl = release("A", "Album", "2010-05-01", form='12" Vinyl', disc=2, track=1)
    digital = release("A", "Album", "2010-05-01", form="Digital Media", track=5)
    deluxe = release("A (Deluxe)", "Album", "2012", group="A", track=14)
    _status, _reason, chosen = albums.choose([vinyl, deluxe, digital], ARTISTS)
    assert chosen == digital


def test_what_the_file_has_is_compared_as_it_is_meant() -> None:
    chosen = release("A", "Album", "2011-08-26", track=3)
    assert not albums.disagrees(chosen, {"year": "2011-01-01", "track_number": "03/12"})
    assert albums.disagrees(chosen, {"year": "2012"})
    assert albums.disagrees(chosen, {"album_artist": "Someone"})


@pytest.mark.parametrize(
    ("value", "valid"),
    [
        (None, False),
        ("  ", False),
        ("---", False),
        ("[Unknown Album]", False),
        ("No Album", False),
        ("Untitled", True),
        ("+", True),
        ("!!!", True),
        ("Now 70", True),
    ],
)
def test_placeholder_albums(value: str | None, valid: bool) -> None:
    assert albums.valid_album(value) is valid


def test_a_list_settles_only_when_every_release_that_could_win_is_dated() -> None:
    dated, undated = release("A", "Album", "2010"), release("B", "Album", None)
    single = release("S", "Single", None)
    assert albums.settles([dated, single, HITS], ARTISTS)
    assert not albums.settles([dated, undated], ARTISTS)


def read(name: str, request: str) -> Any:
    body = (ANSWERS / name).read_bytes()
    return _reply(transport.RawReply(200, None, body), request)


def test_a_page_of_releases_and_a_track_list_are_read() -> None:
    provider = MusicBrainz("0")
    recording_id = "f3bba4cd-8018-468b-902e-bc8f029593e5"

    page = read("releases_page.json", provider.releases_request(recording_id, 0))
    assert (page.outcome, page.release_count) == (Outcome.FOUND, len(page.releases))
    assert all(found["artist_ids"] and found["status"] for found in page.releases)
    # A page has no track lists, so no release is placed.
    assert {found["track"] for found in page.releases} == {None}

    listed = read("release.json", provider.release_request(page.releases[0]["id"]))
    (only,) = listed.releases
    assert [recording_id, 1, 1] in only["tracks"]
