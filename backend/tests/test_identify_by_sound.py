"""The sound step of a lookup, from the owner's click, against two stub providers.

What it may settle (ADR-0088), what a failure costs (ADR-0087, ADR-0090) and when
nothing at all is sent. The adapter's own classing is in ``test_acoustid.py``.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs

import pytest
from alembic import command as alembic_command
from sqlalchemy import func, select, text

from tests.stub_musicbrainz import Answer, found, recording, serve
from tests.test_acoustid import APP_KEY, USER_KEY, adapter, error
from tests.test_metadata_bulk import match_rule, ok
from tests.test_metadata_lookup import (
    API,
    EVERYTHING,
    counts,
    detail,
    job,
    start,
    track,
    waiting,
    work,
)
from tests.test_planning_decisions import signed_in
from trackledger.analysis.fingerprint import compress
from trackledger.config import load_settings
from trackledger.jobs.worker import Worker
from trackledger.persistence.analysis import FileEvidence
from trackledger.persistence.enrichment import ProviderCache
from trackledger.persistence.schema import alembic_config
from trackledger.providers import acoustid
from trackledger.providers import gate as gating

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue
    from tests.stub_musicbrainz import Request, Stub

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (gating, acoustid):
        monkeypatch.setattr(module, "INTERVAL", 0.01)
    monkeypatch.setattr(gating, "_MAX_BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(gating, "_MAX_BUSY_BACKOFF_SECONDS", 0.0)


@pytest.fixture
def keyed(catalogue: Catalogue, test_database_url: str) -> Catalogue:
    """The catalogue of an owner who has given both keys."""
    given = catalogue.settings.owner_password
    assert given is not None
    settings = load_settings(
        _env_file=None,
        DATABASE_URL=test_database_url,
        TRACKLEDGER_OWNER_USERNAME=catalogue.settings.owner_username,
        TRACKLEDGER_OWNER_PASSWORD=given.get_secret_value(),
        TRACKLEDGER_ALLOW_INSECURE_COOKIES="true",
        TRACKLEDGER_ACOUSTID_APP_KEY=APP_KEY,
        TRACKLEDGER_ACOUSTID_USER_KEY=USER_KEY,
    )
    return replace(catalogue, settings=settings)


def heard(*recording_ids: str) -> Answer:
    result = {"score": 0.9, "recordings": [{"id": value} for value in recording_ids]}
    return Answer(body=json.dumps({"status": "ok", "results": [result]}).encode())


@dataclass
class Library:
    """A catalogue, its owner's browser and the two providers."""

    catalogue: Catalogue
    client: TestClient
    mb: Stub
    ac: Stub

    def __post_init__(self) -> None:
        #: What MusicBrainz holds by ID, and what its search finds by title.
        self.known: dict[str, dict[str, Any]] = {}
        self.searched: list[dict[str, Any]] = []
        #: The recordings AcoustID names for each track's fingerprint.
        self.named: dict[str, tuple[str, ...]] = {}
        self.ids: list[uuid.UUID] = []
        self.revisions: list[uuid.UUID] = []
        self.mb.answer = self._musicbrainz
        self.ac.answer = self._acoustid

    def _musicbrainz(self, request: Request) -> Answer:
        if not request.target.startswith("/ws/2/recording/"):
            return found(*self.searched)
        value = request.target.split("/")[4].split("?")[0]
        if value not in self.known:
            return Answer(404)
        return Answer(body=json.dumps(self.known[value]).encode())

    def _acoustid(self, request: Request) -> Answer:
        sent = parse_qs(request.body.decode())["fingerprint"][0]
        return heard(*self.named.get(sent, ()))

    def add(
        self,
        artist: str | None = "Solo",
        title: str | None = "Song",
        *,
        names: tuple[dict[str, Any], ...] = (),
        analysed: bool = True,
    ) -> uuid.UUID:
        number = len(self.ids) + 1
        file_id, revision_id = track(self.catalogue, f"{number}.mp3", artist, title)
        values = [(number * 2654435761 * step) & 0xFFFFFFFF for step in range(1, 100)]
        if analysed:
            with self.catalogue.factory.begin() as session:
                session.add(
                    FileEvidence(
                        library_id=self.catalogue.library_id,
                        file_id=file_id,
                        revision_id=revision_id,
                        mechanism="fingerprint",
                        status="ok",
                        value=",".join(map(str, values)),
                        comparison_domain="test",
                        algorithm="chromaprint",
                        algorithm_version="v1",
                        config_hash="test",
                    )
                )
        self.known |= {each["id"]: each for each in names}
        self.named[compress(values)] = tuple(each["id"] for each in names)
        self.ids.append(file_id)
        self.revisions.append(revision_id)
        return file_id

    def switch(self, provider: str, enabled: bool) -> None:
        ok(self.client.put(f"{API}/providers/{provider}", json={"enabled": enabled}))

    def worker(self) -> Worker:
        return Worker(
            self.catalogue.settings,
            "metadata",
            engine=self.catalogue.engine,
            provider=self.mb.provider(),
            sound_provider=adapter(self.ac),
        )

    def work(self, worker: Worker | None = None) -> None:
        work(self.catalogue, self.mb, worker or self.worker())

    def look_up(self, body: dict[str, Any] = EVERYTHING) -> str:
        job_id = start(self.client, body)
        self.work()
        assert job(self.catalogue, job_id).state == "succeeded"
        return job_id

    def by_hand(self, file_id: uuid.UUID) -> dict[str, Any]:
        ok(self.client.post(f"{API}/files/{file_id}/searches", json={"sound": True}), 202)
        self.work()
        return dict(detail(self.client, file_id)["search"])

    def sound(self) -> dict[str, Any]:
        return dict(ok(self.client.get(f"{API}/summary"))["sound"])

    def detail(self, file_id: uuid.UUID) -> dict[str, Any]:
        return detail(self.client, file_id)

    def kept(self) -> int:
        with self.catalogue.factory() as session:
            query = select(func.count()).where(ProviderCache.provider == "acoustid")
            return session.scalar(query) or 0


