"""Cover art (ADR-0096 to ADR-0100), against a loopback stand-in and generated pictures."""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import io
import socket
import struct
import threading
import time
import uuid
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from PIL import Image
from sqlalchemy import select, text, update

from tests.stub_musicbrainz import Answer, serve
from tests.test_metadata_answers import approve_all, proposals, rescanned, standing
from tests.test_metadata_lookup import API, track
from tests.test_planning_decisions import signed_in
from trackledger import config
from trackledger.catalogue.artwork import ArtworkStore
from trackledger.catalogue.readers.base import ArtworkObservation
from trackledger.enrichment import answers, cover_lookup
from trackledger.jobs.worker import Worker
from trackledger.persistence.catalogue import Asset, File, FileArtwork, FileRevision, FileTags
from trackledger.persistence.enrichment import MetadataDecision, ReleaseCover
from trackledger.persistence.models import Job
from trackledger.persistence.planning import Action
from trackledger.providers import coverart
from trackledger.providers import gate as gating
from trackledger.providers import http as transport
from trackledger.providers.contract import Outcome
from trackledger.providers.coverart import CoverArtArchive, CoverReply

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue
    from tests.stub_musicbrainz import Request, Stub
    from trackledger.providers.contract import Reply

RELEASE = "11111111-2222-3333-4444-555555555555"
RECORDING = uuid.UUID(int=7)


def picture(
    colour: tuple[int, int, int] = (200, 10, 10), size: int = 40, fmt: str = "JPEG"
) -> bytes:
    made = io.BytesIO()
    Image.new("RGB", (size, size), colour).save(made, fmt)
    return made.getvalue()


