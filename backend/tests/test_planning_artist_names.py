"""Chosen artist names through simulations and the API (ADR-0076 to 0079)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from tests.test_metadata_answers import approve_all, proposals, standing
from tests.test_planning_decisions import signed_in
from tests.test_planning_tidying import chosen_album, current, held, tidying
from trackledger.persistence.enrichment import MetadataDecision

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

_ARTISTS = "/api/v1/metadata/artists"
GUETTA = str(uuid.UUID(int=1))
NIRVANA_UK = str(uuid.UUID(int=2))
NIRVANA_US = str(uuid.UUID(int=3))


def matched(
    catalogue: Catalogue, file: tuple[uuid.UUID, uuid.UUID], *credit: tuple[str, str]
) -> None:
    """An accepted match, with no fields taken from it, crediting ``(name, artist_id)``."""
    with catalogue.factory.begin() as session:
        session.add(
            MetadataDecision(
                library_id=catalogue.library_id,
                file_id=file[0],
                revision_id=file[1],
                kind="match",
                provider="musicbrainz",
                recording_id=uuid.uuid4(),
                fields=[],
                snapshot={
                    "title": "T",
                    "url": "u",
                    "artist_credit": [
                        {
                            "name": name,
                            "artist_name": name,
                            "artist_id": artist_id,
                            "joinphrase": "" if number == len(credit) - 1 else " & ",
                        }
                        for number, (name, artist_id) in enumerate(credit)
                    ],
                },
                source="owner",
            )
        )


def guetta(
    catalogue: Catalogue, path: str, artist: str, **tags: str
) -> tuple[uuid.UUID, uuid.UUID]:
    file = catalogue.file(path, artist=artist, title="T", **tags)
    matched(catalogue, file, ("David Guetta", GUETTA))
    return file


@pytest.fixture
def client(catalogue: Catalogue) -> Iterator[TestClient]:
    with signed_in(catalogue) as client:
        yield client


def post(client: TestClient, path: str, body: Any = None, status: int = 200) -> Any:
    response = client.post(f"{_ARTISTS}{path}", json=body)
    assert response.status_code == status, response.text
    return response.json()


def choose(client: TestClient, artist_id: str, name: str, **lists: list[str]) -> Any:
    path = f"/musicbrainz/{artist_id}"
    body = {"name": name} | lists
    seen = post(client, f"{path}/preview", body)["seen"]
    return post(client, f"{path}/mapping", body | {"seen": seen})


def changes(catalogue: Catalogue) -> dict[uuid.UUID, dict[str, str]]:
    return {
        a.target_file_id: {c["field"]: c["after"] for c in a.changes} for a in current(catalogue)
    }


def test_a_mapping_changes_its_own_artist_and_no_other_proposal(
    catalogue: Catalogue, client: TestClient
) -> None:
    mine = guetta(catalogue, "a.mp3", "DAVID GUETTA", album_artist="david guetta")
    theirs = catalogue.file("b.mp3", artist="Nirvana", title="T - Radio Edit")
    matched(catalogue, theirs, ("Nirvana", NIRVANA_UK))
    namesake = catalogue.file("c.mp3", artist="NIRVANA", title="T")
    matched(catalogue, namesake, ("Nirvana", NIRVANA_US))
    catalogue.run()
    approve_all(catalogue)
    before, approved = proposals(catalogue), standing(catalogue)

    choose(client, GUETTA, "David Guetta")
    catalogue.run()

    assert changes(catalogue)[mine[0]] == {
        "artist": "David Guetta",
        "album_artist": "David Guetta",
    }
    assert {k: v for k, v in proposals(catalogue).items() if k[0] != mine[0]} == before
    assert standing(catalogue) == approved

    # One of two artists of a name is mapped; the other is as it was.
    choose(client, NIRVANA_US, "Nirvana")
    catalogue.run()

    assert changes(catalogue)[namesake[0]] == {"artist": "Nirvana"}
    assert proposals(catalogue)[(theirs[0], "credit")] == before[(theirs[0], "credit")]


def test_later_tracks_get_a_proposal_and_new_and_kept_spellings_wait(
    catalogue: Catalogue, client: TestClient
) -> None:
    guetta(catalogue, "a.mp3", "DAVID GUETTA")
    alias = guetta(catalogue, "b.mp3", "Jack Back")
    catalogue.run()
    choose(client, GUETTA, "David Guetta", keep=["Jack Back"])

    later = guetta(catalogue, "c.mp3", "david guetta")
    other = guetta(catalogue, "d.mp3", "D. Guetta")
    catalogue.run()

    assert changes(catalogue)[later[0]] == {"artist": "David Guetta"}
    assert alias[0] not in changes(catalogue) and other[0] not in changes(catalogue)
    listed = client.get(_ARTISTS, params={"state": "new_spelling"}).json()["artists"]
    assert [(a["artist_id"], a["new_spellings"]) for a in listed] == [(GUETTA, 1)]


@pytest.mark.parametrize("on", [True, False])
def test_an_approval_of_a_name_alone_outlives_the_tidying_switch_and_an_edit(
    catalogue: Catalogue, client: TestClient, on: bool
) -> None:
    guetta(catalogue, "a.mp3", "DAVID GUETTA")
    tidying(catalogue, on)
    catalogue.run()
    choose(client, GUETTA, "David Guetta")
    catalogue.run()
    approve_all(catalogue)
    approved = standing(catalogue)
    assert [a.evidence_class for a in current(catalogue)] == ["artist_mapping"]

    tidying(catalogue, not on)
    choose(client, GUETTA, "David Guetta", change=["D Guetta"])
    assert set(standing(catalogue).values()) == {"decision_changed"}
    catalogue.run()

    assert standing(catalogue) == approved


def test_the_preview_counts_what_is_replaced_and_refuses_a_stale_confirmation(
    catalogue: Catalogue, client: TestClient
) -> None:
    file = catalogue.file("a.mp3", artist="DAVID GUETTA", title="T - Radio Edit")
    matched(catalogue, file, ("David Guetta", GUETTA))
    catalogue.file("b.mp3", artist="DAVID GUETTA", title="U")
    catalogue.run()
    approve_all(catalogue)
    path = f"/musicbrainz/{GUETTA}"
    body = {"name": "David Guetta", "unmatched": ["DAVID GUETTA"]}

    counted = post(client, f"{path}/preview", body)
    assert (counted["to_change"], counted["to_change_unmatched"]) == (2, 1)
    assert counted["approvals_replaced"] == 1
    listed = client.get(
        f"{_ARTISTS}{path}/tracks", params={"spelling": "DAVID GUETTA", "unmatched": True}
    ).json()
    assert [t["relative_path"] for t in listed["tracks"]] == ["b.mp3"]

    guetta(catalogue, "c.mp3", "DAVID GUETTA")
    catalogue.run()
    refused = post(client, f"{path}/mapping", body | {"seen": counted["seen"]}, status=409)
    assert refused["code"] == "tracks_changed"
    post(client, f"{path}/preview", body | {"keep": ["DAVID GUETTA"]}, status=422)


def test_undo_and_the_same_again_give_the_same_proposals_undecided(
    catalogue: Catalogue, client: TestClient
) -> None:
    guetta(catalogue, "a.mp3", "DAVID GUETTA")
    catalogue.run()
    saved = choose(client, GUETTA, "David Guetta")
    catalogue.run()
    approve_all(catalogue)
    first = proposals(catalogue)

    undone = post(client, f"/musicbrainz/{GUETTA}/mapping/{saved['mapping']['id']}/undo")
    assert undone["mapping"] is None
    assert set(standing(catalogue).values()) == {"decision_changed"}
    catalogue.run()
    assert proposals(catalogue) == {}
    choose(client, GUETTA, "David Guetta")
    catalogue.run()

    assert proposals(catalogue) == first
    assert standing(catalogue) == {}


def test_a_second_artist_of_the_spelling_stops_unmatched_proposals(
    catalogue: Catalogue, client: TestClient
) -> None:
    first = catalogue.file("a.mp3", artist="Nirvana", title="T")
    matched(catalogue, first, ("Nirvana", NIRVANA_UK))
    loose = catalogue.file("b.mp3", artist="NIRVANA", title="U")
    catalogue.run()
    choose(client, NIRVANA_UK, "Nirvana", unmatched=["NIRVANA"])
    catalogue.run()
    assert changes(catalogue) == {loose[0]: {"artist": "Nirvana"}}

    second = catalogue.file("c.mp3", artist="Nirvana", title="V")
    matched(catalogue, second, ("Nirvana", NIRVANA_US))
    catalogue.run()

    assert changes(catalogue) == {}
    assert held(catalogue) == {"artist_name_shared": 1}


def test_an_album_artist_waits_for_a_proposed_release(
    catalogue: Catalogue, client: TestClient
) -> None:
    file = guetta(catalogue, "a.mp3", "DAVID GUETTA", album_artist="DAVID GUETTA")
    catalogue.run()
    choose(client, GUETTA, "David Guetta")
    chosen_album(catalogue, file, "L")
    with catalogue.factory.begin() as session:
        album = session.query(MetadataDecision).filter_by(kind="album").one()
        album.fields = [{"field": "album_artist", "value": "Guetta", "replace": True}]
        match = session.query(MetadataDecision).filter_by(kind="match").one()
        album.recording_id = match.recording_id

    catalogue.run()

    by_facet = {a.facet: [c["field"] for c in a.changes] for a in current(catalogue)}
    assert by_facet == {"release": ["album_artist"], "credit": ["artist"]}
    assert held(catalogue) == {"artist_name_waits_for_release": 1}


def test_spelling_problems_link_artists_and_drop_kept_and_different_ones(
    catalogue: Catalogue, client: TestClient
) -> None:
    for number, spelling in enumerate(["David Guetta", "David Guetta", "DAVID GUETTA"]):
        guetta(catalogue, f"g{number}.mp3", spelling)
    for path, spelling, ident in (
        ("u.mp3", "Nirvana", NIRVANA_UK),
        ("v.mp3", "NIRVANA", NIRVANA_US),
    ):
        file = catalogue.file(path, artist=spelling, title="T")
        matched(catalogue, file, ("Nirvana", ident))
    catalogue.run()
    params = {"kind": "spelled"}
    (row,) = client.get("/api/v1/metadata/problems", params=params).json()["files"]
    assert [a["artist_id"] for a in row["problems"][0]["artists"]] == [GUETTA]

    choose(client, GUETTA, "David Guetta", keep=["DAVID GUETTA"])
    catalogue.run()

    assert client.get("/api/v1/metadata/problems", params=params).json()["total"] == 0
    summary = client.get(f"{_ARTISTS}/summary").json()
    assert summary["counts"] == {
        "several_spellings": 1,
        "new_spelling": 0,
        "chosen": 1,
        "all": 3,
    }
    assert not summary["behind"]


def test_a_name_that_carries_the_matchs_spelling_says_so(
    catalogue: Catalogue, client: TestClient
) -> None:
    file = guetta(catalogue, "a.mp3", "old")
    with catalogue.factory.begin() as session:
        match = session.query(MetadataDecision).one()
        match.fields = [{"field": "artist", "value": "DAVID GUETTA", "replace": True}]
    tidying(catalogue, False)
    catalogue.run()
    choose(client, GUETTA, "David Guetta")

    catalogue.run()

    (action,) = current(catalogue)
    assert action.evidence_class == "artist_mapping" and action.target_file_id == file[0]
    assert [c["after"] for c in action.changes] == ["David Guetta"]
    assert "match_spelling" in {reason["code"] for reason in action.reasons}


@pytest.mark.parametrize("name", ["Snoop feat. Friends", "Snoop ft Friends", "Snoop (feat. A)"])
def test_a_name_holding_a_featured_artist_is_refused(
    catalogue: Catalogue, client: TestClient, name: str
) -> None:
    guetta(catalogue, "a.mp3", "Snoop")
    catalogue.run()
    path = f"/musicbrainz/{GUETTA}"

    assert post(client, f"{path}/preview", {"name": name}, status=422)["code"] == "name_holds_guest"
    post(client, f"{path}/mapping", {"name": name, "seen": ""}, status=422)


@pytest.mark.parametrize("name", ["Little Feat", "10 Ft. Ganja Plant", "Ft. Minor"])
def test_a_real_name_holding_the_word_is_accepted(
    catalogue: Catalogue, client: TestClient, name: str
) -> None:
    guetta(catalogue, "a.mp3", "Snoop")
    catalogue.run()

    assert choose(client, GUETTA, name)["mapping"]["name"] == name
