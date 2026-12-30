"""WORK-079: measuring tempo and key through the API, the worker and a simulation.

Generated sound, a read-only music folder and a stand-in for the key program; the
method itself is in ``test_tempo_key``.
"""

# mypy: disable-error-code="no-untyped-call"

from __future__ import annotations

import hashlib
import shutil
import stat
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from alembic import command as alembic_command
from mutagen.id3 import ID3, TBPM, TIT2, TKEY
from sqlalchemy import func, select, text, update

from tests.audio_synth import beats, chords, write
from tests.test_batches import assemble, confirm
from tests.test_planning_decisions import signed_in
from tests.test_projected_state import get, post
from trackledger.analysis.capabilities import clear_capability_cache
from trackledger.catalogue.scanner import Scanner
from trackledger.jobs import queue
from trackledger.jobs.worker import Worker
from trackledger.measurement import job as measurement
from trackledger.measurement.tempo_key import METHODS
from trackledger.persistence.catalogue import File, FileRevision, Library, ScanMode
from trackledger.persistence.measurement import AudioAnalysis
from trackledger.persistence.models import Job, JobEvent
from trackledger.persistence.planning import Action
from trackledger.persistence.schema import alembic_config
from trackledger.planning.answers import Answers
from trackledger.planning.measured import measured_proposals

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

#: Answers as told by the file beside it, and ``Am`` if told nothing.
_PROGRAM = """#!/bin/sh
[ "$1" = -h ] && exit 0
cat >/dev/null
[ -f "$0.do" ] && . "$0.do" && exit 0
echo Am
"""


class Audio:
    def __init__(self, catalogue: Catalogue, music: Path, program: Path) -> None:
        self.catalogue = catalogue
        self.music = music
        self.program = program
        self.client: TestClient

    def scan(self) -> None:
        with self.catalogue.factory.begin() as session:
            session.execute(update(Library).values(root_path=str(self.music)))
        Scanner(self.catalogue.factory, assets_dir=self.music.parent / "assets").scan(
            self.catalogue.library_id, mode=ScanMode.FULL
        )

    def program_does(self, script: str) -> None:
        Path(f"{self.program}.do").write_text(script)

    def worker(self) -> Worker:
        return Worker(self.catalogue.settings, "analysis", engine=self.catalogue.engine)

    def start(self, what: str = "missing", *, retry_failed: bool = False) -> str:
        body = {"what": what, "retry_failed": retry_failed}
        return str(post(self.client, "/audio/measurements", body, status=202)["job_id"])

    def measure(self, what: str = "missing", **kwargs: bool) -> dict[str, Any]:
        job_id = self.start(what, **kwargs)
        assert self.worker()._run_one()
        found = get(self.client, f"/jobs/{job_id}")
        assert found["state"] == "succeeded", found["error"]
        return dict(next(e["detail"] for e in found["events"] if e["event"] == "succeeded"))

    def summary(self) -> dict[str, Any]:
        return get(self.client, "/audio/summary")

    def tracks(self, **params: Any) -> dict[str, dict[str, Any]]:
        found = get(self.client, "/audio/tracks", **params)
        assert found["total"] == len(found["files"])
        return {f["relative_path"]: f for f in found["files"]}

    def file_id(self, path: str) -> uuid.UUID:
        with self.catalogue.factory() as session:
            found: uuid.UUID = session.execute(
                select(File.id).where(File.relative_path == path)
            ).scalar_one()
        return found

    def proposals(self, **params: Any) -> dict[tuple[str, str], dict[str, Any]]:
        rows = get(self.client, "/actions", page_size=100, **params)["actions"]
        return {(r["target"]["path"], r["facet"]): r for r in rows}

    def rows(self) -> int:
        with self.catalogue.factory() as session:
            return session.scalar(select(func.count()).select_from(AudioAnalysis)) or 0


