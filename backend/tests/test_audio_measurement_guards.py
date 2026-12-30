"""WORK-079: guards on measuring and on measured proposals that no other test fails without."""

# mypy: disable-error-code="no-untyped-call"

from __future__ import annotations

import shutil
import time
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select

from tests.audio_synth import write
from tests.test_audio_measurement import Audio, _sound, audio
from tests.test_projected_state import get, post
from trackledger.jobs import queue
from trackledger.measurement import job as measurement
from trackledger.measurement.tempo_key import METHODS
from trackledger.persistence.catalogue import File

__all__ = ["audio"]

pytestmark = pytest.mark.integration


def _enqueue(audio: Audio, kind: str) -> None:
    with audio.catalogue.factory.begin() as session:
        queue.enqueue(session, kind=kind, pool="analysis", payload={"steps": 1})


def test_a_removal_keeps_measured_values_from_a_file_until_it_is_rejected(audio: Audio) -> None:
    write(audio.music / "a.flac", _sound())
    shutil.copy(audio.music / "a.flac", audio.music / "b.flac")
    audio.scan()
    audio.measure()
    with audio.catalogue.factory() as session:
        members = [
            (row.id, row.current_revision_id)
            for row in session.execute(select(File.id, File.current_revision_id))
        ]
    audio.catalogue.group(*members)
    audio.catalogue.run()
    made = audio.proposals()
    (removal,) = [r for r in made.values() if r["type"] == "quarantine_file"]
    going = removal["target"]["path"]
    assert {facet for path, facet in made if path == going} == {"state"}
    assert going not in audio.tracks()

    post(audio.client, f"/actions/{removal['id']}/decision", {"verdict": "rejected"})
    audio.catalogue.run()
    assert {(going, "bpm"), (going, "musical_key")} <= set(audio.proposals())
    assert going in audio.tracks()


def test_an_old_method_is_not_proposed_and_new_readings_ask_for_a_simulation(audio: Audio) -> None:
    write(audio.music / "a.flac", _sound())
    audio.scan()
    audio.catalogue.run()
    audio.measure()
    assert "measurements" in get(audio.client, "/actions/summary")["inputs_changed"]
    audio.catalogue.run()
    assert "measurements" not in get(audio.client, "/actions/summary")["inputs_changed"]

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(METHODS, "tempo", ("tl-tempo", "2"))
        audio.catalogue.run()
        assert set(audio.proposals()) == {("a.flac", "musical_key")}


def test_a_retry_that_gives_way_does_not_try_a_track_twice(
    audio: Audio, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(2):
        write(audio.music / f"{number}.flac", _sound(120 + number))
    audio.scan()
    audio.program_does("exit 1")
    audio.measure()
    real = measurement._track
    tried: list[uuid.UUID] = []

    def track(run: Any, file_id: uuid.UUID, *args: Any) -> None:
        real(run, file_id, *args)
        tried.append(file_id)
        if len(tried) == 1:
            _enqueue(audio, "synthetic_noop")

    monkeypatch.setattr(measurement, "_track", track)
    audio.start(retry_failed=True)
    worker = audio.worker()
    for _ in range(5):
        worker._run_one()
    assert len(tried) == len(set(tried)) == 2


def test_only_due_work_of_another_kind_makes_measuring_give_way(audio: Audio) -> None:
    write(audio.music / "a.flac", _sound())
    audio.scan()
    audio.start()
    with audio.catalogue.factory.begin() as session:
        claimed = queue.claim(session, pool="analysis", worker_id=uuid.uuid4(), lease_seconds=60)
    assert claimed is not None
    _enqueue(audio, claimed.kind)
    with audio.catalogue.factory() as session:
        assert not queue.others_waiting(session, claimed)
    _enqueue(audio, "synthetic_noop")
    with audio.catalogue.factory() as session:
        assert queue.others_waiting(session, claimed)


def test_a_program_that_overruns_is_not_left_running() -> None:
    run: Any = SimpleNamespace(
        settings=SimpleNamespace(analysis_subprocess_timeout_seconds=0.5), tick=lambda: None
    )
    started = time.monotonic()
    with pytest.raises(measurement._FailedError, match="timed_out"):
        measurement._program(run, ["/bin/sleep", "30"])
    assert time.monotonic() - started < 10


def test_nothing_is_saved_for_audio_a_scan_replaced_while_it_was_measured(
    audio: Audio, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(audio.music / "a.flac", _sound())
    audio.scan()
    decode = measurement._decode

    def replaced(*args: Any) -> bytes:
        raw = decode(*args)
        write(audio.music / "a.flac", _sound(100))
        audio.scan()
        return raw

    monkeypatch.setattr(measurement, "_decode", replaced)
    audio.measure()
    assert audio.rows() == 0
