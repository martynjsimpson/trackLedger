"""WORK-005. Synthetic stereo FLAC with opposite channels and silent ends."""

import base64
import shutil
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from tests.test_media_streaming import Env, Seeded
from tests.test_media_streaming import env as env
from trackledger.catalogue.formats import AudioCodec, Container
from trackledger.media import peaks
from trackledger.persistence.catalogue import File, FileRevision, FileTags
from trackledger.persistence.models import FilePeaks, Job

pytestmark = pytest.mark.integration


def add(env: Env, name: str, amplitude: int = 12000) -> Seeded:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg unavailable")
    pcm = bytes(32000) + struct.pack("<hh", amplitude, -amplitude) * 8000 + bytes(32000)
    data = subprocess.run(  # noqa: S603 - local ffmpeg with fixed synthetic input
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "s16le",
            "-ar",
            "8000",
            "-ac",
            "2",
            "-i",
            "-",
            "-f",
            "flac",
            "-",
        ],
        input=pcm,
        capture_output=True,
        check=True,
        timeout=10,
    ).stdout
    return seed(env, name, data)


def seed(env: Env, name: str, data: bytes) -> Seeded:
    item = env.add(name, data=data, container=Container.FLAC, codec=AudioCodec.FLAC)
    revision = env.session.get(FileRevision, item.revision_id)
    assert revision
    env.session.add(FileTags(revision_id=item.revision_id, artist="Same", title="Song"))
    revision.channels = 2
    revision.sample_rate_hz = 8000
    revision.duration_seconds = 3
    env.session.commit()
    return item


def url(env: Env, item: Seeded) -> str:
    return env.url(item).replace("/audio", "/peaks")


def run(env: Env, pending: dict[str, Any], **settings: object) -> dict[str, object]:
    factory = sessionmaker(env.engine)
    with factory() as session:
        job = session.get(Job, UUID(pending["job_id"]))
        assert job
        assert job.pool == "media"
        context = Mock(payload=job.payload)
        context.should_stop.return_value = False

    def check(**kwargs: object) -> None:
        assert isinstance(env.engine.pool, QueuePool)
        assert env.engine.pool.checkedout() == 0

    context.checkpoint.side_effect = check
    return peaks.make_peak_handler(env.settings.model_copy(update=settings), factory)(context)


def test_candidate_previews_only_read_the_cache(env: Env) -> None:
    first = add(env, "first.flac")
    other = add(env, "other.flac")
    endpoint = "/api/v1/catalogue/cached-peaks"
    params = {"revisions": [str(first.revision_id), str(other.revision_id)]}
    jobs = select(func.count()).select_from(Job)
    before = env.session.execute(jobs).scalar_one()
    assert env.client.get(endpoint, params=params).json() == {}
    assert env.session.scalar(jobs) == before
    assert (
        env.session.scalar(select(FilePeaks).where(FilePeaks.revision_id == first.revision_id))
        is None
    )
    env.session.commit()
    pending = env.client.get(url(env, first)).json()
    key = str(first.revision_id)
    assert env.client.get(endpoint, params=params).json()[key]["status"] == "pending"
    assert run(env, pending)["status"] == "ok"
    ready = env.client.get(url(env, first)).json()
    assert env.client.get(endpoint, params=params).json() == {key: ready}
    assert env.session.scalar(jobs) == before + 1


