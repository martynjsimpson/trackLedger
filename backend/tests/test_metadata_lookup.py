"""A lookup from the owner's click to what the lists show, against a stub provider."""

from __future__ import annotations

import re
import uuid
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update

from tests.stub_musicbrainz import Answer, found, recording, serve
from tests.test_planning_decisions import signed_in
from trackledger.jobs.worker import Worker
from trackledger.persistence.catalogue import File, FileRevision
from trackledger.persistence.enrichment import MetadataLookupItem, ProviderCache
from trackledger.persistence.models import Job
from trackledger.persistence.planning import Action, Verdict
from trackledger.planning import decisions
from trackledger.providers import gate as gating

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.planning_catalogue import Catalogue
    from tests.stub_musicbrainz import Request, Stub

pytestmark = pytest.mark.integration

API = "/api/v1/metadata"
EVERYTHING = {"scope": "state", "state": "not_looked_up"}


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gating, "INTERVAL", 0.01)
    monkeypatch.setattr(gating, "_MAX_BACKOFF_SECONDS", 0.0)


@pytest.fixture
def stub() -> Iterator[Stub]:
    with serve() as server:
        yield server


@pytest.fixture
def client(catalogue: Catalogue) -> Iterator[TestClient]:
    with signed_in(catalogue) as signed:
        yield signed


def turn(client: TestClient, enabled: bool) -> None:
    response = client.put(f"{API}/providers/musicbrainz", json={"enabled": enabled})
    assert response.status_code == 200


def track(
    catalogue: Catalogue,
    path: str,
    artist: str | None,
    title: str | None,
    seconds: float = 200.0,
    **tags: Any,
) -> tuple[uuid.UUID, uuid.UUID]:
    """A file with the normalised tags and duration a scan would have stored."""
    for name, value in (("artist", artist), ("title", title)):
        if value is not None:
            tags |= {name: value, f"{name}_normalised": value.casefold()}
    file_id, revision_id = catalogue.file(path, **tags)
    with catalogue.factory.begin() as session:
        session.execute(
            update(FileRevision)
            .where(FileRevision.id == revision_id)
            .values(duration_seconds=seconds)
        )
    return file_id, revision_id


def start(client: TestClient, body: dict[str, Any] = EVERYTHING) -> str:
    response = client.post(f"{API}/lookups", json=body)
    assert response.status_code == 202, response.text
    return str(response.json()["job_id"])


def work(catalogue: Catalogue, stub: Stub, worker: Worker | None = None) -> None:
    worker = worker or Worker(
        catalogue.settings, "metadata", engine=catalogue.engine, provider=stub.provider()
    )
    assert worker._run_one()


def job(catalogue: Catalogue, job_id: str) -> Job:
    with catalogue.factory() as session:
        found_job: Job = session.get_one(Job, uuid.UUID(job_id))
        return found_job


def waiting(catalogue: Catalogue) -> int:
    with catalogue.factory() as session:
        return session.scalar(select(func.count()).select_from(MetadataLookupItem)) or 0


def detail(client: TestClient, file_id: uuid.UUID) -> dict[str, Any]:
    response = client.get(f"{API}/files/{file_id}")
    assert response.status_code == 200
    return dict(response.json())


def counts(client: TestClient) -> dict[str, int]:
    return dict(client.get(f"{API}/summary").json()["counts"])


def title_asked(request: Request) -> str:
    """The title words of a search, joined."""
    (query,) = request.query["query"]
    words = re.search(r"recording:\((.*?)\) AND artist", query)
    assert words is not None
    return " ".join(re.findall(r'"([^"]*)"', words[1]))


def answer_by_title(answers: dict[str, list[dict[str, Any]]]) -> Any:
    return lambda request: found(*answers.get(title_asked(request), []))


