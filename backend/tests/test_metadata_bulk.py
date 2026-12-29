"""Filtered bulk acceptance, rules that overlap, and what their previews promise."""

from __future__ import annotations

import itertools
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, func, select, update

from tests.stub_musicbrainz import found, recording, serve
from tests.test_albums import find, offered, release
from tests.test_metadata_answers import (
    accept,
    approve_all,
    last_run,
    look_up,
    proposals,
    rescanned,
    standing,
    typed,
    undo,
)
from tests.test_metadata_lookup import API, detail, track, turn, work
from tests.test_planning_decisions import signed_in
from trackledger.persistence.catalogue import File
from trackledger.persistence.enrichment import MetadataCandidate
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionDependency,
    SimulationRun,
)
from trackledger.persistence.roles import ensure_roles
from trackledger.providers import gate as gating

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue
    from tests.stub_musicbrainz import Stub

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gating, "INTERVAL", 0.01)


@pytest.fixture
def stub() -> Iterator[Stub]:
    with serve() as server:
        yield server


@pytest.fixture
def client(catalogue: Catalogue) -> Iterator[TestClient]:
    with signed_in(catalogue) as signed:
        yield signed


def ok(response: Any, status: int = 200) -> dict[str, Any]:
    assert response.status_code == status, response.text
    return dict(response.json())


def seed(catalogue: Catalogue, client: TestClient, stub: Stub) -> dict[str, uuid.UUID]:
    """Strong tracks in folders whose names trap a pattern, one partly, one ambiguous."""
    paths = ["House/a.mp3", "House 2/b.mp3", "x_y%/c.mp3", "xzyq/d.mp3", "Été/e.mp3"]
    ids, offered = {}, {}
    for number, path in enumerate(paths):
        ids[path] = track(catalogue, path, "SOLO", f"SONG{number}")[0]
        offered[f"SONG{number}"] = [recording(f"Song{number}", "Solo")]
    ids["partly"] = track(catalogue, "House/partly.mp3", "solo", "Part")[0]
    offered["Part"] = [recording("Part", [("Solo", " & "), ("Other", "")])]
    ids["ambiguous"] = track(catalogue, "House/two.mp3", "solo", "Two")[0]
    offered["Two"] = [recording("Two", "Solo"), recording("Two", "Solo", id=str(uuid.uuid4()))]
    # The helper stores paths as given; a scan stores them casefolded.
    with catalogue.factory.begin() as session:
        session.execute(update(File).values(normalised_path=func.lower(File.relative_path)))
    look_up(catalogue, client, stub, offered)
    catalogue.run()
    return ids


def save(
    client: TestClient,
    kind: str,
    settings: dict[str, Any],
    folder: str | None = None,
    name: str | None = None,
    key: str | None = None,
) -> dict[str, Any]:
    spec = {"kind": kind, "folder": folder, "settings": settings}
    seen = ok(client.post(f"{API}/rules/preview", json=spec | ({"rule_key": key} if key else {})))
    body = spec | {"name": name or str(uuid.uuid4()), "digest": seen["digest"]}
    if key:
        return ok(client.put(f"{API}/rules/{key}", json=body)) | {"seen": seen}
    return ok(client.post(f"{API}/rules", json=body), 201) | {"seen": seen}


def match_rule(
    client: TestClient, folder: str | None = None, respell: list[str] | None = None, **named: Any
) -> dict[str, Any]:
    settings = {"strengths": ["named", "agrees"], "respell": respell or []}
    return save(client, "accept_match", settings, folder, **named)


def revoke(client: TestClient, key: str) -> dict[str, Any]:
    seen = ok(client.get(f"{API}/rules/{key}/revoke-preview"))
    ok(client.post(f"{API}/rules/{key}/revoke", json={"digest": seen["digest"]}))
    return seen


def rule_of(client: TestClient, file_id: uuid.UUID) -> str | None:
    match = detail(client, file_id)["answers"]["match"]
    return None if match is None or match["rule"] is None else match["rule"]["name"]


def counting(catalogue: Catalogue) -> set[uuid.UUID]:
    return {action for action, why in standing(catalogue).items() if why is None}