@pytest.fixture
def audio(catalogue: Catalogue, tmp_path: Path) -> Iterator[Audio]:
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg unavailable")
    music, program = tmp_path / "music", tmp_path / "keyfinder"
    music.mkdir()
    program.write_text(_PROGRAM)
    program.chmod(0o700)
    catalogue.settings = catalogue.settings.model_copy(
        update={"music_dir": music, "keyfinder_path": str(program)}
    )
    clear_capability_cache()
    made = Audio(catalogue, music, program)
    with signed_in(catalogue) as client:
        made.client = client
        yield made
    for path in [music, *music.rglob("*")]:
        path.chmod(path.stat().st_mode | stat.S_IWUSR)


def _sound(bpm: float = 128, seconds: float = 32) -> Any:
    notes = chords(21, seconds)
    return beats(bpm, seconds)[: len(notes)] + 0.35 * notes


def _tag(path: Path, *frames: Any) -> None:
    tags = ID3()
    for frame in frames:
        tags.add(frame)
    tags.save(path)


def _snapshot(music: Path) -> dict[str, tuple[str, int]]:
    return {
        str(p.relative_to(music)): (
            hashlib.sha256(p.read_bytes()).hexdigest(),
            p.stat().st_mtime_ns,
        )
        for p in sorted(music.rglob("*"))
        if p.is_file()
    }


