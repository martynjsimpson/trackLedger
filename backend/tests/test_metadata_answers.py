"""The owner's answers about matches and the proposals made from them (ADR-0059 to 0063)."""

from __future__ import annotations

import threading
import uuid
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import select

from tests.stub_musicbrainz import recording, serve
from tests.test_metadata_lookup import (
    API,
    answer_by_title,
    approve,
    counts,
    detail,
    start,
    track,
    turn,
    work,
)
from tests.test_planning_decisions import signed_in
from trackledger.enrichment import answers
from trackledger.persistence.catalogue import File, FileRevision, FileTags
from trackledger.persistence.planning import Action, ActionDecision, SimulationRun, Verdict
from trackledger.planning import batches, decisions, naming, projection
from trackledger.planning.rules import default_template
from trackledger.planning.validity import validity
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


def look_up(
    catalogue: Catalogue,
    client: TestClient,
    stub: Stub,
    offered: dict[str, list[dict[str, Any]]],
    body: dict[str, Any] | None = None,
) -> None:
    stub.answer = answer_by_title(offered)
    turn(client, True)
    start(client, body) if body else start(client)
    work(catalogue, stub)


def reply(
    client: TestClient, file_id: uuid.UUID, body: dict[str, Any], *, status: int = 200
) -> dict[str, Any]:
    """Give an answer for the file's current revision."""
    body.setdefault("revision_id", detail(client, file_id)["revision_id"])
    response = client.post(f"{API}/files/{file_id}/answers", json=body)
    assert response.status_code == status, response.text
    return dict(response.json())


def accept(
    client: TestClient, file_id: uuid.UUID, recording_id: str | None = None, **fields: str
) -> dict[str, Any]:
    recording_id = recording_id or detail(client, file_id)["candidates"][0]["recording_id"]
    return reply(
        client, file_id, {"answer": "accept", "recording_id": recording_id, "fields": fields}
    )


def typed(client: TestClient, file_id: uuid.UUID, field: str, value: str) -> dict[str, Any]:
    return reply(client, file_id, {"answer": "value", "field": field, "value": value})


def lock(client: TestClient, file_id: uuid.UUID, field: str) -> dict[str, Any]:
    return reply(client, file_id, {"answer": "lock", "field": field})


def undo(client: TestClient, file_id: uuid.UUID, answer_id: str) -> dict[str, Any]:
    response = client.post(f"{API}/files/{file_id}/answers/{answer_id}/undo")
    assert response.status_code == 200, response.text
    return dict(response.json())


def rescanned(catalogue: Catalogue, file_id: uuid.UUID) -> None:
    """The file changed: a new revision carrying the same tags."""
    with catalogue.factory.begin() as session:
        file = session.get_one(File, file_id)
        old = session.get_one(FileTags, file.current_revision_id)
        revision = FileRevision(
            file_id=file_id,
            size_bytes=2,
            mtime_ns=2,
            sha256=uuid.uuid4().hex * 2,
            parse_status="ok",
            duration_seconds=200.0,
            observer_version="test",
        )
        session.add(revision)
        session.flush()
        columns = {c.key: getattr(old, c.key) for c in FileTags.__table__.columns}
        session.add(FileTags(**columns | {"revision_id": revision.id}))
        file.current_revision_id = revision.id


def proposals(catalogue: Catalogue) -> dict[tuple[uuid.UUID, str], uuid.UUID]:
    """``{(target file, facet): id}`` of the current proposals."""
    with catalogue.factory() as session:
        rows = session.scalars(select(Action).where(Action.status == "proposed"))
        return {(a.target_file_id, a.facet): a.id for a in rows}


def standing(catalogue: Catalogue) -> dict[uuid.UUID, str | None]:
    """``{action: why its approval does not count}`` for every approval not revoked."""
    valid = validity(catalogue.library_id)
    with catalogue.factory() as session:
        return dict(
            session.execute(
                select(valid.c.action_id, valid.c.code)
                .join(ActionDecision, ActionDecision.action_id == valid.c.action_id)
                .where(
                    ActionDecision.verdict == Verdict.APPROVED.value,
                    ActionDecision.revoked_at.is_(None),
                )
            ).all()
        )


def last_run(catalogue: Catalogue) -> SimulationRun:
    with catalogue.factory() as session:
        run: SimulationRun = session.scalars(
            select(SimulationRun).order_by(SimulationRun.started_at.desc()).limit(1)
        ).one()
        return run


