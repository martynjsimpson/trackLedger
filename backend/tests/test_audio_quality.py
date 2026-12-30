"""WORK-078: checking for signs of poor audio through the job, the worker and the API.

Generated sound and a read-only music folder; the method itself is in ``test_quality``.
"""

# mypy: disable-error-code="no-untyped-call"

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import numpy as np
import pytest
from alembic import command as alembic_command
from mutagen.flac import FLAC
from sqlalchemy import delete, func, select, update

from tests.quality_synth import music, noise, quantised, save, through
from tests.test_audio_measurement import Audio, _snapshot, audio
from tests.test_planning_decisions import signed_in
from tests.test_projected_state import get, post
from trackledger.analysis.keeper import recommend_keeper
from trackledger.analysis.review import candidates_for_group
from trackledger.api.planning_routes import inputs_changed
from trackledger.measurement import job as measurement
from trackledger.measurement import quality, states
from trackledger.persistence.analysis import (
    DuplicateEdge,
    EdgeClassification,
    EvidenceMechanism,
)
from trackledger.persistence.catalogue import File, FileRevision
from trackledger.persistence.measurement import AudioAnalysis
from trackledger.persistence.models import Job, JobKind
from trackledger.persistence.planning import SimulationRun
from trackledger.persistence.schema import alembic_config

if TYPE_CHECKING:
    from tests.planning_catalogue import Catalogue

__all__ = ["audio"]

pytestmark = pytest.mark.integration


def _noise(seconds: float, channels: int = 2, seed: int = 1) -> Any:
    n = int(44100 * seconds)
    return quantised(noise(np.random.default_rng(seed), n, channels) * 0.1)


def _rows(audio: Audio, *measures: str) -> dict[tuple[str, str], AudioAnalysis]:
    with audio.catalogue.factory() as session:
        return {
            (path, row.measure): row
            for path, row in session.execute(
                select(File.relative_path, AudioAnalysis)
                .join(AudioAnalysis, AudioAnalysis.revision_id == File.current_revision_id)
                .where(AudioAnalysis.measure.in_(measures or tuple(quality.METHODS)))
            )
        }


def _check_counts(audio: Audio) -> dict[str, Any]:
    """Every figure is the length of the list it opens, and the states make up the total."""
    found: dict[str, Any] = audio.summary()["quality"]
    for measure in states.FILTERED_QUALITY:
        counts = found[measure]
        offered = states.quality_states(measure)
        assert set(counts) == {*offered, "total"}
        assert sum(counts[s] for s in offered) == counts["total"], measure
        for state in offered:
            chosen = f"{measure}:{state}"
            listed = get(audio.client, "/catalogue/files", quality=chosen)
            assert listed["total"] == counts[state], chosen
            picked = post(audio.client, "/catalogue/selection", {"quality": chosen})
            assert picked["count"] == counts[state], chosen
    return found