def claiming(width: int, height: int) -> bytes:
    """A small PNG whose header claims ``width`` by ``height``."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = struct.pack(">I", zlib.crc32(kind + data))
        return struct.pack(">I", len(data)) + kind + data + crc

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    body = chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\0" * 100))
    return b"\x89PNG\r\n\x1a\n" + body + chunk(b"IEND", b"")


def host_of(request: Request) -> str:
    fields = request.raw.split(b"\r\n\r\n")[0].decode("ascii").split("\r\n")[1:]
    return next(v.strip() for k, _, v in (f.partition(":") for f in fields) if k == "Host")


def redirect(location: str | None, status: int = 307) -> Answer:
    return Answer(status, b"", {} if location is None else {"Location": location})


def archive(images: dict[str, Answer] | None = None) -> Callable[[Request], Answer]:
    """Three hops as the archive makes them. ``images`` answers the last, by release."""

    def answer(request: Request) -> Answer:
        host = host_of(request)
        release = request.target.split("mbid-")[-1][:36]
        if host == "coverartarchive.org":
            release = request.target.split("/")[2]
            name = f"mbid-{release}"
            return redirect(f"http://archive.org/download/{name}/{name}.jpg")
        if host == "archive.org":
            return redirect(f"https://ia800.us.archive.org/1/items/mbid-{release}/x.jpg", 302)
        given: Answer | None = (images or {}).get(release)
        red, green, blue = hashlib.sha256(release.encode()).digest()[:3]
        return given or Answer(200, picture((red, green, blue)), {"Content-Type": "text/html"})

    return answer


def provider(stub: Stub) -> CoverArtArchive:
    def opener(_host: str) -> http.client.HTTPConnection:
        return http.client.HTTPConnection("127.0.0.1", stub.port, timeout=5)

    return CoverArtArchive("9", opener=opener)


def ask(stub: Stub) -> Reply:
    client = provider(stub)
    connection = client.connect()
    try:
        return client.send(connection, client.front_request(RELEASE))
    finally:
        connection.close()


@pytest.fixture
def stub() -> Iterator[Stub]:
    with serve() as server:
        yield server


# -- the client --------------------------------------------------------------


def test_the_chain_is_followed_and_the_bytes_kept_as_received(stub: Stub) -> None:
    sent = picture(fmt="PNG")
    stub.answer = archive({RELEASE: Answer(200, sent, {"Content-Type": "text/html"})})

    reply = ask(stub)

    assert isinstance(reply, CoverReply)
    assert (reply.data, reply.mime_type, reply.width) == (sent, "image/png", 40)
    assert [host_of(r) for r in stub.requests] == [
        "coverartarchive.org",
        "archive.org",
        "ia800.us.archive.org",
    ]
    assert stub.requests[0].target == f"/release/{RELEASE}/front-500"
    agent = b"User-Agent: TrackLedger/9 ( https://github.com/martynjsimpson/trackLedger )"
    assert all(agent in r.raw for r in stub.requests)


@pytest.mark.parametrize(
    "location",
    [
        "https://example.com/mbid-{r}/x",
        "https://evilarchive.org/mbid-{r}/x",
        "https://archive.org.evil.example/mbid-{r}/x",
        "https://archive.org@example.com/mbid-{r}/x",
        "https://archive.org:8443/mbid-{r}/x",
        "http://archive.org:443/mbid-{r}/x",
        "http://169.254.169.254/mbid-{r}/x",
        "https://archive.org./mbid-{r}/x",
        "https://example.com\\@archive.org/mbid-{r}/x",
        "file:///etc/passwd",
        "ftp://archive.org/mbid-{r}/x",
        "https://[/mbid-{r}/x",
    ],
)
def test_a_redirect_elsewhere_is_refused_and_nothing_is_sent_there(
    stub: Stub, location: str
) -> None:
    stub.answer = lambda _request: redirect(location.format(r=RELEASE))

    reply = ask(stub)

    assert (reply.outcome, reply.detail) == (Outcome.PERMANENT, "elsewhere")
    assert len(stub.requests) == 1


@pytest.mark.parametrize(
    ("second", "detail"),
    [
        (redirect("https://example.com/x"), "elsewhere"),
        (redirect("/download/again"), "elsewhere"),
        (redirect(None), "elsewhere"),
        (None, "other_release"),
    ],
    ids=["elsewhere", "loop", "no-location", "another-release"],
)
def test_a_redirect_that_goes_wrong(stub: Stub, second: Answer | None, detail: str) -> None:
    first = RELEASE if second is not None else str(uuid.uuid4())
    stub.answer = lambda r: (
        redirect(f"https://archive.org/download/mbid-{first}/x")
        if host_of(r) == "coverartarchive.org"
        else second or Answer(500)
    )

    reply = ask(stub)

    assert (reply.outcome, reply.detail) == (Outcome.PERMANENT, detail)
    assert len(stub.requests) <= 1 + coverart.MAX_REDIRECTS


@pytest.mark.parametrize(
    ("last", "outcome", "detail"),
    [
        (Answer(200, b"<html>"), Outcome.PERMANENT, "not_an_image"),
        (Answer(200, b"<svg xmlns='http://www.w3.org/2000/svg'/>"), None, "not_an_image"),
        (Answer(200, picture(fmt="GIF")), None, "not_an_image"),
        (Answer(200, picture()[:300]), None, "not_an_image"),
        (Answer(200, claiming(30_000, 30_000)), None, "too_many_pixels"),
        (Answer(200, claiming(2001, 2000)), None, "too_many_pixels"),
        (Answer(200, b"x" * (coverart.MAX_BYTES + 1)), None, "too_large"),
        (Answer(200, b"x", short_by=20), Outcome.TRANSIENT, None),
        (Answer(200, b"x", delay=1.0), Outcome.TRANSIENT, None),
        (Answer(404), Outcome.PERMANENT, "not_served"),
        (Answer(403), Outcome.PERMANENT, "not_served"),
        (Answer(500), Outcome.TRANSIENT, None),
        (Answer(503), Outcome.THROTTLED, None),
    ],
    ids=[
        "html",
        "svg",
        "gif",
        "cut-off-jpeg",
        "900-megapixels",
        "over-the-pixel-limit",
        "too-long",
        "short",
        "slow",
        "404",
        "403",
        "500",
        "503",
    ],
)
def test_what_storage_sends_is_checked_and_is_never_not_found(
    stub: Stub,
    monkeypatch: pytest.MonkeyPatch,
    last: Answer,
    outcome: Outcome | None,
    detail: str | None,
) -> None:
    monkeypatch.setattr(coverart, "DEADLINE", 0.5 if last.delay else 30.0)
    stub.answer = archive({RELEASE: last})

    reply = ask(stub)

    assert reply.outcome is (outcome or Outcome.PERMANENT)
    assert detail is None or reply.detail == detail


@pytest.mark.parametrize(
    ("status", "outcome"),
    [(404, Outcome.NO_MATCH), (403, Outcome.AUTHENTICATION), (503, Outcome.THROTTLED)],
)
def test_only_the_archive_itself_says_there_is_no_cover(
    stub: Stub, status: int, outcome: Outcome
) -> None:
    stub.answer = lambda _request: Answer(status)

    assert ask(stub).outcome is outcome


# -- a library ---------------------------------------------------------------


@pytest.fixture
def library(catalogue: Catalogue, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Catalogue:
    monkeypatch.setattr(gating, "INTERVAL", 0.01)
    monkeypatch.setattr(gating, "_MAX_BACKOFF_SECONDS", 0.0)
    catalogue.settings = catalogue.settings.model_copy(update={"assets_dir": tmp_path})
    monkeypatch.setattr(config, "get_settings", lambda: catalogue.settings)
    return catalogue


@pytest.fixture
def client(library: Catalogue) -> Iterator[TestClient]:
    with signed_in(library) as signed:
        yield signed


def ok(response: Any, status: int = 200) -> dict[str, Any]:
    assert response.status_code == status, response.text
    return dict(response.json())


def chosen(
    library: Catalogue,
    file_id: uuid.UUID,
    release: str = RELEASE,
    title: str = "L",
    recording_id: uuid.UUID = RECORDING,
) -> None:
    """The owner has accepted a match and chosen ``release`` for it."""
    recording = {"title": "T", "artist_credit": [], "url": "https://example.test/r"}
    match = recording | {"version": None, "source": "isrc", "comparison": None}
    described = {
        "id": release,
        "title": title,
        "credit": "Solo",
        "date": "2001",
        "track": "1",
        "disc": "1",
        "reason": None,
        "recording": recording,
    }
    with library.factory.begin() as session:
        file = session.get_one(File, file_id)
        about = (session, library.library_id, file_id, file.current_revision_id)
        answers._record(
            *about, "match", provider="musicbrainz", recording_id=recording_id, snapshot=match
        )
        answers._record(
            *about,
            "album",
            provider="musicbrainz",
            recording_id=recording_id,
            release_id=uuid.UUID(release),
            snapshot=described,
        )


def embed(
    library: Catalogue,
    file_id: uuid.UUID,
    data: bytes,
    *,
    kind: int | None = 3,
    position: int = 0,
    mime: str = "image/jpeg",
) -> str:
    sha = hashlib.sha256(data).hexdigest()
    with library.factory.begin() as session:
        asset = ArtworkStore(library.settings.assets_dir).store(
            session, ArtworkObservation(data, sha, mime, kind, None, position)
        )
        assert asset is not None
        session.add(
            FileArtwork(
                revision_id=session.get_one(File, file_id).current_revision_id,
                asset_sha256=sha,
                picture_type=kind,
                source="id3-apic",
                position=position,
            )
        )
    return sha


def add(library: Catalogue, path: str, release: str | None = RELEASE, **tags: Any) -> uuid.UUID:
    file_id = track(library, path, "Solo", path, **tags)[0]
    if release is not None:
        chosen(library, file_id, release)
    return file_id


def turn(client: TestClient, enabled: bool) -> None:
    ok(client.put(f"{API}/providers/coverartarchive", json={"enabled": enabled}))


def find(library: Catalogue, client: TestClient, stub: Stub, **scope: Any) -> Job:
    scope = scope or {"scope": "state", "state": "to_find"}
    body = {"question": "cover"} | scope
    job_id = ok(client.post(f"{API}/lookups", json=body), 202)["job_id"]
    return work(library, stub, job_id)


def work(library: Catalogue, stub: Stub, job_id: str) -> Job:
    worker = Worker(
        library.settings, "metadata", engine=library.engine, cover_provider=provider(stub)
    )
    assert worker._run_one()
    with library.factory() as session:
        job: Job = session.get_one(Job, uuid.UUID(job_id))
        return job


def cover(client: TestClient, file_id: uuid.UUID) -> dict[str, Any]:
    return dict(ok(client.get(f"{API}/files/{file_id}"))["cover"])


def say(client: TestClient, file_id: uuid.UUID, choice: str, status: int = 200) -> dict[str, Any]:
    now = ok(client.get(f"{API}/files/{file_id}"))
    body = {"answer": "cover", "revision_id": now["revision_id"], "choice": choice}
    if choice == "use":
        body |= {
            "release_id": now["cover"]["release"]["id"],
            "asset_sha256": now["cover"]["found"]["asset_sha256"],
        }
    return ok(client.post(f"{API}/files/{file_id}/answers", json=body), status)


def states(client: TestClient) -> dict[str, int]:
    return {k: v for k, v in ok(client.get(f"{API}/covers/summary"))["counts"].items() if v}


def artwork(library: Catalogue) -> dict[uuid.UUID, tuple[str | None, str | None]]:
    """``{file: (before, after)}`` of the current artwork proposals."""
    with library.factory() as session:
        rows = session.scalars(
            select(Action).where(Action.status == "proposed", Action.type == "set_artwork")
        )
        return {a.target_file_id: (a.changes[0]["before"], a.changes[0]["after"]) for a in rows}


@pytest.mark.integration
def test_each_release_is_asked_about_once_and_the_switch_is_its_own(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    other = str(uuid.uuid4())
    for number in range(12):
        add(library, f"a/{number}.mp3")
    add(library, "b/1.mp3", other)
    body = {"question": "cover", "scope": "state", "state": "to_find"}
    refused = ok(client.post(f"{API}/lookups", json=body), 409)
    assert refused["code"] == "provider_off"
    assert ok(client.get(f"{API}/summary"))["provider"]["enabled"] is False
    turn(client, True)
    preview = ok(client.post(f"{API}/lookups/preview", json=body))
    assert (preview["files"], preview["questions"], preview["no_request"]) == (13, 2, 0)
    stub.answer = archive()

    job = find(library, client, stub)

    assert job.state == "succeeded", job.error
    assert len(stub.requests) == 6
    history = client.get("/api/v1/job-activity?pane=history").json()["jobs"]
    assert [j["result"] for j in history] == ["Covers found 13, Not found 0"]
    assert states(client) == {"ready": 13}
    listed = ok(client.get(f"{API}/covers?state=ready"))
    assert (listed["total"], len(listed["files"])) == (13, 13)
    assert listed["files"][0]["cover"]["width"] == 40
    again = ok(client.post(f"{API}/lookups", json=body), 409)
    assert again["code"] == "nothing_to_look_up"

    turn(client, False)
    add(library, "c/1.mp3", str(uuid.uuid4()))
    assert ok(client.post(f"{API}/lookups", json=body), 409)["code"] == "provider_off"


@pytest.mark.integration
def test_turning_it_off_during_a_run_stops_the_requests(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    for number in range(2):
        add(library, f"{number}.mp3", str(uuid.uuid4()))
    turn(client, True)
    answer = archive()

    def and_off(request: Request) -> Answer:
        given = answer(request)
        if host_of(request).startswith("ia800"):
            turn(client, False)
        return given

    stub.answer = and_off

    job = find(library, client, stub)

    assert (job.state, len(stub.requests)) == ("failed", 3)
    assert states(client) == {"ready": 1, "to_find": 1}


@pytest.mark.integration
def test_one_failure_goes_on_and_three_unanswered_stop_until_retried(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    releases = sorted(str(uuid.uuid4()) for _ in range(5))
    for number, release in enumerate(releases):
        add(library, f"{number}.mp3", release)
    turn(client, True)
    good = archive()
    one_bad = archive({releases[0]: Answer(200, b"<html>")})
    stub.answer = lambda r: (
        Answer(500) if any(release in r.target for release in releases[1:4]) else one_bad(r)
    )

    job = find(library, client, stub)

    assert job.state == "queued"
    assert "could not be reached" in (job.error or "")
    with library.factory() as session:
        held = {
            str(row.release_id): (row.outcome, row.reason)
            for row in session.scalars(select(ReleaseCover))
        }
    assert held[releases[0]] == ("failed", "not_an_image")
    assert {held[r] for r in releases[1:4]} == {("failed", "unavailable")}
    assert releases[4] not in held

    with library.factory.begin() as session:
        session.execute(text("UPDATE provider_throttle SET next_request_at = now()"))
        session.execute(text("UPDATE job SET not_before = now()"))
    stub.answer = good
    assert work(library, stub, str(job.id)).state == "succeeded"
    # The first was settled, so a retry leaves it for the next search.
    assert states(client) == {"ready": 4, "failed": 1}


@pytest.mark.integration
def test_a_cover_proposal_ends_with_the_release_it_rests_on(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    file_id = add(library, "a.mp3", genre="x")
    spare = add(library, "copy.mp3", None)
    with library.factory() as session:
        revisions = [session.get_one(File, f).current_revision_id for f in (file_id, spare)]
    library.group(*zip((file_id, spare), revisions, strict=True))
    turn(client, True)
    stub.answer = archive()
    find(library, client, stub)
    say(client, file_id, "use")
    library.run()
    approve_all(library)
    before = proposals(library)
    mine = before[(file_id, "artwork")]
    assert set(standing(library).values()) == {None}

    chosen(library, file_id, str(uuid.uuid4()))

    assert standing(library)[mine] == "decision_changed"
    assert [code for action, code in standing(library).items() if action != mine] == [None] * (
        len(before) - 1
    )
    assert cover(client, file_id)["state"] == "needs_another_look"
    library.run()
    assert artwork(library) == {}
    chosen(library, file_id)
    library.run()
    assert proposals(library)[(file_id, "artwork")] == mine


@pytest.mark.integration
def test_keep_stops_a_copys_image_and_the_same_image_leaves_its_proposal(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    keeper = add(library, "keeper.mp3", album="L", year="1999")
    spare = add(library, "copy.mp3", None)
    with library.factory() as session:
        revisions = [session.get_one(File, f).current_revision_id for f in (keeper, spare)]
    library.group(*zip((keeper, spare), revisions, strict=True))
    data = picture((1, 2, 3))
    sha = embed(library, spare, data)
    library.run()
    copied = proposals(library)[(keeper, "artwork")]

    say(client, keeper, "keep")
    library.run()
    assert artwork(library) == {}
    undo = cover(client, keeper)["answer"]["id"]
    ok(client.post(f"{API}/files/{keeper}/answers/{undo}/undo"))
    library.run()
    assert proposals(library)[(keeper, "artwork")] == copied

    turn(client, True)
    stub.answer = archive({RELEASE: Answer(200, data)})
    find(library, client, stub, scope="file", file_id=str(keeper))
    assert cover(client, keeper)["found"]["asset_sha256"] == sha
    approve_all(library)
    say(client, keeper, "use")
    library.run()
    assert proposals(library)[(keeper, "artwork")] == copied
    assert standing(library)[copied] is None


@pytest.mark.integration
def test_only_the_front_cover_changes_and_other_pictures_stay(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    only = add(library, "only.mp3")
    both = add(library, "both.mp3")
    back = add(library, "back.mp3")
    two = add(library, "two.mp3")
    old = embed(library, only, picture((1, 1, 1)))
    embed(library, both, picture((1, 1, 1)))
    embed(library, both, picture((2, 2, 2)), kind=4, position=1)
    embed(library, back, picture((2, 2, 2)), kind=4)
    embed(library, two, picture((1, 1, 1)))
    embed(library, two, picture((2, 2, 2)), position=1)
    turn(client, True)
    stub.answer = archive()
    # All four are on one release, so one search serves them.
    find(library, client, stub, scope="file", file_id=str(only))
    new = cover(client, only)["found"]["asset_sha256"]
    assert cover(client, two)["can"] == {"use": False, "keep": True, "remove": False}
    assert say(client, two, "use", 409)["code"] == "cover_unclear"
    assert say(client, back, "remove", 409)["code"] == "no_cover"

    say(client, only, "use")
    say(client, both, "remove")
    say(client, back, "use")
    library.run()

    assert artwork(library) == {
        only: (old, new),
        both: (hashlib.sha256(picture((1, 1, 1))).hexdigest(), None),
        back: (None, new),
    }
    missing = "/api/v1/catalogue/files?view=all_proposed&issue=no_artwork"
    assert ok(client.get(missing))["files"] == []
    say(client, only, "remove")
    library.run()
    ok(client.get(f"/api/v1/catalogue/files/{only}/projection"))
    assert [f["path"] for f in ok(client.get(missing))["files"]] == ["only.mp3"]

    say(client, back, "keep")
    for file_id in (only, back):
        rescanned(library, file_id)
        chosen(library, file_id)
    assert cover(client, only)["answer"]["current"] is False
    assert cover(client, only)["state"] == "needs_another_look"
    assert cover(client, back)["state"] == "answered"


@pytest.mark.integration
def test_adding_in_bulk_takes_only_untouched_tracks_and_skips_what_changed(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    files = {name: add(library, f"{name}.mp3") for name in ("add", "kept", "later", "picture")}
    embed(library, files["picture"], picture())
    unread = add(library, "unread.mp3")
    with library.factory.begin() as session:
        revision = session.get_one(File, unread).current_revision_id
        session.get_one(FileTags, revision).raw_frames = [{"kind": "picture"}]
    say(client, files["kept"], "keep")
    turn(client, True)
    stub.answer = archive()
    find(library, client, stub)

    made = ok(client.post(f"{API}/accept-previews", json={"kind": "cover"}), 201)
    assert (made["matched"], made["eligible"], made["exceptions"]) == (2, 2, [])
    items = ok(client.get(f"{API}/accept-previews/{made['id']}/items"))
    assert [i["relative_path"] for i in items["items"]] == ["add.mp3", "later.mp3"]
    say(client, files["later"], "keep")
    done = ok(
        client.post(f"{API}/accept-previews/{made['id']}/confirm", json={"expected_count": 2})
    )

    assert (done["applied"], [s["code"] for s in done["skips"]]) == (1, ["already_answered"])
    library.run()
    assert list(artwork(library)) == [files["add"]]
    with library.factory() as session:
        stored = session.scalar(
            select(MetadataDecision).where(
                MetadataDecision.file_id == files["add"], MetadataDecision.kind == "cover"
            )
        )
        assert stored is not None
        assert (stored.source, stored.snapshot and stored.snapshot["title"]) == ("bulk", "L")


@pytest.mark.integration
def test_a_declined_image_is_not_added_in_bulk(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    file_id = add(library, "a.mp3")
    turn(client, True)
    stub.answer = archive()
    find(library, client, stub)
    found = cover(client, file_id)["found"]["asset_sha256"]
    with library.factory.begin() as session:
        revision = session.get_one(File, file_id).current_revision_id
        sha = session.get_one(FileRevision, revision).sha256
        session.execute(
            text(
                "INSERT INTO declined_value (id, library_id, field, value, audio, decided_at) "
                "VALUES (gen_random_uuid(), :library, 'artwork', :value, "
                "ARRAY['bytes:sha256:' || :sha], now())"
            ),
            {"library": library.library_id, "value": found, "sha": sha},
        )

    made = ok(client.post(f"{API}/accept-previews", json={"kind": "cover"}), 201)

    assert [e["code"] for e in made["exceptions"]] == ["cover_declined"]


@pytest.mark.integration
def test_an_embedded_picture_claiming_to_be_a_page_only_downloads(
    library: Catalogue, client: TestClient
) -> None:
    file_id = add(library, "a.mp3", None)
    page = embed(library, file_id, b"<script>alert(1)</script>", mime="text/html")
    real = embed(library, file_id, picture(), position=1)

    served = client.get(f"/api/v1/catalogue/artwork/{page}?thumbnail=false")
    shown = client.get(f"/api/v1/catalogue/artwork/{real}?thumbnail=false")

    assert served.headers["content-type"] == "application/octet-stream"
    assert served.headers["content-disposition"] == "attachment"
    assert shown.headers["content-type"] == "image/jpeg"
    assert {r.headers["x-content-type-options"] for r in (served, shown)} == {"nosniff"}


@pytest.mark.integration
def test_one_image_stored_by_many_at_once_is_one_asset(library: Catalogue) -> None:
    data = picture(size=900)
    sha = hashlib.sha256(data).hexdigest()
    together = threading.Barrier(4)

    def store(_number: int) -> bool:
        with library.factory.begin() as session:
            session.execute(text("SELECT 1"))
            together.wait(30)
            asset = ArtworkStore(library.settings.assets_dir).store(
                session, ArtworkObservation(data, sha, "image/jpeg", 3, None, 0)
            )
            return asset is not None and asset.thumbnail_key is not None

    with ThreadPoolExecutor(4) as pool:
        assert all(pool.map(store, range(4)))

    assert not list(library.settings.assets_dir.rglob("*.partial"))
    with library.factory() as session:
        assert len(session.scalars(select(Asset)).all()) == 1


# -- guards found unproven at the release audit ------------------------------


def test_a_body_that_states_no_length_is_still_bounded(stub: Stub) -> None:
    data = b"x" * (coverart.MAX_BYTES + 1)
    chunked = f"{len(data):x}\r\n".encode() + data + b"\r\n0\r\n\r\n"
    stub.answer = archive({RELEASE: Answer(200, chunked, {"Transfer-Encoding": "chunked"})})

    reply = ask(stub)

    assert (reply.outcome, reply.detail) == (Outcome.PERMANENT, "too_large")


def test_headers_sent_a_byte_at_a_time_cannot_outlast_the_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ours, theirs = socket.socketpair()
    ours.settimeout(5)
    stopped = threading.Event()

    def drip() -> None:
        theirs.recv(65536)
        # Each byte restarts the socket timeout, so only the deadline can end this.
        with contextlib.suppress(OSError):
            for byte in b"HTTP/1.1 200 x\r\nX: " + b"x" * 40:
                theirs.sendall(bytes([byte]))
                if stopped.wait(0.1):
                    break
        theirs.close()

    class Dripped(http.client.HTTPConnection):
        def connect(self) -> None:
            self.sock = ours

    connection = Dripped("drip.invalid")
    connection.connect()
    server = threading.Thread(target=drip, daemon=True)
    server.start()
    monkeypatch.setattr(coverart, "DEADLINE", 0.4)
    client = CoverArtArchive("9")
    began = time.monotonic()
    try:
        reply = client.send(connection, client.front_request(RELEASE))
    finally:
        stopped.set()
        connection.close()
        server.join(5)

    assert reply.outcome is Outcome.TRANSIENT
    assert time.monotonic() - began < 3


def test_the_archive_is_reached_over_tls_on_port_443(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[tuple[str, int, type]] = []
    monkeypatch.setattr(transport, "connect", lambda *given: made.append(given))

    CoverArtArchive("9").connect()

    assert made == [("coverartarchive.org", 443, http.client.HTTPSConnection)]


@pytest.mark.integration
def test_a_found_cover_is_not_lost_to_a_later_failure(library: Catalogue, stub: Stub) -> None:
    store = ArtworkStore(library.settings.assets_dir)
    stub.answer = archive()
    release = uuid.UUID(RELEASE)
    with library.factory.begin() as session:
        cover_lookup._save(session, store, release, ask(stub), library.settings)
        # What a second worker would write after failing for the same release.
        cover_lookup._save(session, store, release, None, library.settings)
        held = session.scalars(select(ReleaseCover)).one()
        session.refresh(held)

        assert (held.outcome, held.reason) == ("found", None)


@pytest.mark.integration
def test_a_release_no_longer_wanted_or_already_held_is_not_asked_about(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    first, moved, held = sorted(str(uuid.uuid4()) for _ in range(3))
    add(library, "0.mp3", first)
    changed = add(library, "1.mp3", moved)
    add(library, "2.mp3", held)
    turn(client, True)
    good = archive()

    def meanwhile(request: Request) -> Answer:
        given = good(request)
        if host_of(request).startswith("ia800"):
            chosen(library, changed, str(uuid.uuid4()))
            with library.factory.begin() as session:
                session.add(
                    ReleaseCover(
                        provider="coverartarchive",
                        release_id=uuid.UUID(held),
                        outcome="not_found",
                        expires_at=datetime.now(UTC) + timedelta(days=1),
                    )
                )
        return given

    stub.answer = meanwhile

    assert find(library, client, stub).state == "succeeded"
    assert len(stub.requests) == 3


@pytest.mark.integration
def test_use_names_the_release_and_image_that_were_shown(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    file_id = add(library, "a.mp3")
    turn(client, True)
    stub.answer = archive()
    find(library, client, stub)
    now = ok(client.get(f"{API}/files/{file_id}"))
    body = {
        "answer": "cover",
        "choice": "use",
        "revision_id": now["revision_id"],
        "release_id": RELEASE,
        "asset_sha256": now["cover"]["found"]["asset_sha256"],
    }
    url = f"{API}/files/{file_id}/answers"

    other_release = ok(client.post(url, json=body | {"release_id": str(uuid.uuid4())}), 409)
    other_image = ok(client.post(url, json=body | {"asset_sha256": "0" * 64}), 409)

    assert (other_release["code"], other_image["code"]) == ("release_changed", "cover_changed")


@pytest.mark.integration
def test_confirming_skips_what_gained_a_picture_a_copy_or_another_release(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    pictured = add(library, "pictured.mp3")
    moved = add(library, "moved.mp3")
    offered = add(library, "offered.mp3", album="L", year="1999")
    spare = add(library, "spare.mp3", None)
    turn(client, True)
    stub.answer = archive()
    find(library, client, stub)
    made = ok(client.post(f"{API}/accept-previews", json={"kind": "cover"}), 201)
    assert made["eligible"] == 3

    embed(library, pictured, picture((1, 1, 1)))
    # The new release has a cover too, so the track is ready again, for another one.
    chosen(library, moved, str(uuid.uuid4()))
    find(library, client, stub, scope="file", file_id=str(moved))
    with library.factory() as session:
        revisions = [session.get_one(File, f).current_revision_id for f in (offered, spare)]
    library.group(*zip((offered, spare), revisions, strict=True))
    embed(library, spare, picture((2, 2, 2)))
    library.run()
    done = ok(
        client.post(f"{API}/accept-previews/{made['id']}/confirm", json={"expected_count": 3})
    )

    assert done["applied"] == 0
    assert sorted(s["code"] for s in done["skips"]) == [
        "copy_offers_cover",
        "cover_appeared",
        "cover_changed",
    ]


@pytest.mark.integration
def test_a_cover_answer_ends_a_copys_approval_before_anything_is_simulated(
    library: Catalogue, client: TestClient
) -> None:
    keeper = add(library, "keeper.mp3", album="L", year="1999")
    spare = add(library, "copy.mp3", None)
    with library.factory() as session:
        revisions = [session.get_one(File, f).current_revision_id for f in (keeper, spare)]
    library.group(*zip((keeper, spare), revisions, strict=True))
    embed(library, spare, picture((1, 2, 3)))
    library.run()
    approve_all(library)
    copied = proposals(library)[(keeper, "artwork")]
    assert standing(library)[copied] is None

    say(client, keeper, "keep")

    assert standing(library)[copied] == "decision_changed"
    assert "decisions" in client.get("/api/v1/actions/summary").json()["inputs_changed"]


@pytest.mark.integration
def test_keep_holds_after_the_file_changes(library: Catalogue, client: TestClient) -> None:
    keeper = add(library, "keeper.mp3", album="L", year="1999")
    say(client, keeper, "keep")
    rescanned(library, keeper)
    with library.factory.begin() as session:
        revision = session.get_one(File, keeper).current_revision_id
        # As the scanner would have it, so that this stays the copy worth keeping.
        session.execute(
            update(FileRevision)
            .where(FileRevision.id == revision)
            .values(
                container="mp3",
                audio_codec="mp3",
                bitrate_bps=320_000,
                bitrate_source="frame_header",
            )
        )
    spare = add(library, "copy.mp3", None)
    with library.factory() as session:
        revisions = [session.get_one(File, f).current_revision_id for f in (keeper, spare)]
    library.group(*zip((keeper, spare), revisions, strict=True))
    embed(library, spare, picture((1, 2, 3)))

    library.run()
    assert artwork(library) == {}
    ok(client.post(f"{API}/files/{keeper}/answers/{cover_answer(library, keeper)}/undo"))
    library.run()
    assert list(artwork(library)) == [keeper]


def cover_answer(library: Catalogue, file_id: uuid.UUID) -> uuid.UUID:
    with library.factory() as session:
        found = session.scalars(
            select(MetadataDecision.id).where(
                MetadataDecision.file_id == file_id,
                MetadataDecision.kind == "cover",
                MetadataDecision.revoked_at.is_(None),
            )
        ).one()
    return uuid.UUID(str(found))


@pytest.mark.integration
def test_a_use_given_for_an_older_file_proposes_nothing(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    file_id = add(library, "a.mp3")
    turn(client, True)
    stub.answer = archive()
    find(library, client, stub)
    say(client, file_id, "use")

    rescanned(library, file_id)
    chosen(library, file_id)
    library.run()

    assert artwork(library) == {}


@pytest.mark.integration
def test_a_copy_to_be_removed_gets_no_cover_and_is_not_listed(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    keeper = add(library, "keeper.mp3", None, album="L", year="1999")
    spare = add(library, "spare.mp3")
    turn(client, True)
    stub.answer = archive()
    find(library, client, stub)
    say(client, spare, "use")
    with library.factory() as session:
        revisions = [session.get_one(File, f).current_revision_id for f in (keeper, spare)]
    library.group(*zip((keeper, spare), revisions, strict=True))

    library.run()

    assert (spare, "artwork") not in proposals(library)
    assert states(client) == {}
    assert cover(client, spare)["state"] is None


@pytest.mark.integration
def test_a_picture_that_could_not_be_stored_allows_only_keeping(
    library: Catalogue, client: TestClient
) -> None:
    file_id = add(library, "a.mp3")
    with library.factory.begin() as session:
        revision = session.get_one(File, file_id).current_revision_id
        session.get_one(FileTags, revision).raw_frames = [{"kind": "picture"}]

    assert cover(client, file_id)["can"] == {"use": False, "keep": True, "remove": False}
    assert say(client, file_id, "remove", 409)["code"] == "cover_unclear"


# -- fixes after the release audit -------------------------------------------


@pytest.mark.integration
def test_a_thumbnail_that_failed_once_is_made_on_the_next_search(
    library: Catalogue, client: TestClient, stub: Stub, monkeypatch: pytest.MonkeyPatch
) -> None:
    file_id = add(library, "a.mp3")
    turn(client, True)
    stub.answer = archive()
    with monkeypatch.context() as broken:
        broken.setattr(ArtworkStore, "_make_thumbnail", lambda *_: (None, None, None, "no room"))
        find(library, client, stub)
    assert states(client) == {"failed": 1}

    find(library, client, stub, scope="state", state="failed")

    assert states(client) == {"ready": 1}
    assert cover(client, file_id)["found"]["width"] == 40


@pytest.mark.integration
def test_releases_that_failed_are_asked_about_last(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    releases = sorted(str(uuid.uuid4()) for _ in range(4))
    for number, release in enumerate(releases):
        add(library, f"{number}.mp3", release)
    turn(client, True)
    good = archive()
    stub.answer = lambda r: (
        Answer(500) if any(release in r.target for release in releases[:3]) else good(r)
    )
    job = find(library, client, stub)
    assert states(client) == {"failed": 3, "to_find": 1}

    with library.factory.begin() as session:
        session.execute(text("UPDATE provider_throttle SET next_request_at = now()"))
        session.execute(text("UPDATE job SET not_before = now()"))
    work(library, stub, str(job.id))

    assert states(client) == {"failed": 3, "ready": 1}


@pytest.mark.parametrize("scans", [1, coverart.MAX_SCANS + 1])
def test_a_jpeg_with_too_many_scans_is_not_decoded(scans: int) -> None:
    made = io.BytesIO()
    Image.effect_noise((64, 64), 40).convert("RGB").save(made, "JPEG", progressive=True)
    data = made.getvalue()
    assert isinstance(coverart.read_image(data), CoverReply)
    # The last scan again and again, which a decoder accepts and works through.
    scan = data[data.rindex(b"\xff\xda") : -2]

    reply = coverart.read_image(data[:-2] + scan * scans + data[-2:])

    assert isinstance(reply, CoverReply) == (scans == 1)


@pytest.mark.integration
def test_an_answer_says_why_it_no_longer_counts(
    library: Catalogue, client: TestClient, stub: Stub
) -> None:
    file_id = add(library, "a.mp3")
    turn(client, True)
    stub.answer = archive()
    find(library, client, stub)
    say(client, file_id, "use")
    answer = cover(client, file_id)["answer"]
    assert answer["why"] is None

    def still_right() -> Any:
        revision = ok(client.get(f"{API}/files/{file_id}"))["revision_id"]
        url = f"{API}/files/{file_id}/answers/{answer['id']}/still-right"
        return client.post(url, json={"revision_id": revision})

    rescanned(library, file_id)
    assert cover(client, file_id)["answer"]["why"] == "file_changed"
    chosen(library, file_id, str(uuid.uuid4()))
    assert cover(client, file_id)["answer"]["why"] == "release_changed"
    assert ok(still_right(), 409)["code"] == "release_changed"
    # The same release for another recording is a change as well.
    chosen(library, file_id, recording_id=uuid.UUID(int=8))
    assert cover(client, file_id)["answer"]["why"] == "release_changed"
    assert ok(still_right(), 409)["code"] == "release_changed"
    chosen(library, file_id)
    assert ok(still_right())["cover"]["answer"]["why"] is None