def approve_all(catalogue: Catalogue) -> None:
    with catalogue.factory.begin() as session:
        rows = session.scalars(select(Action).where(Action.status == "proposed")).all()
        # A removal waits for what is taken from the copy it removes.
        for action in sorted(rows, key=lambda a: a.type == "quarantine_file"):
            decisions.decide(session, catalogue.library_id, action.id, Verdict.APPROVED)


def test_answering_disturbs_nothing_else_and_undo_stops_the_approval_at_once(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    keeper = track(catalogue, "a/keeper.mp3", "solo", "Song", album="L", year="1999")[0]
    copy = track(catalogue, "a/copy.mp3", "solo", "Song", genre="House")[0]
    other = track(catalogue, "b/keeper.mp3", "B", "Two", album="M")[0]
    spare = track(catalogue, "b/copy.mp3", "B", "Two", genre="Dub")[0]
    for pair in ((keeper, copy), (other, spare)):
        with catalogue.factory() as session:
            revisions = [session.get_one(File, f).current_revision_id for f in pair]
        catalogue.group(*zip(pair, revisions, strict=True))
    look_up(catalogue, client, stub, {"Song": [recording("Song", "Solo")]})
    catalogue.run()
    approve_all(catalogue)
    before, approved = proposals(catalogue), standing(catalogue)
    assert set(approved.values()) == {None}
    assert len(approved) == len(before) == 4

    accept(client, keeper, artist="replace", title="fill")
    given = typed(client, keeper, "comment", "mine")
    lock(client, keeper, "musical_key")
    # Removals do not wait on an answer about tags, even before the next simulation.
    removals = [before[(copy, "state")], before[(spare, "state")]]
    assert [standing(catalogue)[r] for r in removals] == [None, None]

    catalogue.run()
    after = proposals(catalogue)
    assert {key: after.get(key) for key in before} == before
    assert standing(catalogue) == approved
    assert set(after) - set(before) == {(keeper, "artist"), (keeper, "comment")}

    # Nothing changed: nothing new, nothing ended.
    catalogue.run()
    run = last_run(catalogue)
    assert (proposals(catalogue), standing(catalogue)) == (after, approved)
    assert run.proposals_created == 0

    mine = after[(keeper, "comment")]
    approve(catalogue, "set_tag_fields", "comment")
    undo(client, keeper, given["answers"]["fields"]["comment"]["id"])
    assert standing(catalogue)[mine] == "decision_changed"

    catalogue.run()
    assert mine not in proposals(catalogue).values()
    assert mine not in standing(catalogue)
    assert standing(catalogue) == approved


def test_answers_survive_a_new_lookup_and_a_changed_file_asks_for_another_look(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    file_id = track(catalogue, "one.mp3", "Solo", "Song")[0]
    first = recording("Song", "Solo")
    look_up(catalogue, client, stub, {"Song": [first]})
    accept(client, file_id, title="replace")
    typed(client, file_id, "year", "2001")
    lock(client, file_id, "genre")

    with catalogue.factory.begin() as session:
        session.connection().exec_driver_sql("DELETE FROM provider_cache")
    look_up(
        catalogue,
        client,
        stub,
        {"Song": [recording("Song", "Solo", 201)]},
        {"scope": "file", "file_id": str(file_id)},
    )

    found = detail(client, file_id)
    assert first["id"] not in [c["recording_id"] for c in found["candidates"]]
    assert found["state"] == "accepted"
    assert found["answers"]["match"]["recording_id"] == first["id"]
    catalogue.run()
    assert [facet for _, facet in proposals(catalogue)] == ["year"]

    rescanned(catalogue, file_id)

    changed = detail(client, file_id)
    assert changed["state"] == "needs_another_look"
    assert counts(client)["needs_another_look"] == 1
    assert changed["answers"]["match"]["needs_look"]
    assert changed["answers"]["fields"]["year"]["needs_look"]
    assert not changed["answers"]["fields"]["genre"]["needs_look"]
    catalogue.run()
    assert proposals(catalogue) == {}
    assert last_run(catalogue).held["accepted_answer_needs_another_look"]["count"] == 2

    for answer in (changed["answers"]["match"], changed["answers"]["fields"]["year"]):
        response = client.post(
            f"{API}/files/{file_id}/answers/{answer['id']}/still-right",
            json={"revision_id": changed["revision_id"]},
        )
        assert response.status_code == 200, response.text
    assert detail(client, file_id)["state"] == "accepted"
    catalogue.run()
    assert [facet for _, facet in proposals(catalogue)] == ["year"]


def test_rejections_and_none_of_these_move_a_track_between_the_counted_lists(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    file_id = track(catalogue, "twin.mp3", "Solo", "twin")[0]
    pair = [recording("twin", "Solo", 200), recording("twin", "Solo", 201)]
    look_up(catalogue, client, stub, {"twin": pair})

    def listed(state: str) -> int:
        total = client.get(f"{API}/files", params={"state": state}).json()["total"]
        assert total == counts(client)[state]
        return int(total)

    assert detail(client, file_id)["state"] == "ambiguous"
    left = reply(client, file_id, {"answer": "reject", "recording_id": pair[0]["id"]})
    assert (left["state"], listed("matched")) == ("matched", 1)

    none = reply(client, file_id, {"answer": "reject", "recording_id": pair[1]["id"]})
    assert (none["state"], none["reason"], listed("unmatched")) == (
        "unmatched",
        "all_rejected",
        1,
    )

    said = reply(client, file_id, {"answer": "none"})
    assert (said["state"], listed("none_right")) == ("none_right", 1)
    undone = undo(client, file_id, said["answers"]["match"]["id"])
    assert undone["state"] == "unmatched"


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"answer": "none", "revision_id": str(uuid.uuid4())}, 409, "file_changed"),
        ({"answer": "value", "field": "title", "value": "  "}, 422, "invalid_value"),
        ({"answer": "value", "field": "year", "value": "last year"}, 422, "invalid_value"),
        ({"answer": "value", "field": "genre", "value": "x" * 600}, 422, "too_long"),
        ({"answer": "accept", "fields": {"title": "replace"}}, 409, "field_locked"),
    ],
)
def test_an_answer_that_cannot_stand_is_refused(
    catalogue: Catalogue,
    client: TestClient,
    stub: Stub,
    body: dict[str, Any],
    status: int,
    code: str,
) -> None:
    file_id = track(catalogue, "one.mp3", "Solo", "Song")[0]
    offered = recording("Song", "Solo")
    look_up(catalogue, client, stub, {"Song": [offered]})
    lock(client, file_id, "title")
    if body["answer"] == "accept":
        body = body | {"recording_id": offered["id"]}

    assert reply(client, file_id, dict(body), status=status)["code"] == code

    answers = detail(client, file_id)["answers"]
    assert (answers["match"], list(answers["fields"])) == (None, ["title"])


