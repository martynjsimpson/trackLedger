"""An album from the owner's click to the proposal, against a stub provider."""

# mypy: disable-error-code="no-untyped-call, union-attr, attr-defined"
# mutagen ships no type information; calls into it from this file are untyped.

from __future__ import annotations

import json
import shutil
import uuid
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import pytest
from mutagen.easyid3 import EasyID3
from mutagen.mp3 import MP3
from sqlalchemy import delete, select, update

from tests.stub_musicbrainz import Answer, found, recording, serve
from tests.test_metadata_answers import (
    accept,
    approve_all,
    lock,
    proposals,
    reply,
    rescanned,
    standing,
    typed,
    undo,
)
from tests.test_metadata_lookup import API, detail, start, track, turn, waiting, work
from tests.test_planning_decisions import signed_in
from trackledger.catalogue.scanner import Scanner
from trackledger.persistence.analysis import ReviewDecision
from trackledger.persistence.catalogue import File, FileTags, Library, ScanMode
from trackledger.persistence.enrichment import MetadataDecision, ProviderThrottle
from trackledger.persistence.models import Job
from trackledger.persistence.planning import Action
from trackledger.providers import gate as gating

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue
    from tests.stub_musicbrainz import Request, Stub

pytestmark = pytest.mark.integration

ARTIST = str(uuid.UUID(int=1))


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gating, "INTERVAL", 0.01)
    monkeypatch.setattr(gating, "_MAX_BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(gating, "_BUSY_BUDGET_SECONDS", 0.0)


@pytest.fixture
def stub() -> Iterator[Stub]:
    with serve() as server:
        yield server


@pytest.fixture
def client(catalogue: Catalogue) -> Iterator[TestClient]:
    with signed_in(catalogue) as signed:
        yield signed


def release(
    title: str,
    date: str | None = "2010-05-01",
    primary: str = "Album",
    *,
    track: int | None = 3,
    secondary: tuple[str, ...] = (),
) -> dict[str, Any]:
    """A release as a search or a lookup writes it."""
    credit = [{"name": "Solo", "joinphrase": "", "artist": {"id": ARTIST, "name": "Solo"}}]
    medium: dict[str, Any] = {"position": 1, "format": "CD"}
    if track is not None:
        medium |= {"track-offset": track - 1, "tracks": [{"number": str(track)}]}
    made = {
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{title}|{date}")),
        "title": title,
        "status": "Official",
        "artist-credit": credit,
        "release-group": {
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, title)),
            "primary-type": primary,
            "secondary-types": list(secondary),
        },
        "media": [medium],
    }
    return made | ({} if date is None else {"date": date})


def offered(title: str, *releases: dict[str, Any]) -> dict[str, Any]:
    made = recording(title, "Solo", releases=list(releases))
    made["artist-credit"][0]["artist"]["id"] = ARTIST
    return made


def answers_for(*recordings: dict[str, Any]) -> Any:
    """Searches answered by the title asked about."""

    def answer(request: Request) -> Answer:
        (query,) = request.query["query"]
        return found(*(r for r in recordings if f'"{r["title"]}"' in query))

    return answer


def matched(
    catalogue: Catalogue, client: TestClient, stub: Stub, *recordings: dict[str, Any]
) -> None:
    """Look every track up and accept each one's only match."""
    stub.answer = answers_for(*recordings)
    turn(client, True)
    start(client)
    work(catalogue, stub)
    listed = client.get(f"{API}/files", params={"state": "matched"}).json()["files"]
    for row in listed:
        accept(client, uuid.UUID(row["file_id"]))
    stub.requests.clear()


def find(catalogue: Catalogue, client: TestClient, stub: Stub, **scope: Any) -> str:
    job = start(client, {"scope": "state", "state": "to_find", "question": "album"} | scope)
    work(catalogue, stub)
    return job


def album(client: TestClient, file_id: uuid.UUID) -> dict[str, Any]:
    return dict(detail(client, file_id)["album"])


def album_counts(client: TestClient) -> dict[str, int]:
    counted = client.get(f"{API}/albums/summary").json()["counts"]
    return {state: count for state, count in counted.items() if count}