def test_measuring_fills_only_blanks_and_every_count_opens_its_list(
    audio: Audio, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = audio.music
    write(music / "a.mp3", _sound())
    shutil.copy(music / "a.mp3", music / "copy.mp3")
    _tag(music / "copy.mp3", TIT2(encoding=3, text="Another title"))
    write(music / "slow.m4a", _sound(87.5))
    write(music / "short.flac", _sound(seconds=10))
    write(music / "long.flac", _sound(seconds=31))
    write(music / "tagged.mp3", _sound(127))
    _tag(music / "tagged.mp3", TBPM(encoding=3, text="64"), TKEY(encoding=3, text="8A"))
    write(music / "typed.flac", _sound(126))
    audio.scan()
    with audio.catalogue.factory.begin() as session:
        session.execute(
            update(FileRevision)
            .where(FileRevision.file_id == audio.file_id("long.flac"))
            .values(duration_seconds=1300)
        )
    typed = audio.file_id("typed.flac")
    revision = get(audio.client, f"/metadata/files/{typed}")["revision_id"]

    def answer(kind: str, **body: Any) -> dict[str, Any]:
        return post(
            audio.client,
            f"/metadata/files/{typed}/answers",
            {"answer": kind, "revision_id": revision, **body},
        )

    answer("value", field="bpm", value="99")
    answer("lock", field="musical_key")
    for path in [*music.rglob("*"), music]:
        path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    before = _snapshot(music)

    start = audio.summary()
    assert (start["counts"]["not_measured"], start["to_measure"], start["seconds"]) == (5, 5, None)
    assert start["tagged"]["tracks"] == 1 and start["tagged"]["compared"] == 0
    found = audio.measure()
    # slow.m4a is counted twice: its tempo is to check and its key is clear.
    assert found == {"clear": 3, "check": 1, "unknown": 2, "failed": 0}
    activity = get(audio.client, "/job-activity", pane="history")["jobs"][0]
    assert activity["result"] == "Clear 3 · To check 1 · Could not tell 2"

    summary = audio.summary()
    assert summary["to_measure"] == 0 and summary["job"] is None
    for state, count in summary["counts"].items():
        assert len(audio.tracks(state=state)) == count, state
    tracks = audio.tracks()
    assert sorted(tracks) == ["a.mp3", "copy.mp3", "long.flac", "short.flac", "slow.m4a"]
    assert float(tracks["a.mp3"]["tempo"]["value"]) == pytest.approx(128, abs=0.05)
    assert tracks["a.mp3"]["tempo"]["half"] == "64"
    assert (tracks["a.mp3"]["key"]["value"], tracks["a.mp3"]["key"]["related"]) == ("Am", "C")
    assert tracks["a.mp3"]["key"]["from"] == 0 and tracks["a.mp3"]["key"]["seconds"] == 32
    assert tracks["short.flac"]["key"]["reason_text"] == "Shorter than 30 seconds."
    assert tracks["long.flac"]["tempo"]["reason"] == "too_long"
    # The second copy of the same audio was not decoded again.
    with audio.catalogue.factory() as session:
        timed = session.scalars(
            select(AudioAnalysis.took_ms)
            .join(File, File.current_revision_id == AudioAnalysis.revision_id)
            .where(File.relative_path.in_(("a.mp3", "copy.mp3")))
        ).all()
    assert sorted(t is None for t in timed) == [False, False, True, True]
    post(audio.client, "/audio/measurements", {"what": "missing"}, status=409)

    audio.catalogue.run()
    made = audio.proposals()
    measured = {
        key: row["evidence_class"]
        for key, row in made.items()
        if row["evidence_class"].startswith("measured")
    }
    assert measured == {
        ("a.mp3", "bpm"): "measured",
        ("a.mp3", "musical_key"): "measured",
        ("copy.mp3", "bpm"): "measured",
        ("copy.mp3", "musical_key"): "measured",
        # 87.5 cannot go in an M4A file, so only its key is offered.
        ("slow.m4a", "musical_key"): "measured",
    }
    assert audio.catalogue.run().counters["proposals_created"] == 0

    # A value to check is approved by itself, never in bulk.
    with audio.catalogue.factory.begin() as session:
        session.execute(
            update(AudioAnalysis)
            .where(AudioAnalysis.measure == "tempo", AudioAnalysis.value.like("128.%"))
            .values(level="check")
        )
    audio.catalogue.run()
    workspace = get(audio.client, "/workspace")
    figures = {f["key"]: f for s in workspace["states"] for f in s["figures"]}
    assert figures["to_check"]["count"] == len(audio.proposals(stage="to_check")) == 2
    preview = post(
        audio.client,
        "/actions/decisions/previews",
        {
            "verb": "approve",
            "type": "set_tag_fields",
            "evidence_classes": ["measured_check"],
        },
        status=201,
    )
    assert (preview["matched"], preview["eligible"]) == (2, 0)
    for key in (("a.mp3", "bpm"), ("a.mp3", "musical_key")):
        post(
            audio.client,
            f"/actions/{audio.proposals()[key]['id']}/decision",
            {"verdict": "approved"},
        )

    # The overview figure is the list it opens, in all three states of the catalogue.
    overview = get(audio.client, "/catalogue/overview")["metrics"]
    projection = get(audio.client, "/catalogue/projection")["metrics"]
    shown = next(m for m in overview if m["key"] == "missing_bpm_key")
    laid = next(m for m in projection if m["key"] == "missing_bpm_key")
    for view in ("observed", "approved", "all_proposed"):
        listed = get(audio.client, "/catalogue/files", issue="missing_bpm_key", view=view)
        assert listed["total"] == laid[view], view
    assert (shown["count"], shown["filter"]) == (laid["observed"], "missing_bpm_key")
    assert laid["approved"] == laid["observed"] - 1

    # Typing half takes the measured proposal away, and undoing brings it back.
    a = audio.file_id("a.mp3")
    detail = get(audio.client, f"/metadata/files/{a}")
    assert detail["measured"]["tempo"]["half"] == "64"
    typed_a = post(
        audio.client,
        f"/metadata/files/{a}/answers",
        {"answer": "value", "field": "bpm", "value": "64", "revision_id": detail["revision_id"]},
    )
    audio.catalogue.run()
    assert audio.proposals()[("a.mp3", "bpm")]["evidence_class"] == "owner_typed"
    given = typed_a["answers"]["fields"]["bpm"]["id"]
    post(audio.client, f"/metadata/files/{a}/answers/{given}/undo")
    audio.catalogue.run()
    assert audio.proposals()[("a.mp3", "bpm")]["evidence_class"] == "measured_check"

    # A new method: old readings read as not measured, and the same value and level
    # found again end no approval.
    approved = {k: r["id"] for k, r in audio.proposals(decision="approved").items()}
    assert ("a.mp3", "musical_key") in approved
    monkeypatch.setitem(METHODS, "key", ("tl-key", "2"))
    assert audio.tracks()["a.mp3"]["key"]["state"] == "not_measured"
    audio.measure()
    audio.catalogue.run()
    assert {k: r["id"] for k, r in audio.proposals(decision="approved").items()} == approved

    # The owner's own tags, compared and never proposed against.
    audio.measure("tagged")
    tagged = audio.summary()["tagged"]
    assert (tagged["tracks"], tagged["compared"]) == (1, 1)
    assert tagged["tempo"]["half_or_double"] == 1 and tagged["key"]["same"] == 1
    assert "tagged.mp3" not in {path for path, _facet in audio.proposals()}
    assert _snapshot(music) == before

    # Going back removes the readings and their proposals, approved and batched ones too.
    assert confirm(audio.client, assemble(audio.client)).status_code == 200
    config = alembic_config(audio.catalogue.settings.sqlalchemy_url.get_secret_value())
    alembic_command.downgrade(config, "0022")
    with audio.catalogue.factory() as session:
        left = session.execute(
            text("SELECT count(*) FROM action WHERE evidence_class LIKE 'measured%'")
        ).scalar_one()
        assert left == 0
        assert session.execute(text("SELECT count(*) FROM batch")).scalar_one() == 0
    alembic_command.upgrade(config, "head")


def test_other_work_stops_and_shutdowns_lose_no_finished_track(
    audio: Audio, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(3):
        write(audio.music / f"{number}.flac", _sound(120 + number))
    audio.scan()
    real = measurement._track
    done: list[uuid.UUID] = []
    during: list[Any] = []

    def track(run: Any, file_id: uuid.UUID, *args: Any) -> None:
        real(run, file_id, *args)
        done.append(file_id)
        if during:
            during.pop(0)()

    monkeypatch.setattr(measurement, "_track", track)

    def queue_a_job() -> None:
        with audio.catalogue.factory.begin() as session:
            queue.enqueue(session, kind="synthetic_noop", pool="analysis", payload={"steps": 1})

    # Queued in the middle of a run: it goes next, and no attempt is spent.
    during.append(queue_a_job)
    job_id = audio.start()
    worker = audio.worker()
    assert worker._run_one()
    waiting = get(audio.client, f"/jobs/{job_id}")
    assert (waiting["state"], len(done)) == ("queued", 1)
    running = audio.summary()["job"]
    assert (running["stage"], running["current"]) == ("Waiting for other work", 1)
    post(audio.client, "/audio/measurements", {"what": "missing"}, status=409)
    assert worker._run_one()
    assert get(audio.client, f"/jobs/{job_id}")["state"] == "queued"

    # A shutdown puts it back with what it has done.
    during.append(worker.request_shutdown)
    assert worker._run_one()
    assert (get(audio.client, f"/jobs/{job_id}")["state"], len(done)) == ("queued", 2)
    with audio.catalogue.factory() as session:
        assert session.get_one(Job, uuid.UUID(job_id)).attempts == 0

    assert audio.worker()._run_one()
    assert get(audio.client, f"/jobs/{job_id}")["state"] == "succeeded"
    assert len(done) == len(set(done)) == 3 and audio.rows() == 6

    # Cancelling keeps what was done.
    write(audio.music / "3.flac", _sound(124))
    write(audio.music / "4.flac", _sound(125))
    audio.scan()
    cancelled = audio.start()

    def stop() -> None:
        with audio.catalogue.factory.begin() as session:
            queue.cancel(session, uuid.UUID(cancelled))

    during.append(stop)
    assert audio.worker()._run_one()
    assert get(audio.client, f"/jobs/{cancelled}")["state"] == "cancelled"
    assert audio.rows() == 8
    with audio.catalogue.factory() as session:
        events = session.scalars(
            select(JobEvent.detail).where(JobEvent.job_id == uuid.UUID(job_id))
        )
        assert [d["reason"] for d in events if d and "reason" in d] == ["gave_way", "interrupted"]


@pytest.mark.parametrize(
    ("script", "reason"),
    [
        ("exit 1", "key_program_failed"),
        ("echo H sharp", "key_program_failed"),
        ("exec sleep 20", "timed_out"),
    ],
)
def test_a_key_program_that_misbehaves_fails_key_alone_until_asked_again(
    audio: Audio, script: str, reason: str
) -> None:
    write(audio.music / "a.flac", _sound())
    audio.scan()
    audio.catalogue.settings = audio.catalogue.settings.model_copy(
        update={"analysis_subprocess_timeout_seconds": 2.0}
    )
    audio.program_does(script)
    assert audio.measure()["failed"] == 1
    track = audio.tracks()["a.flac"]
    assert (track["tempo"]["state"], track["key"]["reason"]) == ("clear", reason)
    post(audio.client, "/audio/measurements", {"what": "missing"}, status=409)
    audio.program_does("echo Gbm")
    audio.measure(retry_failed=True)
    assert audio.tracks()["a.flac"]["key"]["value"] == "F#m"


def test_without_a_program_and_with_a_file_that_changes(
    audio: Audio, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    write(audio.music / "a.flac", _sound())
    audio.scan()
    settings = audio.catalogue.settings
    missing = settings.model_copy(update={"keyfinder_path": str(tmp_path / "none")})
    decode = measurement._decode

    def replaced(*args: Any) -> bytes:
        raw = decode(*args)
        write(audio.music / "a.flac", _sound(100))
        return raw

    monkeypatch.setattr(measurement, "_decode", replaced)
    audio.measure()
    assert audio.rows() == 0, "nothing is saved for audio that has gone"
    monkeypatch.undo()
    audio.scan()

    audio.catalogue.settings = missing
    with signed_in(audio.catalogue) as audio.client:
        assert not audio.summary()["programs"]["key"]["available"]
        audio.measure()
        track = audio.tracks()["a.flac"]
        assert (track["tempo"]["state"], track["key"]["state"]) == ("clear", "unavailable")
    # Installed later: what was unavailable is measured without being asked for by name.
    audio.catalogue.settings = settings
    with signed_in(audio.catalogue) as audio.client:
        assert audio.summary()["to_measure"] == 1
        audio.measure()
        assert audio.tracks()["a.flac"]["key"]["state"] == "clear"

    audio.catalogue.settings = settings.model_copy(update={"ffmpeg_path": str(tmp_path / "none")})
    with signed_in(audio.catalogue) as audio.client:
        refused = post(audio.client, "/audio/measurements", {"what": "missing"}, status=409)
        assert refused["code"] == "no_decoder"
        assert not audio.summary()["programs"]["tempo"]["available"]
        assert get(audio.client, "/catalogue/overview")
    with audio.catalogue.factory() as session:
        assert session.scalar(select(func.count()).select_from(Action)) == 0


@pytest.mark.parametrize(
    ("tag", "typed", "locked", "elsewhere", "declined", "proposed"),
    [
        (None, False, False, False, False, True),
        ("120", False, False, False, False, False),
        (None, True, False, False, False, False),
        (None, False, True, False, False, False),
        (None, False, False, True, False, False),
        (None, False, False, False, True, False),
    ],
    ids=["blank", "tagged", "typed", "locked", "from a copy or match", "declined"],
)
def test_every_other_source_comes_before_a_measurement(
    tag: str | None, typed: bool, locked: bool, elsewhere: bool, declined: bool, proposed: bool
) -> None:
    ident = uuid.uuid4()
    answers = Answers(
        file_id=ident,
        revision_id=ident,
        relative_path="a.mp3",
        tags={"bpm": tag},
        typed={"bpm": "90"} if typed else {},
        locked=frozenset({"bpm"} if locked else ()),
        match=None,
    )
    row = AudioAnalysis(
        measure="tempo", value="120.00", level="clear", algorithm="a", version="1", detail={}
    )
    other: Any = SimpleNamespace(changes=[{"field": "bpm"}])
    found, _held = measured_proposals(
        answers,
        [other] if elsewhere else [],
        {"tempo": row},
        library_id=ident,
        policy_id=ident,
        fields=["bpm"],
        declined={("bpm", "120")} if declined else (),
    )
    assert bool(found) is proposed