@pytest.fixture
def library(keyed: Catalogue) -> Iterator[Library]:
    with serve() as mb, serve() as ac, signed_in(keyed) as client:
        made = Library(keyed, client, mb, ac)
        made.switch("musicbrainz", True)
        made.switch("acoustid", True)
        yield made


def test_sound_alone_never_settles_a_match_and_no_bulk_step_takes_one(library: Library) -> None:
    right = {name: recording(name, "Solo") for name in ("untagged", "wrong", "right")}
    longer = recording("long", "Solo", 300)
    ids = {
        "untagged": library.add(None, None, names=(right["untagged"],)),
        "wrong title": library.add("Solo", "Nonsense", names=(right["wrong"],)),
        "other length": library.add("Solo", "long", names=(longer,)),
        "tags agree": library.add("SOLO", "right", names=(right["right"],)),
        "unknown": library.add(None, None),
    }

    library.look_up()

    results = {name: library.detail(file_id) for name, file_id in ids.items()}
    assert {
        name: (
            result["state"],
            result["reason"],
            result["sound"],
            [(c["source"], c["verdict"], c["heard"]) for c in result["candidates"]],
        )
        for name, result in results.items()
    } == {
        "untagged": ("ambiguous", "not_certain", "heard", [("sound", "possible", True)]),
        "wrong title": ("ambiguous", "not_certain", "heard", [("sound", "possible", True)]),
        "other length": ("unmatched", "all_differ", "heard", [("sound", "different", True)]),
        "tags agree": ("matched", "one_match", "heard", [("sound", "holds_up", True)]),
        "unknown": ("unmatched", "nothing_found", "nothing", []),
    }

    taken = {str(ids["tags agree"])}
    preview = ok(library.client.post(f"{API}/accept-previews", json={"kind": "match"}), 201)
    items = ok(library.client.get(f"{API}/accept-previews/{preview['id']}/items"))["items"]
    assert {item["file_id"] for item in items} == taken
    match_rule(library.client, respell=["artist"])
    library.catalogue.run()  # a rule's answers are written by the run that follows it
    accepted = {
        name for name, file_id in ids.items() if library.detail(file_id)["answers"]["match"]
    }
    assert accepted == {"tags agree"}