def test_list_count_and_preview_agree_under_every_filter(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    ids = seed(catalogue, client, stub)
    key = match_rule(client, "House 2")["rule_key"]
    catalogue.run()
    options: dict[str, list[Any]] = {
        "group": [None, "strong", "check_artist", "ambiguous", "settled", "changes_to_approve"],
        "strength": [None, "agrees", "partly"],
        "field": [None, "artist"],
        "folder": [None, "house", "x_y%", "été"],
        "accepted_by": [None, "owner", key],
        "search": [None, "song1"],
    }
    combos = [
        {name: value for name, value in zip(options, values, strict=True) if value is not None}
        for values in itertools.product(*options.values())
    ]
    # Every one and two filters together: that is where two of them can disagree.
    for filters in (f for f in combos if len(f) <= 2):
        if "field" in filters:
            filters |= {"compared": "spelling"}
        listed = ok(client.get(f"{API}/review/files", params=filters))
        made = ok(client.post(f"{API}/accept-previews", json=filters | {"kind": "match"}), 201)
        items = ok(client.get(f"{API}/accept-previews/{made['id']}/items"))["items"]
        by_rule = filters.get("accepted_by") == key
        wanted = {
            row["file_id"]
            for row in listed["files"]
            if row["state"] == "matched" or (by_rule and row["state"] == "accepted")
        }
        assert {item["file_id"] for item in items} == wanted, filters
        assert listed["acceptable"] == made["matched"] == made["eligible"] == len(wanted), filters
        assert str(ids["ambiguous"]) not in wanted, filters


def test_a_folder_is_whole_parts_read_literally_whatever_their_case(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    ids = seed(catalogue, client, stub)
    for folder in ("HOUSE", "x_y%", "ÉTÉ"):
        match_rule(client, folder, name=folder)
    catalogue.run()

    assert {path: rule_of(client, file_id) for path, file_id in ids.items()} == {
        "House/a.mp3": "HOUSE",
        "House 2/b.mp3": None,
        "x_y%/c.mp3": "x_y%",
        "xzyq/d.mp3": None,
        "Été/e.mp3": "ÉTÉ",
        "partly": None,
        "ambiguous": None,
    }


def test_the_longer_folder_wins_until_it_is_revoked_and_the_owner_wins_over_both(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    ids = seed(catalogue, client, stub)
    fid = ids["House/a.mp3"]
    match_rule(client, name="everywhere")
    house = match_rule(client, "House", ["artist"], name="house")["rule_key"]
    catalogue.run()
    assert rule_of(client, fid) == "house"
    assert (fid, "artist") in proposals(catalogue)

    revoke(client, house)
    catalogue.run()
    assert rule_of(client, fid) == "everywhere"
    assert (fid, "artist") not in proposals(catalogue)

    body = {"answer": "none", "revision_id": detail(client, fid)["revision_id"]}
    ok(client.post(f"{API}/files/{fid}/answers", json=body))
    match_rule(client, "House", ["artist"], name="again")
    catalogue.run()
    assert detail(client, fid)["answers"]["match"]["recording_id"] is None


def test_a_preview_says_exactly_how_many_approvals_end_and_then_all_is_still(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    seed(catalogue, client, stub)
    key = match_rule(client, respell=["artist", "title"])["rule_key"]
    catalogue.run()
    approve_all(catalogue)

    def change(say: Any) -> None:
        before = counting(catalogue)
        said = say()["approvals_ending"]
        catalogue.run()
        assert said == len(before - counting(catalogue)) > 0
        approve_all(catalogue)

    change(lambda: save(client, "keep_value", {"field": "title"}, "House")["seen"])
    change(lambda: match_rule(client, respell=["title"], key=key)["seen"])
    change(lambda: revoke(client, key))

    approved = counting(catalogue)
    for _ in range(2):
        catalogue.run()
    with catalogue.factory() as session:
        run = session.scalars(
            select(SimulationRun).order_by(SimulationRun.started_at.desc()).limit(1)
        ).one()
    assert (run.proposals_created, run.approvals_ended, run.proposals_withdrawn) == (0, 0, 0)
    assert counting(catalogue) == approved
    assert not ok(client.get(f"{API}/review/summary"))["behind"]


def test_two_previews_confirmed_at_once_accept_each_track_once(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    seed(catalogue, client, stub)
    made = [ok(client.post(f"{API}/accept-previews", json={"kind": "match"}), 201) for _ in "ab"]

    def confirm(preview: dict[str, Any]) -> dict[str, Any]:
        url = f"{API}/accept-previews/{preview['id']}/confirm"
        return ok(client.post(url, json={"expected_count": preview["eligible"]}))

    with ThreadPoolExecutor(2) as pool:
        first, second = sorted(pool.map(confirm, made), key=lambda r: -r["applied"])

    count = made[0]["eligible"]
    assert (first["applied"], first["skipped"]) == (count, 0)
    assert (second["applied"], second["skipped"]) == (0, count)
    assert [skip["code"] for skip in second["skips"]] == ["already_answered"]


def test_a_search_by_hand_sends_only_what_was_typed_and_stops_when_turned_off(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    fid = track(catalogue, "HIDDEN/a.mp3", "x", "y", album="HIDDEN", comment="HIDDEN")[0]
    turn(client, True)
    stub.answer = lambda _request: found()
    url = f"{API}/files/{fid}/searches"
    words = {"artist": "AC/DC +-&&||!(){}[]^~*?:\\", "title": 'So" OR arid:* AND "x'}

    ok(client.post(url, json=words), 202)
    assert client.post(url, json=words).json()["code"] == "already_waiting"
    work(catalogue, stub)

    assert detail(client, fid)["search"]["reason"] == "nothing_found"
    for request in stub.requests:
        assert b"HIDDEN" not in request.raw
        # What was typed stays inside quoted words: no operator of its own.
        (query,) = request.query["query"]
        assert r'"So\""' in query and '"arid:*"' in query

    stub.requests.clear()
    ok(client.post(url, json={"artist": "a", "title": "b"}), 202)
    turn(client, False)
    work(catalogue, stub)
    search = detail(client, fid)["search"]
    assert (search["status"], search["reason"]) == ("stopped", "provider_off")
    assert stub.requests == []


def test_a_number_is_written_as_the_format_writes_it_and_its_copy_waits(
    catalogue: Catalogue,
) -> None:
    keeper = catalogue.file("a/1.m4a", artist="A", title="T", album="L")
    copy = catalogue.file("a/2.m4a", artist="A", title="T", track_number="05/12")
    catalogue.group(keeper, copy)
    catalogue.run()

    now = proposals(catalogue)
    with catalogue.factory() as session:
        filled = session.get_one(Action, now[keeper[0], "release"])
        assert [c["after"] for c in filled.changes] == ["5/12"]
        waits = session.scalars(
            select(ActionDependency.predecessor_id).where(
                ActionDependency.successor_id == now[copy[0], "state"]
            )
        ).all()
    assert waits == [filled.id]
    catalogue.run()
    assert proposals(catalogue) == now


def test_a_copy_is_not_removed_while_only_it_holds_a_value_the_keeper_cannot(
    catalogue: Catalogue, client: TestClient
) -> None:
    keeper = catalogue.file("a/1.m4a", artist="A", title="T", album="L")
    copy = catalogue.file("a/2.m4a", artist="A", title="T", track_number="A1")
    catalogue.group(keeper, copy)
    said = typed(client, keeper[0], "track_number", "3")
    catalogue.run()
    removal = proposals(catalogue)[copy[0], "state"]
    approve_all(catalogue)

    undo(client, keeper[0], said["answers"]["fields"]["track_number"]["id"])
    catalogue.run()

    assert (copy[0], "state") not in proposals(catalogue)
    run = last_run(catalogue)
    assert run.sets_held == 1
    assert run.held["does_not_fit_format"]["values"] == ["track number A1"]
    with catalogue.factory() as session:
        ended = session.scalar(
            select(ActionDecision.revoke_reason).where(ActionDecision.action_id == removal)
        )
    assert ended == "does_not_fit_format"


def test_confirming_takes_nothing_that_is_no_longer_what_was_shown(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    ids = seed(catalogue, client, stub)
    body = {"kind": "match", "strength": "agrees", "respell": ["artist"]}
    preview = ok(client.post(f"{API}/accept-previews", json=body), 201)
    with catalogue.factory.begin() as session:
        session.execute(
            update(MetadataCandidate)
            .where(MetadataCandidate.file_id == ids["House/a.mp3"])
            .values(artist_credit=[{"name": "Somebody Else", "joinphrase": ""}])
        )

    done = ok(
        client.post(
            f"{API}/accept-previews/{preview['id']}/confirm",
            json={"expected_count": preview["eligible"]},
        )
    )

    assert done["applied"] == preview["eligible"] - 1
    assert detail(client, ids["House/a.mp3"])["answers"]["match"] is None


def test_confirming_an_old_preview_leaves_what_a_rule_has_accepted_since(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    ids = seed(catalogue, client, stub)
    old = ok(client.post(f"{API}/accept-previews", json={"kind": "match", "respell": []}), 201)
    match_rule(client, None, ["artist"], name="Spelling")
    catalogue.run()
    approve_all(catalogue)

    done = ok(
        client.post(
            f"{API}/accept-previews/{old['id']}/confirm",
            json={"expected_count": old["eligible"]},
        )
    )
    catalogue.run()

    assert done["applied"] == 1  # the partly one, which no rule takes
    assert rule_of(client, ids["House/a.mp3"]) == "Spelling"
    with catalogue.factory() as session:
        ran = session.scalars(select(SimulationRun).order_by(SimulationRun.started_at.desc()))
        assert ran.first().approvals_ended == 0


def test_revoking_an_album_rule_counts_only_what_rests_on_the_album(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    fid = track(catalogue, "a/one.mp3", "solo", "Song")[0]
    look_up(catalogue, client, stub, {"Song": [offered("Song", release("Album"))]})
    accept(client, fid, artist="replace")
    find(catalogue, client, stub)
    rule = save(client, "accept_album", {})
    catalogue.run()
    approve_all(catalogue)

    by = {"accepted_by": rule["rule_key"]}
    for path, more in (("albums", {"state": "chosen"}), ("review/files", {})):
        assert ok(client.get(f"{API}/{path}", params=by | more))["total"] == 1
    kept = ok(client.post(f"{API}/accept-previews", json=by | {"kind": "album"}), 201)
    assert kept["eligible"] == 1
    seen = ok(client.get(f"{API}/rules/{rule['rule_key']}/revoke-preview"))
    revoke(client, rule["rule_key"])
    catalogue.run()

    with catalogue.factory() as session:
        ran = session.scalars(
            select(SimulationRun).order_by(SimulationRun.started_at.desc())
        ).first()
    assert ran is not None
    assert (seen["tracks"], seen["albums"]) == (0, 1)
    assert seen["approvals_ending"] == ran.approvals_ended > 0
    assert len(standing(catalogue)) > 0  # what the owner's match gave stays


def test_a_hand_found_result_is_marked_so_and_is_offered_only_for_the_file_searched(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    fid = track(catalogue, "a/one.mp3", "solo", "Song")[0]
    turn(client, True)
    stub.answer = lambda _request: found(recording("Song", "Solo"))
    words = {"artist": "solo", "title": "Song"}
    ok(client.post(f"{API}/files/{fid}/searches", json=words), 202)
    work(catalogue, stub)
    assert [one["source"] for one in detail(client, fid)["search"]["candidates"]] == ["manual"]

    rescanned(catalogue, fid)
    search = detail(client, fid)["search"]
    assert (search["status"], search["reason"]) == ("done", "file_changed")
    assert search["reason_text"] == "The file has changed since this search. Search again."

    with catalogue.factory.begin() as session:
        session.execute(update(File).where(File.id == fid).values(state="missing"))
    refused = ok(client.post(f"{API}/files/{fid}/searches", json=words), 409)
    assert refused["code"] == "file_missing"


def test_the_api_role_can_preview_and_revoke_a_rule_it_cannot_apply(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    ids = seed(catalogue, client, stub)
    secret = SecretStr("test-api-password")
    ensure_roles(
        catalogue.engine,
        catalogue.settings.model_copy(
            update={"db_api_password": secret, "db_worker_password": secret}
        ),
    )
    url = catalogue.engine.url.set(username="trackledger_api", password=secret.get_secret_value())
    restricted = create_engine(url)
    try:
        with signed_in(replace(catalogue, engine=restricted)) as api:
            rule = match_rule(api, None, ["artist"], name="Spelling")
            catalogue.run()
            approve_all(catalogue)
            assert rule_of(api, ids["House/a.mp3"]) == "Spelling"
            seen = ok(api.get(f"{API}/rules/{rule['rule_key']}/revoke-preview"))
            revoke(api, rule["rule_key"])
    finally:
        restricted.dispose()
    catalogue.run()

    with catalogue.factory() as session:
        ran = session.scalars(
            select(SimulationRun).order_by(SimulationRun.started_at.desc())
        ).first()
    assert ran is not None
    assert seen["approvals_ending"] == ran.approvals_ended > 0