def test_a_locked_field_holds_back_what_a_match_and_a_copy_would_change(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    keeper = track(catalogue, "a/keeper.mp3", "solo", "Song", album="L")
    copy = track(catalogue, "a/copy.mp3", "solo", "Song", genre="House")
    catalogue.group(keeper, copy)
    look_up(catalogue, client, stub, {"Song": [recording("Song", "Solo")]})
    catalogue.run()
    approve_all(catalogue)
    genre = proposals(catalogue)[(keeper[0], "genre")]
    accept(client, keeper[0], artist="replace")

    lock(client, keeper[0], "artist")
    lock(client, keeper[0], "genre")

    assert standing(catalogue)[genre] == "decision_changed"
    catalogue.run()
    assert [facet for target, facet in proposals(catalogue) if target == keeper[0]] == []
    assert last_run(catalogue).held["field_locked"]["count"] == 1


def test_a_match_that_disagrees_with_a_copy_is_a_named_conflict(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    keeper = track(catalogue, "a/keeper.mp3", None, "Song", album="L", year="1999", genre="G")
    copy = track(catalogue, "a/copy.mp3", "Lent", "Song")
    catalogue.group(keeper, copy)
    catalogue.run()
    approve(catalogue, "set_tag_fields", "artist")
    # The lookup asks with the approved artist, so what it finds spells it otherwise.
    look_up(catalogue, client, stub, {"Song": [recording("Song", "LENT")]})
    accept(client, keeper[0], artist="fill")

    catalogue.run()

    listed = client.get("/api/v1/actions", params={"conflicted": True}).json()["actions"]
    tags = [row for row in listed if row["type"] == "set_tag_fields"]
    assert sorted(row["changes"][0]["after"] for row in tags) == ["LENT", "Lent"]
    named = client.get(f"/api/v1/actions/{tags[0]['id']}").json()["conflicts"]
    assert "competing_values" in [conflict["kind"] for conflict in named]


def test_bulk_accept_counts_what_it_will_do_and_skips_what_changed(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    names = ("respelt", "exact", "version", "locked", "changed", "answered", "rejected")
    ids = {
        name: track(catalogue, f"{name}.mp3", "solo" if name == "respelt" else "Solo", name)[0]
        for name in names
    }
    ids["twin"] = track(catalogue, "twin.mp3", "Solo", "twin")[0]
    offered = {name: [recording(name, "Solo")] for name in names}
    offered["version"] = [recording("version", "Solo")]
    catalogue.retag(detail_revision(catalogue, ids["version"]), title="version (Original Mix)")
    offered["locked"] = [recording("Locked", "Solo")]
    offered["twin"] = [recording("twin", "Solo", 200), recording("twin", "Solo", 201)]
    offered["version Original Mix"] = offered["version"]
    look_up(catalogue, client, stub, offered)
    lock(client, ids["locked"], "title")

    made = client.post(f"{API}/accept-previews", json={"respell": ["artist", "title"]})
    assert made.status_code == 201, made.text
    preview = made.json()
    assert preview["matched"] == preview["eligible"] == counts(client)["matched"] == 7
    assert preview["respelled"] == {"artist": 1, "title": 0}
    items = client.get(f"{API}/accept-previews/{preview['id']}/items").json()["items"]
    assert "twin.mp3" not in [item["relative_path"] for item in items]
    new = {i["relative_path"]: (i["new_artist"], i["new_title"]) for i in items}
    assert [path for path, value in new.items() if value != (None, None)] == ["respelt.mp3"]

    rescanned(catalogue, ids["changed"])
    accept(client, ids["answered"])
    rejected = detail(client, ids["rejected"])["candidates"][0]["recording_id"]
    reply(client, ids["rejected"], {"answer": "reject", "recording_id": rejected})

    url = f"{API}/accept-previews/{preview['id']}/confirm"
    done = client.post(url, json={"expected_count": 7}).json()

    assert (done["applied"], done["skipped"]) == (4, 3)
    assert {s["code"]: s["count"] for s in done["skips"]} == {
        "file_changed": 1,
        "already_answered": 1,
        "no_longer_matched": 1,
    }
    assert counts(client)["accepted"] == 5
    assert detail(client, ids["twin"])["answers"]["match"] is None
    assert client.post(url, json={"expected_count": 7}).json() == done
    catalogue.run()
    assert [(target, facet) for target, facet in proposals(catalogue)] == [
        (ids["respelt"], "artist")
    ]


def detail_revision(catalogue: Catalogue, file_id: uuid.UUID) -> uuid.UUID:
    with catalogue.factory() as session:
        revision_id: uuid.UUID = session.get_one(File, file_id).current_revision_id
        return revision_id


def test_an_approved_typed_value_reaches_the_batch_projection_and_naming_preview(
    catalogue: Catalogue, client: TestClient
) -> None:
    file_id = track(catalogue, "in/one.mp3", "A", "Old", album="L", genre="G", year="1999")[0]
    typed(client, file_id, "title", "New")
    catalogue.run()
    approve(catalogue, "set_tag_fields", "title")

    with catalogue.factory.begin() as session:
        batch = batches.assemble(session, catalogue.library_id)
        tags = projection.projected_tags(
            session, catalogue.library_id, file_id, projection.View.APPROVED
        )
    rules = default_template()
    rules["folder"] = {"preset": "custom", "pattern": "{artist}"}
    rules["filename"] = {"preset": "custom", "pattern": "{title}"}
    path = naming.Template(rules, []).render("in/one.mp3", tags).path

    assert batch.operation_count == 1
    assert path == "A/New.mp3"


def test_a_simulation_waits_for_an_answer_that_is_still_being_saved(catalogue: Catalogue) -> None:
    file_id, revision_id = track(catalogue, "a.mp3", "A", "Song")
    running = threading.Thread(target=catalogue.run)
    with catalogue.factory.begin() as session:
        answers.type_value(session, catalogue.library_id, file_id, revision_id, "title", "Typed")
        running.start()
        running.join(1)
    running.join(30)

    assert (file_id, "title") in proposals(catalogue)