def preview(client: TestClient) -> dict[str, Any]:
    made = client.post(f"{API}/accept-previews", json={"kind": "album"})
    assert made.status_code == 201, made.text
    return dict(made.json())


def confirm(client: TestClient, made: dict[str, Any]) -> dict[str, Any]:
    done = client.post(
        f"{API}/accept-previews/{made['id']}/confirm", json={"expected_count": made["eligible"]}
    )
    assert done.status_code == 200, done.text
    return dict(done.json())


def test_choosing_an_album_ends_no_approval_and_changes_no_other_proposal(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    keeper = track(catalogue, "a/keeper.mp3", "Solo", "Song")[0]
    copy = track(catalogue, "a/copy.mp3", "Solo", "Song", genre="House")[0]
    with catalogue.factory() as session:
        revisions = [session.get_one(File, f).current_revision_id for f in (keeper, copy)]
    catalogue.group(*zip((keeper, copy), revisions, strict=True))
    matched(catalogue, client, stub, offered("Song", release("First", track=3)))
    catalogue.run()
    approve_all(catalogue)
    before, approved = proposals(catalogue), standing(catalogue)
    assert set(approved.values()) == {None}
    assert len(approved) == len(before) >= 1
    removed = {file_id for file_id, facet in before if facet == "state"}
    ((keeper,),) = [{keeper, copy} - removed]

    find(catalogue, client, stub)
    assert stub.requests == []
    assert album(client, keeper)["state"] == "clear"
    assert confirm(client, preview(client))["applied"] == 1
    catalogue.run()

    after = proposals(catalogue)
    assert {key: after.get(key) for key in before} == before
    assert standing(catalogue) == approved
    assert set(after) - set(before) == {(keeper, "release")}


def test_a_held_list_needs_no_request_and_a_valid_album_is_never_asked_about(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    missing = track(catalogue, "missing.mp3", "Solo", "Song")[0]
    placeholder = track(catalogue, "placeholder.mp3", "Solo", "Song", album="[Unknown Album]")[0]
    compilation = track(catalogue, "comp.mp3", "Solo", "Song", album="Now 70")[0]
    matched(catalogue, client, stub, offered("Song", release("First", track=3)))
    assert album_counts(client) == {"to_find": 2, "has_album": 1}

    scope = {"scope": "state", "state": "to_find", "question": "album"}
    counted = client.post(f"{API}/lookups/preview", json=scope).json()
    assert (counted["files"], counted["no_request"], counted["questions"]) == (2, 2, 0)
    find(catalogue, client, stub)

    assert stub.requests == []
    assert album_counts(client) == {"clear": 2, "has_album": 1}
    jobs = client.get("/api/v1/job-activity", params={"pane": "history"}).json()
    assert "Clear 2, To review 0, Not found 0" in json.dumps(jobs)
    assert album(client, compilation)["alternatives"] == []
    suggestion = album(client, missing)["suggestion"]
    assert suggestion["offer"]["album"] == {"value": "First", "compared": "blank"}
    assert suggestion["offer"]["track_number"]["value"] == "3"
    assert album(client, placeholder)["suggestion"]["offer"]["album"]["compared"] == "different"


def test_an_unsettled_list_is_read_whole_and_one_track_list_serves_two_tracks(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    first = track(catalogue, "one.mp3", "Solo", "Song")[0]
    track(catalogue, "two.mp3", "Solo", "Song")
    held = [release(f"Later {n}", f"20{n:02}") for n in range(20, 50)]
    # The search left out one date, so the list does not settle it.
    song = offered("Song", *held, release("Debut", None))
    matched(catalogue, client, stub, song)
    scope = {"scope": "state", "state": "to_find", "question": "album"}
    assert client.post(f"{API}/lookups/preview", json=scope).json()["questions"] == 1

    everything = [*held, release("Debut", "1999", track=None)]
    pages = [everything[:20], everything[20:]]
    debut = pages[1][-1]

    def answer(request: Request) -> Answer:
        path = urlsplit(request.target).path
        if path == "/ws/2/release":
            offset = int(request.query["offset"][0])
            page = pages[0] if offset == 0 else pages[1]
            body = {"release-count": len(everything), "releases": page}
        else:
            assert path == f"/ws/2/release/{debut['id']}"
            tracks = [{"position": 7, "recording": {"id": song["id"]}}]
            body = {"id": debut["id"], "media": [{"position": 2, "tracks": tracks}]}
        return Answer(body=json.dumps(body).encode())

    stub.answer = answer
    find(catalogue, client, stub)

    assert len(stub.requests) == 3
    shown = album(client, first)
    assert (shown["state"], shown["release_count"]) == ("clear", 31)
    assert (shown["suggestion"]["title"], shown["suggestion"]["disc"]) == ("Debut", 2)
    assert shown["suggestion"]["track"] == 7


def test_a_changing_count_chooses_nothing_and_a_busy_provider_leaves_the_track_queued(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    file_id = track(catalogue, "one.mp3", "Solo", "Song")[0]
    matched(catalogue, client, stub, offered("Song", release("Undated", None)))

    stub.answer = lambda _request: Answer(503)
    job = find(catalogue, client, stub)
    assert (waiting(catalogue), album(client, file_id)["state"]) == (1, "to_find")
    with catalogue.factory.begin() as session:
        session.execute(delete(ProviderThrottle))
        session.execute(update(Job).where(Job.id == uuid.UUID(job)).values(state="cancelled"))

    def short(request: Request) -> Answer:
        if request.target.startswith("/ws/2/recording/"):
            return Answer(404)
        body = {"release-count": 40, "releases": [release("Only", "2001")]}
        if request.query["offset"] != ["0"]:
            body = {"release-count": 41, "releases": []}
        return Answer(body=json.dumps(body).encode())

    stub.answer = lambda request: (
        Answer(body=json.dumps(offered("Song", *[release(f"R{n}") for n in range(25)])).encode())
        if request.target.startswith("/ws/2/recording/")
        else short(request)
    )
    find(catalogue, client, stub)

    shown = album(client, file_id)
    assert (shown["state"], shown["reason"], shown["suggestion"]) == (
        "unresolved",
        "list_incomplete",
        None,
    )


def test_an_answer_follows_its_match_and_is_held_by_a_lock_or_a_typed_value(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    file_id = track(catalogue, "one.mp3", "Solo", "Song", year="2012")[0]
    matched(catalogue, client, stub, offered("Song", release("First", "2010")))
    find(catalogue, client, stub)
    shown = album(client, file_id)
    assert (shown["state"], shown["reason"]) == ("review", "disagrees_with_file")
    chosen = {"answer": "album", "release_id": shown["suggestion"]["release_id"]}

    locked = lock(client, file_id, "year")
    assert reply(client, file_id, dict(chosen), status=409)["code"] == "field_locked"
    undo(client, file_id, locked["answers"]["fields"]["year"]["id"])
    given = reply(client, file_id, dict(chosen))
    assert given["album"]["state"] == "chosen"
    assert given["album"]["answer"]["release"]["offer"]["year"]["compared"] == "different"

    catalogue.run()
    assert (file_id, "release") in proposals(catalogue)
    reply(client, file_id, {"answer": "value", "field": "album", "value": "Mine"})
    catalogue.run()
    assert (file_id, "release") not in proposals(catalogue)
    held = client.get("/api/v1/simulations").json()["simulations"][0]["held"]
    assert "typed_value_disagrees" in json.dumps(held)

    matched_id = detail(client, file_id)["answers"]["match"]["id"]
    undo(client, file_id, matched_id)
    with catalogue.factory() as session:
        ended = session.scalars(
            select(MetadataDecision.revoke_reason).where(MetadataDecision.kind == "album")
        ).all()
    assert list(ended) == ["replaced"]
    assert detail(client, file_id)["album"] is None


def test_still_right_never_replaces_what_the_owner_has_not_seen(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    files = {title: track(catalogue, f"{title}.mp3", "Solo", title)[0] for title in ("One", "Two")}
    matched(
        catalogue,
        client,
        stub,
        *(offered(title, release(f"First {title}", "2010")) for title in files),
    )
    find(catalogue, client, stub)
    assert confirm(client, preview(client))["applied"] == 2
    for file_id in files.values():
        rescanned(catalogue, file_id)
    with catalogue.factory.begin() as session:
        session.get_one(
            FileTags, session.get_one(File, files["One"]).current_revision_id
        ).album = "Now 70"

    for file_id, status in ((files["One"], 409), (files["Two"], 200)):
        # The album can be confirmed once its match is.
        for kind in ("match", "album"):
            shown = detail(client, file_id)
            answer = shown["answers"]["match"] if kind == "match" else shown["album"]["answer"]
            again = client.post(
                f"{API}/files/{file_id}/answers/{answer['id']}/still-right",
                json={"revision_id": shown["revision_id"]},
            )
        assert again.status_code == status, again.text
    catalogue.run()
    assert set(proposals(catalogue)) == {(files["Two"], "release")}


def test_the_sql_for_what_needs_a_request_agrees_with_the_run(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    lists = {
        "dated": [release("A")],
        "undated": [release("A", None)],
        "single": [release("S", None, "Single"), release("A")],
        "only": [release("S", None, "Single")],
        "hits": [release("H", None, secondary=("Compilation",))],
    }
    ids = {name: track(catalogue, f"{name}.mp3", "Solo", name)[0] for name in lists}
    matched(catalogue, client, stub, *(offered(name, *found) for name, found in lists.items()))

    needing = {
        name
        for name, file_id in ids.items()
        if client.post(
            f"{API}/lookups/preview",
            json={"scope": "file", "file_id": str(file_id), "question": "album"},
        ).json()["questions"]
    }
    assert needing == {"undated", "only"}


def releases(catalogue: Catalogue, file_id: uuid.UUID) -> list[Action]:
    """The file's current release proposals."""
    with catalogue.factory() as session:
        return list(
            session.scalars(
                select(Action).where(
                    Action.status == "proposed",
                    Action.facet == "release",
                    Action.target_file_id == file_id,
                )
            )
        )


@pytest.mark.parametrize("theirs", ["First", "Other"])
def test_a_chosen_release_beside_a_copys_is_proposed_once_or_as_a_conflict(
    catalogue: Catalogue, client: TestClient, stub: Stub, theirs: str
) -> None:
    keeper = track(catalogue, "a/keeper.mp3", "Solo", "Song")[0]
    values = {"album": theirs, "album_artist": "Solo", "year": "2010"}
    values |= {"track_number": "3", "disc_number": "1"}
    copy = track(catalogue, "a/copy.mp3", "Solo", "Song", 200.0, **values)[0]
    with catalogue.factory() as session:
        revisions = [session.get_one(File, f).current_revision_id for f in (keeper, copy)]
    key = catalogue.group(*zip((keeper, copy), revisions, strict=True))
    # The bare copy is the one to keep, so the other's album is offered to it.
    with catalogue.factory.begin() as session:
        session.add(
            ReviewDecision(
                library_id=catalogue.library_id,
                group_key=key,
                file_id=keeper,
                revision_id=revisions[0],
                disposition="keeper",
                source="owner",
            )
        )
    matched(catalogue, client, stub, offered("Song", release("First", track=3)))
    find(catalogue, client, stub)
    catalogue.run()
    assert album(client, keeper)["state"] == "copy_offers"
    (row,) = client.get(f"{API}/albums", params={"state": "copy_offers"}).json()["files"]
    assert row["proposal_id"] == str(proposals(catalogue)[keeper, "release"])

    chosen = album(client, keeper)["suggestion"]
    assert chosen is not None
    reply(client, keeper, {"answer": "album", "release_id": chosen["release_id"]})
    catalogue.run()

    found = [
        (action.evidence_class, {c["field"]: c["after"] for c in action.changes})
        for action in releases(catalogue, keeper)
    ]
    offers = [
        client.get(f"/api/v1/actions/{action.id}").json()["conflicts"]
        for action in releases(catalogue, keeper)
    ]
    if theirs == "First":
        assert [(kind == "metadata_match", new) for kind, new in found] == [(False, values)]
        assert offers == [[]]
    else:
        assert sorted(new["album"] for _kind, new in found) == ["First", "Other"]
        assert len(offers) == 2 and all(offers)


def test_bulk_accept_applies_the_previewed_count_and_skips_only_what_changed(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    names = ("plain", "blank", "lock", "typed", "changed", "named", "locked", "disagrees")
    ids = {name: track(catalogue, f"{name}.mp3", "Solo", "Song")[0] for name in names}
    ids["compilation"] = track(catalogue, "comp.mp3", "Solo", "Song", album="Now 70")[0]
    matched(catalogue, client, stub, offered("Song", release("First", track=3)))
    find(catalogue, client, stub)
    # Named by the owner, so it is judged, and may be listed as clear.
    start(client, {"scope": "file", "file_id": str(ids["compilation"]), "question": "album"})
    work(catalogue, stub)
    lock(client, ids["locked"], "year")
    typed(client, ids["disagrees"], "year", "1999")

    made = preview(client)
    assert (made["matched"], made["eligible"]) == (9, 6)
    assert {row["code"]: row["count"] for row in made["exceptions"]} == {
        "has_album": 1,
        "field_locked": 1,
        "typed_disagrees": 1,
    }

    reply(client, ids["blank"], {"answer": "no_album"})
    lock(client, ids["lock"], "year")
    typed(client, ids["typed"], "year", "1999")
    rescanned(catalogue, ids["changed"])
    typed(client, ids["named"], "album", "Mine")
    done = confirm(client, made)

    assert (done["applied"], done["skipped"]) == (1, 5)
    assert {row["code"]: row["count"] for row in done["skips"]} == {
        "already_answered": 1,
        "field_locked": 1,
        "typed_disagrees": 1,
        "file_changed": 1,
        "album_appeared": 1,
    }
    with catalogue.factory() as session:
        answered = dict(
            session.execute(
                select(MetadataDecision.file_id, MetadataDecision.release_id).where(
                    MetadataDecision.kind == "album", MetadataDecision.revoked_at.is_(None)
                )
            ).all()
        )
    assert set(answered) == {ids["plain"], ids["blank"]}
    assert answered[ids["blank"]] is None


def test_an_album_from_scan_to_confirmed_batch_never_needs_to_write_the_music(
    catalogue: Catalogue, stub: Stub, tmp_path: Path
) -> None:
    music = tmp_path / "music"
    music.mkdir()
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "music"
    source = next(p for p in sorted(fixtures.rglob("*.mp3")) if "malformed" not in p.name)
    shutil.copy(source, music / "song.mp3")
    tags = EasyID3(music / "song.mp3")
    tags.delete()
    tags["artist"], tags["title"] = "Solo", "Song"
    tags.save(music / "song.mp3")
    seconds = MP3(music / "song.mp3").info.length
    (music / "song.mp3").chmod(0o400)
    music.chmod(0o500)

    def on_disk() -> list[tuple[str, int, int, bytes]]:
        return [
            (str(p), p.stat().st_mode, p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else b"")
            for p in [music, *sorted(music.rglob("*"))]
        ]

    before = on_disk()
    catalogue = replace(
        catalogue, settings=catalogue.settings.model_copy(update={"music_dir": music})
    )
    with catalogue.factory.begin() as session:
        session.get_one(Library, catalogue.library_id).root_path = str(music)
    try:
        Scanner(catalogue.factory, assets_dir=tmp_path / "assets").scan(
            catalogue.library_id, mode=ScanMode.FULL
        )
        with signed_in(catalogue) as client:
            song = offered("Song", release("First", track=3))
            song["length"] = round(seconds * 1000)
            matched(catalogue, client, stub, song)
            find(catalogue, client, stub)
            assert confirm(client, preview(client))["applied"] == 1
            catalogue.run()
            approve_all(catalogue)
            batch = client.post("/api/v1/batches").json()
            confirmed = client.post(
                f"/api/v1/batches/{batch['id']}/confirm",
                json={"manifest_hash": batch["manifest_hash"]},
            )
            assert confirmed.status_code == 200, confirmed.text
        assert on_disk() == before
    finally:
        music.chmod(0o755)