def test_nothing_from_the_path_leaves_the_machine(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    mbid = str(uuid.uuid4())
    frames = [{"id": "TSRC", "key": "TSRC", "value": "GB28K1100036"}]
    frames.append({"id": "MUSICBRAINZ_TRACKID", "key": "musicbrainz_trackid", "value": mbid})
    track(
        catalogue,
        "SECRETDIR/SECRETNAME (Extended Mix).mp3",
        "Artist",
        "Title",
        raw_frames=frames,
        album="SECRETALBUM",
        comment="SECRETCOMMENT",
    )
    turn(client, True)
    stub.answer = lambda r: Answer(404) if r.target.startswith("/ws/2/recording/") else Answer()

    start(client)
    work(catalogue, stub)

    # The recording ID, then the ISRC, then the search: every kind of request.
    assert [request.target.split("?")[0] for request in stub.requests] == [
        f"/ws/2/recording/{mbid}",
        "/ws/2/isrc/GB28K1100036",
        "/ws/2/recording",
    ]
    sent = b"".join(request.raw for request in stub.requests)
    for private in (b"SECRET", b"Extended", b".mp3", b"/music", b"tags", b"genres", b"ratings"):
        assert private not in sent
    assert b"annotation" not in sent


def test_each_outcome_is_counted_listed_and_explained(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    ids = {
        name: track(catalogue, f"{name}.mp3", artist, name)[0]
        for name, artist in (
            ("plain", "Solo"),
            ("twin", "Solo"),
            ("edit", "Solo"),
            ("credit", "Solo feat. Guest"),
            ("absent", "Solo"),
        )
    }
    ids["untagged"] = track(catalogue, "untagged.mp3", None, None)[0]
    stub.answer = answer_by_title(
        {
            "plain": [recording("plain", "Solo")],
            "twin": [recording("twin", "Solo", 200), recording("twin", "Solo", 201)],
            "edit": [recording("edit (Radio Edit)", "Solo")],
            "credit": [recording("credit", [("Solo", " feat. "), ("Another", "")])],
        }
    )
    turn(client, True)

    job_id = start(client)
    work(catalogue, stub)

    assert job(catalogue, job_id).state == "succeeded"
    results = {name: detail(client, file_id) for name, file_id in ids.items()}
    assert {name: (r["state"], r["reason"]) for name, r in results.items()} == {
        "plain": ("matched", "one_match"),
        "twin": ("ambiguous", "several_matches"),
        "edit": ("unmatched", "all_differ"),
        "credit": ("unmatched", "all_differ"),
        "absent": ("unmatched", "nothing_found"),
        "untagged": ("unmatched", "missing_tags"),
    }
    assert results["edit"]["candidates"][0]["comparison"]["version"] == "differs"
    assert results["credit"]["candidates"][0]["comparison"]["artist"] == "differs"
    totals = counts(client)
    assert totals == {
        "matched": 1,
        "ambiguous": 1,
        "unmatched": 4,
        "out_of_date": 0,
        "not_looked_up": 0,
        "accepted": 0,
        "none_right": 0,
        "needs_another_look": 0,
    }
    for state, expected in totals.items():
        page = client.get(f"{API}/files", params={"state": state, "page_size": 2}).json()
        assert (page["total"], len(page["files"])) == (expected, min(expected, 2))
    searched = client.get(f"{API}/files", params={"state": "unmatched", "search": "solo ABSENT"})
    assert [f["title"] for f in searched.json()["files"]] == ["absent"]


def test_copies_ask_once_and_approved_values_and_removals_are_honoured(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    keeper = track(catalogue, "a/keeper.mp3", None, "Song", album="L", year="1999", genre="G")
    copy = track(catalogue, "a/copy.mp3", "Lent", "Song")
    catalogue.group(keeper, copy)
    twins = [track(catalogue, f"b/{n}.mp3", "Same", "Twice", 200 + n) for n in range(2)]
    catalogue.run()
    approve(catalogue, "set_tag_fields", "artist")
    approve(catalogue, "quarantine_file", target=copy[0])
    turn(client, True)

    preview = client.post(f"{API}/lookups/preview", json=EVERYTHING).json()
    assert (preview["files"], preview["questions"]) == (3, 2)
    start(client)
    work(catalogue, stub)

    assert sorted(title_asked(request) for request in stub.requests) == ["Song", "Twice"]
    assert any('artist:("Lent")' in request.query["query"][0] for request in stub.requests)
    used = detail(client, keeper[0])
    assert (used["current"]["artist"], used["asked"]["artist"]) == (None, "Lent")
    assert detail(client, copy[0])["state"] == "not_looked_up"
    assert sum(counts(client).values()) == 3
    assert [detail(client, twin[0])["state"] for twin in twins] == ["unmatched", "unmatched"]


def approve(
    catalogue: Catalogue,
    kind: str,
    facet: str | None = None,
    *,
    target: uuid.UUID | None = None,
) -> uuid.UUID:
    action_id: uuid.UUID
    with catalogue.factory.begin() as session:
        where = [Action.type == kind, Action.status == "proposed"]
        if facet is not None:
            where.append(Action.facet == facet)
        if target is not None:
            where.append(Action.target_file_id == target)
        action_id = session.scalars(select(Action.id).where(*where)).one()
        decisions.decide(session, catalogue.library_id, action_id, Verdict.APPROVED)
    return action_id


def test_a_changed_file_tag_or_approval_puts_a_result_out_of_date(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    keeper = track(catalogue, "a/keeper.mp3", None, "Song", album="L", year="1999", genre="G")
    catalogue.group(keeper, track(catalogue, "a/copy.mp3", "Lent", "Song"))
    rescanned = track(catalogue, "rescanned.mp3", "A", "Rescanned")[0]
    retagged = track(catalogue, "retagged.mp3", "A", "Retagged")
    catalogue.run()
    turn(client, True)
    start(client)
    work(catalogue, stub)
    assert counts(client)["out_of_date"] == 0

    with catalogue.factory.begin() as session:
        revision = FileRevision(
            file_id=rescanned,
            size_bytes=2,
            mtime_ns=2,
            sha256=uuid.uuid4().hex * 2,
            parse_status="ok",
            observer_version="test",
        )
        session.add(revision)
        session.flush()
        session.get_one(File, rescanned).current_revision_id = revision.id
    catalogue.retag(retagged[1], title="Renamed")
    action_id = approve(catalogue, "set_tag_fields", "artist")

    changed = (rescanned, retagged[0], keeper[0])
    assert [detail(client, f)["state"] for f in changed] == ["out_of_date"] * 3
    listed = client.get(f"{API}/files", params={"state": "out_of_date"}).json()
    assert listed["total"] == counts(client)["out_of_date"] == 3

    with catalogue.factory.begin() as session:
        decisions.revoke(session, catalogue.library_id, action_id)
    assert detail(client, keeper[0])["state"] == "unmatched"


def test_an_interrupted_lookup_resumes_without_asking_again(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    for name in ("one", "two", "three"):
        track(catalogue, f"{name}.mp3", "A", name)
    turn(client, True)
    job_id = start(client)
    first = Worker(
        catalogue.settings, "metadata", engine=catalogue.engine, provider=stub.provider()
    )

    def shut_down_on_the_second(_request: Request) -> Answer:
        if len(stub.requests) == 2:
            first.shutting_down = True
        return Answer()

    stub.answer = shut_down_on_the_second
    work(catalogue, stub, first)
    assert (job(catalogue, job_id).state, waiting(catalogue)) == ("queued", 1)

    # Nothing but the stored queue says what is left.
    with catalogue.factory.begin() as session:
        session.execute(text("DELETE FROM provider_cache"))
    work(catalogue, stub)

    assert sorted(title_asked(request) for request in stub.requests) == ["one", "three", "two"]
    finished = job(catalogue, job_id)
    assert (finished.state, waiting(catalogue)) == ("succeeded", 0)
    assert counts(client)["unmatched"] == 3


def test_an_outage_leaves_tracks_waiting_and_retry_finishes_them(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    for name in ("one", "two"):
        track(catalogue, f"{name}.mp3", "A", name)
    turn(client, True)
    job_id = start(client)
    stub.answer = lambda _request: Answer(503, headers={"Retry-After": "3600"})

    work(catalogue, stub)

    failed = job(catalogue, job_id)
    assert failed.state == "queued"
    assert failed.error == (
        "MusicBrainz was too busy. 2 tracks are still waiting. Retry carries on from there."
    )
    assert (waiting(catalogue), counts(client)["not_looked_up"]) == (2, 2)
    with catalogue.factory() as session:
        assert session.scalar(select(func.count()).select_from(ProviderCache)) == 0
    assert client.post(f"{API}/lookups", json=EVERYTHING).json()["code"] == "lookup_running"

    with catalogue.factory.begin() as session:
        session.execute(text("UPDATE provider_throttle SET next_request_at = now()"))
        session.execute(text("UPDATE job SET not_before = now()"))
    stub.answer = lambda _request: Answer()
    work(catalogue, stub)

    assert (job(catalogue, job_id).state, counts(client)["unmatched"]) == ("succeeded", 2)


def test_turning_off_stops_a_running_lookup_for_good(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    assert client.get(f"{API}/summary").json()["provider"]["enabled"] is False
    for name in ("one", "two"):
        track(catalogue, f"{name}.mp3", "A", name)
    assert client.post(f"{API}/lookups", json=EVERYTHING).json()["code"] == "provider_off"
    turn(client, True)
    job_id = start(client)

    def turn_off(_request: Request) -> Answer:
        turn(client, False)
        return Answer()

    stub.answer = turn_off
    work(catalogue, stub)

    ended = job(catalogue, job_id)
    assert (ended.state, len(stub.requests), waiting(catalogue)) == ("failed", 1, 1)
    assert ended.error == "MusicBrainz was turned off. 1 track is still waiting."
    refused = client.post(f"/api/v1/jobs/{job_id}/retry")
    assert (refused.status_code, refused.json()["message"]) == (409, "MusicBrainz is turned off.")


def test_a_search_the_provider_will_not_take_leaves_that_track_alone(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    bad = track(catalogue, "bad.mp3", "A", "bad")[0]
    good = track(catalogue, "good.mp3", "A", "good")[0]
    stub.answer = lambda r: Answer(400) if title_asked(r) == "bad" else Answer()
    turn(client, True)

    job_id = start(client)
    work(catalogue, stub)

    assert job(catalogue, job_id).state == "succeeded"
    assert detail(client, bad)["state"] == "not_looked_up"
    assert detail(client, good)["state"] == "unmatched"


def test_refused_tracks_are_counted_whether_the_lookup_fails_or_not(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    for number in range(7):
        track(catalogue, f"{number}.mp3", "A", f"song {number}")
    stub.answer = lambda _request: Answer(400)
    turn(client, True)
    job_id = start(client)
    work(catalogue, stub)

    assert job(catalogue, job_id).error == (
        "MusicBrainz refused the requests. 7 tracks are still waiting."
    )

    stub.answer = lambda r: Answer(400) if title_asked(r) == "song 0" else Answer()
    start(client)
    work(catalogue, stub)

    history = client.get("/api/v1/job-activity?pane=history").json()["jobs"]
    assert "Matched 0, Ambiguous 0, Unmatched 6, Failed 1" in [j["result"] for j in history]
    assert waiting(catalogue) == 0


def test_retrying_a_replaced_lookup_is_refused_and_leaves_the_newer_one_waiting(
    catalogue: Catalogue, client: TestClient, stub: Stub
) -> None:
    for name in ("one", "two"):
        track(catalogue, f"{name}.mp3", "A", name)

    def turn_off(_request: Request) -> Answer:
        turn(client, False)
        return Answer()

    stub.answer = turn_off
    jobs = []
    for _ in range(2):
        turn(client, True)
        jobs.append(start(client, {"scope": "filter", "filter": {}}))
        with catalogue.factory.begin() as session:
            session.execute(text("DELETE FROM provider_cache"))
        work(catalogue, stub)
    turn(client, True)
    left = waiting(catalogue)

    refused = client.post(f"/api/v1/jobs/{jobs[0]}/retry")

    assert (refused.status_code, refused.json()["message"]) == (
        409,
        "A newer lookup replaced this one, so there is nothing left to retry.",
    )
    assert waiting(catalogue) == left > 0
    assert client.post(f"/api/v1/jobs/{jobs[1]}/retry").status_code == 200


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"scope": "state", "state": "matched"}, "nothing_to_look_up"),
        ({"scope": "filter", "filter": {"search": "wanted"}}, None),
    ],
)
def test_a_lookup_covers_exactly_what_was_chosen(
    catalogue: Catalogue, client: TestClient, body: dict[str, Any], code: str | None
) -> None:
    track(catalogue, "wanted.mp3", "A", "wanted")
    track(catalogue, "other.mp3", "A", "other")
    turn(client, True)

    response = client.post(f"{API}/lookups", json=body)

    assert response.json().get("code") == code
    assert waiting(catalogue) == (0 if code else 1)