def test_rejecting_beside_a_match_found_by_sound_leaves_it_matched(library: Library) -> None:
    """The SQL that judges again must not call a sound candidate a conflict (ADR-0088)."""
    fits, other = recording("Song", "Solo"), recording("Elsewhere", "Solo")
    file_id = library.add(names=(fits, other))
    library.look_up()
    assert library.detail(file_id)["state"] == "matched"

    body = {
        "answer": "reject",
        "recording_id": other["id"],
        "revision_id": str(library.revisions[0]),
    }
    ok(library.client.post(f"{API}/files/{file_id}/answers", json=body))

    assert library.detail(file_id)["state"] == "matched"
    assert counts(library.client)["matched"] == 1


def test_recordings_already_held_are_marked_and_not_asked_for_again(library: Library) -> None:
    twins = (recording("Song", "Solo", 200), recording("Song", "Solo", 201))
    library.searched = list(twins)
    file_id = library.add(names=(twins[1],))

    library.look_up()

    result = library.detail(file_id)
    assert (result["reason"], result["sound"]) == ("several_matches", "heard")
    marked = {c["recording_id"] for c in result["candidates"] if c["heard"]}
    assert marked == {twins[1]["id"]}
    assert not [r for r in library.mb.requests if r.target.startswith("/ws/2/recording/")]


@pytest.mark.parametrize("why", ["text settled it", "switched off", "never analysed", "no keys"])
def test_nothing_is_sent_to_acoustid(library: Library, why: str) -> None:
    song = recording("Song", "Solo")
    library.searched = [song] if why == "text settled it" else []
    file_id = library.add(names=(song,), analysed=why != "never analysed")
    worker = library.worker()
    if why == "switched off":
        library.switch("acoustid", False)
    if why == "no keys":
        settings = library.catalogue.settings.model_copy(update={"acoustid_app_key": None})
        worker = Worker(
            settings, "metadata", engine=library.catalogue.engine, provider=library.mb.provider()
        )
    preview = ok(library.client.post(f"{API}/lookups/preview", json=EVERYTHING))

    start(library.client)
    library.work(worker)

    assert not library.ac.requests
    result = library.detail(file_id)
    assert result["sound"] == ("no_fingerprint" if why == "never analysed" else None)
    if why == "never analysed":
        assert preview["sound"] == {"unanalysed": 1}
        refused = library.client.post(f"{API}/files/{file_id}/searches", json={"sound": True})
        assert (refused.status_code, refused.json()["code"]) == (409, "no_fingerprint")


def test_without_keys_the_page_says_so_and_it_cannot_be_turned_on(catalogue: Catalogue) -> None:
    with signed_in(catalogue) as client:
        sound = ok(client.get(f"{API}/summary"))["sound"]
        on = client.put(f"{API}/providers/acoustid", json={"enabled": True})
        off = client.put(f"{API}/providers/acoustid", json={"enabled": False})

    assert (sound["configured"], len(sound["missing"])) == (False, 2)
    assert (on.status_code, on.json()["code"]) == (409, "sound_not_set_up")
    assert off.status_code == 200