def test_generation(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    first = add(env, "a.flac")
    second = add(env, "b.flac", 4000)
    endpoint = url(env, first)
    with ThreadPoolExecutor(4) as workers:
        pending = list(workers.map(lambda _: env.client.get(endpoint).json(), range(4)))
    assert all(p == pending[0] for p in pending)
    assert run(env, pending[0])["status"] == "ok"
    ready = env.client.get(endpoint).json()
    assert ready == env.client.get(endpoint).json()
    assert ready["duration_ms"] == 3000 and ready["sample_count"] == 24000
    pairs = list(struct.iter_unpack("<hh", base64.b64decode(ready["peaks"])))
    assert pairs == [(0, 0)] * 100 + [(-12000, 12000)] * 100 + [(0, 0)] * 100
    assert first.path.read_bytes() == first.data
    run(env, env.client.get(url(env, second)).json())
    assert env.client.get(url(env, second)).json()["peaks"] != ready["peaks"]
    monkeypatch.setattr(peaks, "VERSION", "test-v2")
    fresh = env.client.get(endpoint).json()
    assert fresh["job_id"] != pending[0]["job_id"]
    assert run(env, pending[0])["status"] == "superseded"
    assert second.data
    first.path.write_bytes(second.data)
    assert env.client.get(endpoint).json()["reason"] == "changed_on_disk"
    revision = env.session.get(FileRevision, second.revision_id)
    assert revision
    replacement = FileRevision(
        id=uuid4(),
        file_id=first.file_id,
        scan_run_id=revision.scan_run_id,
        sha256=revision.sha256,
        mtime_ns=first.path.stat().st_mtime_ns,
        size_bytes=revision.size_bytes,
        parse_status="ok",
        container="flac",
        audio_codec="flac",
        observer_version="test",
        channels=2,
        sample_rate_hz=8000,
    )
    env.session.add(replacement)
    env.session.flush()
    file = env.session.get(File, first.file_id)
    assert file
    file.current_revision_id = replacement.id
    env.session.commit()
    replaced = env.client.get(endpoint).json()
    assert replaced["revision_id"] != fresh["revision_id"]
    assert run(env, replaced)["status"] == "ok"
    assert env.client.get(endpoint).json()["peaks"] != ready["peaks"]
    from sqlalchemy import select

    from trackledger.persistence.models import FilePeaks

    assert (
        env.session.scalar(select(FilePeaks.id).where(FilePeaks.revision_id == first.revision_id))
        is None
    )


def test_failures(env: Env) -> None:
    item = seed(env, "bad.flac", b"broken")
    endpoint = url(env, item)
    run(env, env.client.get(endpoint).json())
    assert env.client.get(endpoint).json()["reason"] == "decode_failed"
    slow = env.outside / "slow"
    slow.write_text("#!/bin/sh\nexec sleep 20\n")
    slow.chmod(0o700)
    endpoint = url(env, seed(env, "slow.flac", b"broken"))
    run(env, env.client.get(endpoint).json(), ffmpeg_path=str(slow), peaks_decode_timeout_seconds=1)
    assert env.client.get(endpoint).json()["reason"] == "decode_timeout"
    endpoint = url(env, env.add("other.wav"))
    assert env.client.get(endpoint).json()["status"] == "unavailable"
    env.client.cookies.clear()
    assert env.client.get(endpoint).status_code == 401


def test_limit_and_cancel(env: Env) -> None:
    from trackledger.jobs.queue import cancel

    item = add(env, "cap.flac")
    endpoint = url(env, item)
    assert env.client.get(f"{endpoint}?revision={uuid4()}").json()["reason"] == "revision_stale"
    pending = env.client.get(endpoint).json()
    cancel(env.session, UUID(pending["job_id"]))
    env.session.commit()
    assert env.client.get(endpoint).json()["retryable"]
    response = env.client.post(f"/api/v1/jobs/{pending['job_id']}/retry")
    assert response.status_code == 200
    retry = env.client.get(endpoint).json()
    assert retry["job_id"] == response.json()["job_id"]
    assert retry["job_id"] != pending["job_id"]
    assert run(env, retry, peaks_max_decoded_seconds=1)["reason"] == "too_long"
    # The API's higher cap invalidates this failed short decode.
    fresh = env.client.get(endpoint).json()
    assert fresh["job_id"] != retry["job_id"]
    assert run(env, fresh)["status"] == "ok"


@pytest.mark.parametrize(
    "path,reason",
    [
        ("Excluded/x.mp3", "path_excluded"),
        ("_quarantine/x.mp3", "file_quarantined"),
        ("missing.mp3", "file_missing"),
        ("cover.jpg", "not_audio"),
    ],
)
def test_no_control_or_envelope_for_refused_file(env: Env, path: str, reason: str) -> None:
    from trackledger.persistence.catalogue import FileState

    item = env.add(path, state=FileState.MISSING if reason == "file_missing" else FileState.PRESENT)
    endpoint = url(env, item)
    assert env.client.get(endpoint).json()["reason"] == reason
    assert env.client.get(endpoint.removesuffix("/peaks")).json()["playable"] is False


def test_running_cancellation_survives_status_polls(env: Env) -> None:
    from trackledger.jobs.handlers import JobAborted
    from trackledger.jobs.queue import cancel, claim

    endpoint = url(env, add(env, "cancel.flac"))
    pending = env.client.get(endpoint).json()
    job = claim(env.session, pool="media", worker_id=uuid4(), lease_seconds=60)
    assert job and str(job.job_id) == pending["job_id"]
    cancel(env.session, job.job_id)
    env.session.commit()
    context = Mock(payload=job.payload, interrupted=False)
    context.should_stop.return_value = True
    with pytest.raises(JobAborted):
        peaks.make_peak_handler(env.settings, sessionmaker(env.engine))(context)
    for _ in range(2):
        result = env.client.get(endpoint + "?poll=true").json()
        assert result["reason"] == "cancelled" and result["retryable"]
    assert env.client.get(endpoint).json()["job_id"] != pending["job_id"]


def test_a_shutdown_leaves_the_waveform_pending(env: Env) -> None:
    from trackledger.jobs.handlers import JobAborted
    from trackledger.jobs.queue import claim

    endpoint = url(env, add(env, "shutdown.flac"))
    pending = env.client.get(endpoint).json()
    job = claim(env.session, pool="media", worker_id=uuid4(), lease_seconds=60)
    assert job
    env.session.commit()
    context = Mock(payload=job.payload, interrupted=True)
    context.should_stop.return_value = True
    with pytest.raises(JobAborted):
        peaks.make_peak_handler(env.settings, sessionmaker(env.engine))(context)
    assert env.client.get(endpoint + "?poll=true").json()["job_id"] == pending["job_id"]
    assert env.client.get(endpoint + "?poll=true").json()["status"] == "pending"


def test_expired_generation_cannot_publish_after_recovery(env: Env) -> None:
    from datetime import timedelta

    from trackledger.jobs.queue import claim
    from trackledger.persistence.base import utc_now

    endpoint = url(env, add(env, "restart.flac"))
    pending = env.client.get(endpoint).json()
    claimed = claim(env.session, pool="media", worker_id=uuid4(), lease_seconds=60)
    assert claimed
    job = env.session.get(Job, claimed.job_id)
    assert job
    job.lease_expires_at = utc_now() - timedelta(seconds=1)
    env.session.commit()
    fresh = env.client.get(endpoint + "?poll=true").json()
    assert fresh["job_id"] != pending["job_id"]
    assert run(env, pending)["status"] == "superseded"
    assert run(env, fresh)["status"] == "ok"