def test_checking_reads_each_file_once_and_every_count_opens_its_list(
    audio: Audio, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = audio.music
    source = quantised(music(1))
    lossy, back = through("libmp3lame", "128k", source, 44100, tmp_path)
    save(folder / "made.flac", back)
    shutil.copy(lossy, folder / "lossy.mp3")
    clipped = _noise(32)
    clipped[::1000] = 0
    save(folder / "loud.flac", quantised(np.clip(clipped * 8, -1, 1)))
    save(folder / "six.flac", _noise(12, 6))
    save(folder / "nine.flac", _noise(9))
    # A header with nothing that decodes after it.
    broken = save(folder / "broken.flac", _noise(12, seed=2)).read_bytes()
    (folder / "broken.flac").write_bytes(broken[:8192] + bytes(2048))
    audio.scan()
    with audio.catalogue.factory.begin() as session:
        session.execute(
            update(FileRevision)
            .where(FileRevision.file_id == audio.file_id("broken.flac"))
            .values(duration_seconds=12)
        )
    for path in [*folder.rglob("*"), folder]:
        path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    before = _snapshot(folder)

    real = measurement._decode
    decoded: list[tuple[bool, bool, bytes]] = []
    mixed: set[int] = set()

    def decode(*args: Any) -> bytes:
        raw = real(*args)
        decoded.append((args[4], args[5] is not None, raw))
        if args[5] is not None:
            mixed.add(args[5].listener.channels)
        return raw

    monkeypatch.setattr(measurement, "_decode", decode)

    start = _check_counts(audio)
    total = start["clipping"]["total"]
    assert (start["to_check"], start["seconds"]) == (total, None)
    assert start["clipping"]["not_checked"] == total == 6
    # The lossy file is in no count of signs of a lossy source.
    assert start["transcode"]["total"] == 5

    # Tempo and key alone first: its samples are the same when the file is also checked.
    audio.measure()
    alone = {raw for slow, fine, raw in decoded if slow and not fine}
    with audio.catalogue.factory.begin() as session:
        session.execute(delete(AudioAnalysis))
    decoded.clear()
    result = audio.measure("all")
    together = {raw for slow, fine, raw in decoded if slow and fine}
    assert together and together <= alone
    # Six channels are mixed to two.
    assert mixed == {2}
    assert result["signs"] == 1 and result["failed"] >= 1
    assert get(audio.client, "/job-activity", pane="history")["jobs"][0]["result"] == (
        f"Clear {result['clear']} · To check {result['check']} · "
        f"Could not tell {result['unknown']} · Signs found 1 · Failed {result['failed']}"
    )

    rows = _rows(audio)
    assert rows["made.flac", "transcode"].reason in ("stops_sharply", "stops_with_gaps")
    assert rows["made.flac", "transcode"].detail.keys() >= {"drop", "gaps", "stops_at", "from"}
    assert rows["loud.flac", "clipping"].level == "sign"
    assert rows["six.flac", "bandwidth"].status == "measured"
    assert {rows["nine.flac", m].reason for m in quality.METHODS} == {"too_quiet"}
    assert rows["broken.flac", "clipping"].status == "failed"
    assert ("lossy.mp3", "transcode") not in rows
    after = _check_counts(audio)
    assert after["clipping"]["sign"] == 1 and after["clipping"]["failed"] == 1
    assert after["to_check"] == 0
    for chosen in ("bandwidth:sign", "transcode:sign"):
        refused = audio.client.get("/api/v1/catalogue/files", params={"quality": chosen})
        assert refused.status_code == 422, chosen

    # Tempo done: only the checks are made, and the job says only what it did.
    tempo = _rows(audio, "tempo", "key")
    with audio.catalogue.factory.begin() as session:
        session.execute(delete(AudioAnalysis).where(AudioAnalysis.measure.in_(quality.METHODS)))
    decoded.clear()
    audio.measure("quality")
    assert decoded and not any(slow for slow, _fine, _raw in decoded)
    assert get(audio.client, "/job-activity", pane="history")["jobs"][0]["result"] == (
        "Signs found 1 · Failed 1"
    )
    assert {k: r.measured_at for k, r in _rows(audio, "tempo", "key").items()} == {
        k: r.measured_at for k, r in tempo.items()
    }
    post(audio.client, "/audio/measurements", {"what": "quality"}, status=409)

    made = audio.file_id("made.flac")
    detail = get(audio.client, f"/catalogue/files/{made}")["quality"]
    assert detail["transcode"]["state"] == "unknown"
    assert detail["bandwidth"]["state"] == "reading"
    mp3 = audio.file_id("lossy.mp3")
    assert get(audio.client, f"/catalogue/files/{mp3}")["quality"]["transcode"] is None
    assert get(audio.client, f"/metadata/files/{mp3}")["measured"]["tempo"]

    with audio.catalogue.factory() as session:
        pair = [
            (row.id, row.current_revision_id)
            for row in session.execute(
                select(File.id, File.current_revision_id)
                .where(File.relative_path.in_(("made.flac", "lossy.mp3")))
                .order_by(File.current_revision_id)
            )
        ]
    key = audio.catalogue.group(*pair)
    with audio.catalogue.factory.begin() as session:
        session.add(
            DuplicateEdge(
                library_id=audio.catalogue.library_id,
                file_a_id=pair[0][0],
                revision_a_id=pair[0][1],
                file_b_id=pair[1][0],
                revision_b_id=pair[1][1],
                method=EvidenceMechanism.FINGERPRINT.value,
                method_version="v1",
                config_hash="x",
                classification=EdgeClassification.PROBABLE_RECORDING.value,
                evidence={},
            )
        )
    members = get(audio.client, "/duplicates/group", key=key)["members"]
    assert {m["path"]: m["quality"]["transcode"] is None for m in members} == {
        "made.flac": False,
        "lossy.mp3": True,
    }
    (shown,) = get(audio.client, "/duplicates/pairs")["pairs"]
    assert {shown[s]["quality"]["bandwidth"]["state"] for s in ("a", "b")} == {"reading"}

    # A retagged file and a copy are not decoded again.
    for path in [folder, *folder.rglob("*")]:
        path.chmod(path.stat().st_mode | stat.S_IWUSR)
    tags = FLAC(folder / "made.flac")
    tags["title"] = "Another"
    tags.save()
    shutil.copy(folder / "loud.flac", folder / "loud copy.flac")
    audio.scan()
    decoded.clear()
    audio.measure("all")
    assert decoded == []
    assert _rows(audio)["loud copy.flac", "clipping"].level == "sign"

    # A new method: checked again, and tempo and key are left as they are.
    tempo_counts = {k: audio.summary()[k] for k in ("counts", "to_measure")}
    with monkeypatch.context() as patch:
        for measure in quality.METHODS:
            patch.setitem(quality.METHODS, measure, ("tl-quality", "2"))
        newer = _check_counts(audio)
        assert newer["clipping"]["not_checked"] == newer["clipping"]["total"]
        assert get(audio.client, f"/catalogue/files/{made}")["quality"]["clipping"]["state"] == (
            "not_checked"
        )
        assert {k: audio.summary()[k] for k in ("counts", "to_measure")} == tempo_counts
        # Nothing an older method made is reused for the same audio.
        decoded.clear()
        audio.measure("quality")
        assert len(decoded) >= 4

    config = alembic_config(audio.catalogue.settings.sqlalchemy_url.get_secret_value())
    alembic_command.downgrade(config, "0023")
    with audio.catalogue.factory() as session:
        assert set(session.scalars(select(AudioAnalysis.measure))) == {"tempo", "key"}
    alembic_command.upgrade(config, "head")
    assert _snapshot(folder)["lossy.mp3"] == before["lossy.mp3"]

    audio.catalogue.settings = audio.catalogue.settings.model_copy(
        update={"ffmpeg_path": str(tmp_path / "none")}
    )
    with signed_in(audio.catalogue) as client:
        assert get(client, "/audio/summary")["quality"]["available"] is False
        said = post(client, "/audio/measurements", {"what": "quality"}, status=409)
        assert said["code"] == "no_decoder"


def test_a_folder_that_goes_while_the_pipes_are_read_fails_the_run_and_saves_nothing(
    audio: Audio, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    save(audio.music / "a.flac", _noise(32))
    save(audio.music / "b.flac", _noise(32, seed=2))
    audio.scan()
    real = measurement._stream
    away = tmp_path / "away"
    away.mkdir()

    def stream(*args: Any) -> int:
        code = real(*args)
        for path in audio.music.iterdir():
            path.rename(away / path.name)
        return 1 if code == 0 else code

    monkeypatch.setattr(measurement, "_stream", stream)
    job_id = audio.start("all")
    assert audio.worker()._run_one()
    found = get(audio.client, f"/jobs/{job_id}")
    assert (found["state"], found["error"]) == ("failed", "The music folder cannot be read.")
    assert audio.rows() == 0


@pytest.mark.parametrize("stopped", [True, False], ids=["told to stop", "too slow"])
def test_a_decoder_filling_two_pipes_is_killed_and_both_are_closed(
    monkeypatch: pytest.MonkeyPatch, stopped: bool
) -> None:
    class StoppedError(Exception):
        pass

    def tick() -> None:
        if stopped:
            raise StoppedError

    run: Any = SimpleNamespace(
        settings=SimpleNamespace(analysis_subprocess_timeout_seconds=300 if stopped else 0.5),
        tick=tick,
    )
    children: list[subprocess.Popen[bytes]] = []
    real = subprocess.Popen

    def popen(*args: Any, **kwargs: Any) -> subprocess.Popen[bytes]:
        children.append(real(*args, **kwargs))
        return children[-1]

    monkeypatch.setattr(subprocess, "Popen", popen)
    read_end, write_end = os.pipe()
    got: list[bytes] = []
    # More than a pipe holds on the second one first: reading in turn would never end.
    script = f"head -c 1000000 /dev/zero >&{write_end}; head -c 1000000 /dev/zero; exec sleep 60"
    write_ends = [write_end]
    started = time.monotonic()
    with pytest.raises(StoppedError if stopped else measurement._FailedError):
        measurement._stream(
            run,
            ["/bin/bash", "-c", script],
            (write_end,),
            got.append,
            {read_end: got.append},
            write_ends,
        )
    os.close(read_end)
    assert not write_ends and children[0].returncode is not None
    assert sum(map(len, got)) == 2_000_000
    assert time.monotonic() - started < 15, "the child was waited for, not killed"


def test_a_track_of_unknown_length_is_refused_past_twenty_minutes_beside_the_checks(
    audio: Audio,
) -> None:
    save(audio.music / "a.flac", _noise(32))
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    subprocess.run(  # noqa: S603 - local ffmpeg with generated input
        [ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=r=44100:d=1210",
         str(audio.music / "long.flac")],
        check=True,
        timeout=120,
    )  # fmt: skip
    audio.scan()
    with audio.catalogue.factory.begin() as session:
        session.execute(update(FileRevision).values(duration_seconds=None))
    audio.measure("quality")
    rows = _rows(audio)
    assert rows["a.flac", "clipping"].status == "measured"
    assert {rows["long.flac", m].reason for m in quality.METHODS} == {"too_long"}


@pytest.mark.parametrize("state", states.QUALITY_STATES[:-1])
def test_no_reading_changes_the_suggested_copy_the_simulation_or_a_proposal(
    catalogue: Catalogue, state: str
) -> None:
    keeper = catalogue.file("kept.mp3", artist="A", title="T", album="L")
    other = catalogue.file("copy.mp3", artist="A", title="T")
    key = catalogue.group(keeper, other)

    def seen() -> tuple[Any, ...]:
        with catalogue.factory() as session:
            found = candidates_for_group(session, catalogue.library_id, key)
            best = recommend_keeper(found, lossy_floor_bps=192_000)
            last = session.scalar(
                select(SimulationRun).order_by(SimulationRun.started_at.desc()).limit(1)
            )
            assert last
            return (
                best,
                catalogue.current(),
                inputs_changed(session, catalogue.library_id, last),
            )

    catalogue.run()
    before = seen()
    measured = state in ("sign", "none")
    with catalogue.factory.begin() as session:
        for _file_id, revision_id in (keeper, other):
            for measure, (algorithm, version) in quality.METHODS.items():
                # Nothing stores a sign of a lossy source.
                level = None
                if measured:
                    level = state if state in states.quality_states(measure) else "none"
                session.add(
                    AudioAnalysis(
                        revision_id=revision_id,
                        measure=measure,
                        library_id=catalogue.library_id,
                        status="measured" if measured else state,
                        level=level,
                        value="16000" if measured else None,
                        reason=None if measured else "x",
                        algorithm=algorithm,
                        version=version,
                        detail={},
                    )
                )
    assert seen() == before
    assert catalogue.run().counters["proposals_created"] == 0
    assert seen() == before
    with catalogue.factory() as session:
        assert session.scalar(select(func.count()).select_from(AudioAnalysis)) == 6


def test_a_file_that_has_gone_is_in_no_count_or_list(audio: Audio) -> None:
    save(audio.music / "kept.flac", _noise(12))
    save(audio.music / "gone.flac", _noise(12, seed=2))
    audio.scan()
    audio.measure("quality")
    (audio.music / "gone.flac").unlink()
    audio.scan()
    found = _check_counts(audio)
    assert found["clipping"]["total"] == found["transcode"]["total"] == 1


def test_downgrading_drops_a_waiting_check(audio: Audio) -> None:
    save(audio.music / "a.flac", _noise(12))
    audio.scan()
    audio.start("quality")
    config = alembic_config(audio.catalogue.settings.sqlalchemy_url.get_secret_value())
    alembic_command.downgrade(config, "0023")
    with audio.catalogue.factory() as session:
        kind = JobKind.AUDIO_MEASUREMENT.value
        assert session.scalar(select(func.count()).select_from(Job).where(Job.kind == kind)) == 0
    alembic_command.upgrade(config, "head")


def test_a_failed_reading_is_checked_against_the_music_folder(
    audio: Audio, monkeypatch: pytest.MonkeyPatch
) -> None:
    save(audio.music / "a.flac", _noise(32))
    audio.scan()
    real = measurement._stream
    failed: list[int] = []

    def stream(*args: Any) -> int:
        failed.append(real(*args))
        return 1

    monkeypatch.setattr(measurement, "_stream", stream)
    # The file still resolves: only the check after a failure can tell.
    monkeypatch.setattr(measurement, "_library_readable", lambda _run: not failed)
    job_id = audio.start("quality")
    assert audio.worker()._run_one()
    assert get(audio.client, f"/jobs/{job_id}")["state"] == "failed"
    assert audio.rows() == 0


@pytest.mark.parametrize("broken", ["feed", "result", "tempo"])
def test_a_fault_in_one_method_does_not_fail_the_other(
    audio: Audio, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    save(audio.music / "a.flac", _noise(32))
    audio.scan()

    def fault(*_args: Any) -> Any:
        raise ValueError("fault")

    if broken == "tempo":
        monkeypatch.setattr(measurement, "_read_tempo", fault)
    else:
        monkeypatch.setattr(quality.Listener, broken, fault)
    audio.measure("all")
    found = _rows(audio, "tempo", "key", *quality.METHODS)
    failed = {measure for (_path, measure), row in found.items() if row.status == "failed"}
    assert len(found) == 5
    assert failed == ({"tempo", "key"} if broken == "tempo" else set(quality.METHODS))