@pytest.mark.parametrize(
    ("code", "status", "because"),
    [(4, 400, "application_key"), (6, 400, "user_key"), (21, 400, "user_key"), (12, 403, "access")],
)
def test_a_refused_key_is_asked_once_shown_and_never_taken_for_no_match(
    library: Library,
    code: int,
    status: int,
    because: str,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG)
    ids = [library.add(None, None), library.add(None, None), library.add("Solo", "Song")]
    library.searched = [recording("Song", "Solo")]
    library.ac.answer = lambda _request: error(code, status)

    job_id = library.look_up()

    # The third is settled by text, so MusicBrainz went on being asked and saved.
    assert [library.detail(f)["sound"] for f in ids] == ["refused", "refused", None]
    assert library.detail(ids[2])["state"] == "matched"
    assert (len(library.ac.requests), library.kept()) == (1, 0)
    assert library.sound()["refused"]["because"] == because

    # By hand ignores the pause, and says why it failed.
    search = library.by_hand(ids[0])
    assert (search["status"], search["reason"]) == ("failed", "sound_refused")
    assert len(library.ac.requests) == 2

    shown = json.dumps([library.sound(), [library.detail(f) for f in ids]])
    stored = job(library.catalogue, job_id)
    output = capsys.readouterr()
    everything = shown + output.out + output.err + caplog.text + repr(vars(stored))
    # Neither a key nor AcoustID's own message, which the stub fills with one.
    assert "S3CRET" not in everything and "echo of" not in everything

    library.ac.answer = lambda _request: heard()
    assert library.by_hand(ids[0])["reason"] == "sound_nothing"
    assert library.sound()["refused"] is None


@pytest.mark.parametrize(
    ("answer", "sounds", "requests"),
    [
        (error(3, 400), ["unavailable", *["unusable"] * 5], 5),
        (error(5, 500), ["unavailable"] * 6, 5),
        (error(14, 429), ["unavailable"] * 6, 1),
    ],
    ids=["five unusable in a row", "failing", "busy beyond its budget"],
)
def test_a_failing_acoustid_is_recorded_on_the_tracks_and_never_fails_the_lookup(
    library: Library,
    monkeypatch: pytest.MonkeyPatch,
    answer: Answer,
    sounds: list[str],
    requests: int,
) -> None:
    monkeypatch.setattr(acoustid, "BUSY_BUDGET_SECONDS", 0.0)
    ids = [library.add(None, None) for _ in range(6)]
    library.ac.answer = lambda _request: answer

    library.look_up()

    assert sorted(library.detail(f)["sound"] for f in ids) == sounds
    assert (len(library.ac.requests), library.kept()) == (requests, 0)


def test_too_many_requests_is_waited_out(library: Library) -> None:
    file_id = library.add(None, None)
    replies = iter([error(14, 429), heard()])
    library.ac.answer = lambda _request: next(replies)

    library.look_up()

    assert library.detail(file_id)["sound"] == "nothing"
    assert len(library.ac.requests) == 2


