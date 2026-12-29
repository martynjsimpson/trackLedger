"""The artist lists and counts against what a save and a simulation then do."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import func, select, update

from tests.test_metadata_answers import approve_all, standing
from tests.test_planning_artist_names import (
    GUETTA,
    NIRVANA_UK,
    changes,
    choose,
    client,
    guetta,
    matched,
    post,
)
from trackledger.persistence.enrichment import MetadataDecision
from trackledger.persistence.planning import TrackArtist
from trackledger.planning.artists import Book, Chosen, Credited, apply_names

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue

__all__ = ["client"]

_ARTISTS = "/api/v1/metadata/artists"
_GUETTA = f"{_ARTISTS}/musicbrainz/{GUETTA}"


@pytest.mark.parametrize(
    ("credit", "text"),
    [
        (("Above & Beyond", "Kaskade"), "ABOVE & BEYOND vs. KASKADE"),
        (("Tyler, The Creator", "The The"), "TYLER, THE CREATOR, THE THE"),
        (("Earth, Wind & Fire", "AC/DC"), "EARTH, WIND & FIRE / AC/DC"),
        (("米津玄師", "Sigur Rós"), "米津玄師 x SIGUR ROS"),
        (("!!!", "Little Feat"), "!!! feat. LITTLE FEAT"),
    ],
)
def test_correcting_capitals_keeps_what_joins_the_names_and_is_done_once(
    credit: tuple[str, str], text: str
) -> None:
    parts = [Credited(str(number), name, name) for number, name in enumerate(credit)]
    book = Book.of({("mb", part.artist_id or ""): Chosen(part.name) for part in parts})
    wanted = text
    for name, written in zip(credit, (credit[0].upper(), credit[1].upper()), strict=True):
        wanted = wanted.replace(written, name)
    wanted = wanted.replace("SIGUR ROS", "Sigur Rós")

    first = apply_names({"artist": text, "title": "T"}, parts, "mb", book)
    second = apply_names(first.values, parts, "mb", book)

    assert first.values["artist"] == wanted
    assert second.used == () and second.values == first.values


@pytest.mark.integration
def test_every_count_is_the_length_of_its_list(catalogue: Catalogue, client: TestClient) -> None:
    guetta(catalogue, "a.mp3", "DAVID GUETTA", album_artist="David guetta")
    guetta(catalogue, "b.mp3", "David Guetta")
    both = catalogue.file("c.mp3", artist="david guetta & Nirvana", title="T")
    matched(catalogue, both, ("David Guetta", GUETTA), ("Nirvana", NIRVANA_UK))
    lost = guetta(catalogue, "d.mp3", "Somebody & Another")
    catalogue.file("e.mp3", artist="DAVID GUETTA", title="T")
    catalogue.run()

    detail = client.get(_GUETTA).json()
    assert (detail["tracks"], detail["not_found"]) == (4, 1)
    for row in detail["spellings"]:
        listed = client.get(f"{_GUETTA}/tracks", params={"spelling": row["spelling"]}).json()
        assert listed["total"] == row["tracks"], row["spelling"]
    everything = client.get(f"{_GUETTA}/tracks").json()
    assert everything["total"] == detail["tracks"]
    assert [t["spellings"] for t in everything["tracks"] if t["file_id"] == str(lost[0])] == [[]]
    for row in detail["unmatched"]:
        params = {"spelling": row["spelling"], "unmatched": True}
        assert client.get(f"{_GUETTA}/tracks", params=params).json()["total"] == row["tracks"]
    counts = client.get(f"{_ARTISTS}/summary").json()["counts"]
    for state, count in counts.items():
        assert client.get(_ARTISTS, params={"state": state}).json()["total"] == count, state


@pytest.mark.integration
def test_the_approvals_said_to_be_replaced_are_the_ones_that_end(
    catalogue: Catalogue, client: TestClient
) -> None:
    guetta(catalogue, "a.mp3", "DAVID GUETTA")
    guetta(catalogue, "b.mp3", "david guetta", album_artist="david guetta")
    tidied = catalogue.file("c.mp3", artist="DAVID GUETTA", title="T - Radio Edit")
    matched(catalogue, tidied, ("David Guetta", GUETTA))
    both = catalogue.file("d.mp3", artist="DAVID GUETTA & nirvana", title="T")
    matched(catalogue, both, ("David Guetta", GUETTA), ("Nirvana", NIRVANA_UK))
    catalogue.run()
    choose(client, NIRVANA_UK, "Nirvana")
    catalogue.run()

    for body in (
        {"name": "David Guetta"},
        {"name": "David Guetta", "keep": ["david guetta"]},
        {"name": "D Guetta", "change": ["DAVID GUETTA"]},
    ):
        approve_all(catalogue)
        before = {ident for ident, code in standing(catalogue).items() if code is None}
        counted = post(client, f"/musicbrainz/{GUETTA}/preview", body)
        post(client, f"/musicbrainz/{GUETTA}/mapping", body | {"seen": counted["seen"]})
        catalogue.run()
        after = {ident for ident, code in standing(catalogue).items() if code is None}

        assert len(before - after) == counted["approvals_replaced"], body


@pytest.mark.integration
def test_a_mapping_undone_while_a_simulation_runs_leaves_nothing_approvable(
    catalogue: Catalogue, client: TestClient
) -> None:
    guetta(catalogue, "a.mp3", "DAVID GUETTA")
    catalogue.run()
    saved = choose(client, GUETTA, "David Guetta")
    catalogue.run()
    approve_all(catalogue)
    undo = f"/musicbrainz/{GUETTA}/mapping/{saved['mapping']['id']}/undo"
    undone: list[Any] = []

    def meanwhile(_done: int, _total: int) -> None:
        if not undone:
            undone.append(post(client, undo))

    catalogue.run(on_progress=meanwhile)

    assert set(standing(catalogue).values()) == {"decision_changed"}
    assert client.get(f"{_ARTISTS}/summary").json()["behind"]
    assert post(client, undo, status=409)["code"] == "mapping_changed"
    catalogue.run()
    assert changes(catalogue) == {}


@pytest.mark.integration
def test_a_cancelled_or_failed_run_leaves_the_lists_of_the_last_complete_one(
    catalogue: Catalogue, client: TestClient
) -> None:
    guetta(catalogue, "a.mp3", "DAVID GUETTA")
    catalogue.run()
    listed = client.get(_GUETTA).json()["spellings"]
    guetta(catalogue, "b.mp3", "david guetta")

    def fail(_done: int, _total: int) -> None:
        raise RuntimeError("stopped")

    catalogue.run(should_stop=lambda: True)
    assert client.get(_GUETTA).json()["spellings"] == listed
    with pytest.raises(RuntimeError):
        catalogue.run(on_progress=fail)
    assert client.get(_GUETTA).json()["spellings"] == listed

    catalogue.run()

    assert client.get(_GUETTA).json()["tracks"] == 2
    with catalogue.factory() as session:
        assert session.scalar(select(func.count(TrackArtist.run_id.distinct()))) == 1


@pytest.mark.integration
def test_a_match_undone_ends_that_tracks_approval_and_no_other(
    catalogue: Catalogue, client: TestClient
) -> None:
    gone = guetta(catalogue, "a.mp3", "DAVID GUETTA")
    stays = guetta(catalogue, "b.mp3", "DAVID GUETTA")
    catalogue.run()
    choose(client, GUETTA, "David Guetta")
    catalogue.run()
    approve_all(catalogue)

    with catalogue.factory.begin() as session:
        session.execute(
            update(MetadataDecision)
            .where(MetadataDecision.file_id == gone[0])
            .values(revoked_at=func.clock_timestamp(), revoke_reason="owner_revoked")
        )

    assert sorted(standing(catalogue).values(), key=str) == [None, "decision_changed"]
    assert client.get(_GUETTA).json()["tracks"] == 1
    catalogue.run()
    assert changes(catalogue) == {stays[0]: {"artist": "David Guetta"}}
    assert list(standing(catalogue).values()).count(None) == 1