def test_requests_stay_under_three_a_second(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()  # the real interval: this is the promise made to AcoustID
    for _ in range(4):
        library.add(None, None)

    library.look_up()

    arrived = [request.at for request in library.ac.requests]
    assert len(arrived) == 4
    assert min(later - earlier for earlier, later in pairwise(arrived)) > 1 / 3


def test_turning_it_off_during_a_lookup_sends_nothing_more(library: Library) -> None:
    ids = [library.add(None, None) for _ in range(3)]

    def off(_request: Request) -> Answer:
        with library.catalogue.factory.begin() as session:
            session.execute(
                text("UPDATE provider_consent SET enabled = false WHERE provider = 'acoustid'")
            )
        return heard()

    library.ac.answer = off

    library.look_up()

    assert len(library.ac.requests) == 1
    assert sorted(str(library.detail(f)["sound"]) for f in ids) == ["None", "None", "nothing"]


def test_a_shutdown_during_the_sound_step_resumes_where_it_stopped(library: Library) -> None:
    ids = [library.add(None, None) for _ in range(3)]
    job_id = start(library.client)
    first = library.worker()

    def shut_down(_request: Request) -> Answer:
        first.shutting_down = True
        time.sleep(0.05)
        return heard()

    library.ac.answer = shut_down
    library.work(first)
    assert job(library.catalogue, job_id).state == "queued"
    assert waiting(library.catalogue) == 2

    library.ac.answer = lambda _request: heard()
    library.work()

    assert job(library.catalogue, job_id).state == "succeeded"
    assert [library.detail(f)["sound"] for f in ids] == ["nothing"] * 3
    assert len(library.ac.requests) == 3


def test_a_paused_run_still_uses_answers_it_already_holds(library: Library) -> None:
    songs = [recording(f"r{i}", "Solo") for i in range(3)]
    ids = [library.add(None, None, names=(song,)) for song in songs]
    library.look_up()
    first = min(ids)  # asked first, so its answer is the one forgotten
    named = (songs[ids.index(first)]["id"],)
    sent = next(key for key, value in library.named.items() if value == named)
    held = gating._key(adapter(library.ac).fingerprint_request(sent, 200))
    with library.catalogue.factory.begin() as session:
        session.execute(text("DELETE FROM provider_cache WHERE request = :r"), {"r": held})
    library.ac.answer = lambda _request: error(21, 400)
    library.ac.requests.clear()

    library.look_up({"scope": "state", "state": "ambiguous"})

    assert len(library.ac.requests) == 1
    assert [library.detail(f)["sound"] for f in ids] == [
        "refused" if f == first else "heard" for f in ids
    ]
    assert all(library.detail(f)["candidates"] for f in ids if f != first)


def test_a_rejected_match_settles_nothing_so_the_track_is_asked_by_sound(
    library: Library,
) -> None:
    wrong, right = recording("Song", "Solo"), recording("Other", "Solo")
    library.searched = [wrong]
    file_id = library.add(names=(wrong, right))
    library.look_up()
    assert not library.ac.requests
    body = {
        "answer": "reject",
        "recording_id": wrong["id"],
        "revision_id": str(library.revisions[0]),
    }
    ok(library.client.post(f"{API}/files/{file_id}/answers", json=body))

    library.look_up({"scope": "state", "state": "unmatched"})

    result = library.detail(file_id)
    assert (result["state"], result["reason"], result["sound"]) == (
        "ambiguous",
        "not_certain",
        "heard",
    )
    offered = {c["recording_id"] for c in result["candidates"] if not c["rejected"]}
    assert offered == {right["id"]}
    assert result["file"]["best"]["title"] == "Other"


def test_a_search_by_sound_is_answered_during_a_lookup_and_judged_like_any_other(
    library: Library,
) -> None:
    song = recording("Real", "Solo")
    asked_for = library.add(None, None, names=(song,))
    for _ in range(2):
        library.add(None, None)
    library.look_up()
    library.ac.requests.clear()

    def queue_one(_request: Request) -> Answer:
        library.ac.answer = library._acoustid
        ok(library.client.post(f"{API}/files/{asked_for}/searches", json={"sound": True}), 202)
        return error(21, 400)

    # A refusal during the run, then the owner's own request: neither ends it.
    with library.catalogue.factory.begin() as session:
        session.execute(text("DELETE FROM provider_cache"))
    library.ac.answer = queue_one
    library.look_up({"scope": "state", "state": "ambiguous"})

    search = library.detail(asked_for)["search"]
    assert (search["kind"], search["status"]) == ("sound", "done")
    (candidate,) = search["candidates"]
    assert (candidate["source"], candidate["heard"], candidate["verdict"]) == (
        "manual",
        True,
        "possible",
    )


def test_downgrading_drops_what_rests_on_sound_and_upgrading_returns(
    library: Library, test_database_url: str
) -> None:
    song = recording("Song", "Solo")
    library.searched = [recording("Text", "Solo")]
    by_text = library.add("SOLO", "Text")
    by_sound = library.add("SOLO", names=(song,))
    library.look_up()
    match_rule(library.client, respell=["artist"])
    library.catalogue.run()  # a rule's answers are written by the run that follows it
    library.by_hand(by_sound)
    assert all(library.detail(f)["answers"]["match"] for f in (by_text, by_sound))
    config = alembic_config(test_database_url)

    def files(table: str) -> set[uuid.UUID]:
        with library.catalogue.engine.connect() as connection:
            query = f"SELECT file_id FROM {table}"  # noqa: S608
            return set(connection.execute(text(query)).scalars())

    alembic_command.downgrade(config, "0018")
    left = {
        table: files(table)
        for table in ("metadata_result", "metadata_rule_answer", "metadata_manual_search")
    }
    alembic_command.upgrade(config, "head")

    assert left == {
        "metadata_result": {by_text},
        "metadata_rule_answer": {by_text},
        "metadata_manual_search": set(),
    }
