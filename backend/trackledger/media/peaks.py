"""Demand-driven peak envelopes. Only the media worker decodes audio."""

import base64
import hashlib
import os
import selectors
import subprocess
import sys
import time
from array import array
from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from trackledger.config import Settings
from trackledger.jobs.handlers import JobAborted, JobContext
from trackledger.jobs.queue import enqueue
from trackledger.media.resolution import MediaUnavailable, ResolvedFile, resolve_library_file
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import File, FileRevision
from trackledger.persistence.models import FilePeaks, Job, JobKind, JobState

ALGORITHM = "ffmpeg-peaks"
VERSION = "v1"


def configuration(settings: Settings) -> str:
    return hashlib.sha256(f"{settings.peaks_bucket_count}:100:s16le:all".encode()).hexdigest()


def unavailable(reason: str) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "reason": reason,
        "message": reason.replace("_", " "),
        "retryable": reason == "cancelled",
    }


def ready_envelope(row: FilePeaks) -> dict[str, Any]:
    if not (row.peaks and row.bucket_count and row.sample_count and row.analysed_seconds):
        return dict(
            file_id=str(row.file_id),
            revision_id=str(row.revision_id),
            **unavailable("decode_failed"),
        )
    return {
        "file_id": str(row.file_id),
        "revision_id": str(row.revision_id),
        "status": "ready",
        "algorithm": row.algorithm,
        "algorithm_version": row.algorithm_version,
        "peaks": base64.b64encode(row.peaks).decode(),
        "encoding": "int16le-minmax-interleaved",
        "bucket_count": row.bucket_count,
        "full_scale": 32767,
        "duration_ms": row.duration_ms,
        "sample_rate_hz": row.sample_rate_hz,
        "source_channels": row.source_channels,
        "sample_count": row.sample_count,
        "samples_per_bucket": row.sample_count / row.bucket_count,
        "bucket_duration_ms": 1000 * row.analysed_seconds / row.bucket_count,
        "channel_reduction": "peak-across-channels",
        "amplitude_scaling": "none",
        "sample_format": "s16le",
        "analysed_seconds": row.analysed_seconds,
        "truncated": False,
        "computed_at": row.computed_at,
    }


def request_peaks(
    session: Session,
    settings: Settings,
    source: ResolvedFile,
    *,
    retry_job: UUID | None = None,
    poll: bool = False,
) -> dict[str, Any]:
    """Insert once, then serialize invalidation and enqueue under that row's lock."""
    rev = source.revision_id
    key = configuration(settings)
    library, relative_path = session.execute(
        select(File.library_id, File.relative_path).where(File.id == source.file_id)
    ).one()
    session.execute(
        insert(FilePeaks)
        .values(
            library_id=library,
            file_id=source.file_id,
            revision_id=rev,
            algorithm=ALGORITHM,
            algorithm_version=VERSION,
            config_hash=key,
            generation=0,
            status="pending",
        )
        .on_conflict_do_nothing(index_elements=["revision_id"])
    )
    row = session.scalars(
        select(FilePeaks).where(FilePeaks.revision_id == rev).with_for_update()
    ).one()
    identity = {"file_id": str(source.file_id), "revision_id": str(rev)}
    fresh = (row.algorithm, row.algorithm_version, row.config_hash) == (ALGORITHM, VERSION, key)
    if retry_job is not None:
        if row.job_id != retry_job or row.status == "ok":
            return dict(**identity, **unavailable("superseded"))
        fresh = False
    if row.truncated and settings.peaks_max_decoded_seconds > (row.analysed_seconds or 0):
        fresh = False
    if fresh and row.status == "ok":
        return ready_envelope(row)
    if fresh and row.status == "failed" and (poll or not row.detail.get("retryable")):
        return dict(**identity, **unavailable(row.detail["reason"]))
    job = session.get(Job, row.job_id) if row.job_id and fresh and row.status == "pending" else None
    if job and job.state in JobState.terminal():
        reason = "cancelled" if job.state == JobState.CANCELLED else "decode_failed"
        row.status = "failed"
        row.detail = unavailable(reason)
        return dict(**identity, **row.detail)
    if not job or (job.lease_expires_at and job.lease_expires_at < utc_now()):
        row.generation += 1
        row.algorithm, row.algorithm_version, row.config_hash = ALGORITHM, VERSION, key
        row.status, row.peaks, row.detail, row.truncated = "pending", None, {}, False
        row.requested_at, row.computed_at = utc_now(), None
        job = enqueue(
            session,
            kind=JobKind.PEAK_ENVELOPE.value,
            pool="media",
            idempotency_key=f"peaks:{rev}:{row.generation}",
            payload=dict(**identity, generation=row.generation, relative_path=relative_path),
        )
        row.job_id = job.id
    return dict(**identity, status="pending", job_id=str(job.id), retry_after_ms=2000)


class DecodeError(Exception):
    """A public, path-free failure reason."""


def decode(
    source: ResolvedFile,
    rate: int,
    channels: int,
    settings: Settings,
    checkpoint: Callable[[], None],
) -> dict[str, Any]:
    if not 100 <= rate <= 768000 or not 1 <= channels <= 64:
        raise DecodeError("no_audio_stream")
    cap = settings.peaks_max_decoded_seconds
    low, high = array("h"), array("h")
    pending = b""
    frames = 0
    deadline = time.monotonic() + settings.peaks_decode_timeout_seconds
    next_check = 0.0

    def check() -> None:
        nonlocal next_check
        now = time.monotonic()
        if now >= deadline:
            raise DecodeError("decode_timeout")
        if now >= next_check:
            checkpoint()
            next_check = now + 1

    # Pin the validated input across exec. Restrict demuxers and protocols.
    with os.fdopen(os.open(source.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
        stat = os.fstat(file.fileno())
        if not os.path.samestat(stat, source.stat_result) or (stat.st_size, stat.st_mtime_ns) != (
            source.size_bytes,
            source.mtime_ns,
        ):
            raise DecodeError("changed_on_disk")
        args = [
            settings.ffmpeg_path,
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov" if source.container == "mp4" else source.container,
            "-i",
            f"/dev/fd/{file.fileno()}",
            "-map",
            "0:a:0",
            "-t",
            str(cap + 1),
            "-f",
            "s16le",
            "-c:a",
            "pcm_s16le",
            "-",
        ]
        try:
            proc = subprocess.Popen(  # noqa: S603 - configured FFmpeg, fixed flags, pinned descriptor
                args, pass_fds=(file.fileno(),), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
            )
        except OSError as exc:
            raise DecodeError("decoder_unavailable") from exc
        assert proc.stdout  # noqa: S101 - stdout=PIPE
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    check()
                    if not selector.select(0.25):
                        continue
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    data = pending + chunk
                    offset = 0
                    while offset < len(data):
                        size = ((len(low) + 1) * rate // 100 - frames) * channels * 2
                        if offset + size > len(data) and chunk:
                            break
                        bucket = data[offset : offset + size]
                        if len(bucket) % (2 * channels):
                            raise DecodeError("decode_failed")
                        samples = array("h", bucket)
                        if sys.byteorder != "little":
                            samples.byteswap()
                        low.append(min(samples))
                        high.append(max(samples))
                        frames += len(samples) // channels
                        if frames > cap * rate:
                            raise DecodeError("too_long")
                        offset += len(bucket)
                    pending = data[offset:]
                    if not chunk:
                        break
            while proc.poll() is None:
                check()
                time.sleep(0.05)
            if proc.returncode or not frames:
                raise DecodeError("decode_failed")
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdout.close()
    count = min(settings.peaks_bucket_count, len(low))
    peaks = array("h")
    for i in range(count):
        check()
        start, end = i * len(low) // count, (i + 1) * len(low) // count
        peaks.extend((min(low[start:end]), max(high[start:end])))
    if sys.byteorder != "little":
        peaks.byteswap()
    return {
        "status": "ok",
        "peaks": peaks.tobytes(),
        "bucket_count": count,
        "sample_rate_hz": rate,
        "source_channels": channels,
        "sample_count": frames,
        "duration_ms": round(frames * 1000 / rate),
        "analysed_seconds": frames / rate,
        "detail": {"boundary_jitter_ms": 10},
    }


def make_peak_handler(
    settings: Settings, factory: sessionmaker[Session]
) -> Callable[[JobContext], dict[str, object]]:
    def run(context: JobContext) -> dict[str, object]:
        file_id = UUID(str(context.payload["file_id"]))
        rev = UUID(str(context.payload["revision_id"]))
        generation = int(str(context.payload["generation"]))
        fence = (
            FilePeaks.revision_id == rev,
            FilePeaks.generation == generation,
            FilePeaks.status == "pending",
            FilePeaks.algorithm_version == VERSION,
            FilePeaks.config_hash == configuration(settings),
        )
        started = time.monotonic()

        def checkpoint() -> None:
            context.checkpoint(stage="Generating waveform")
            if context.should_stop():
                # A shutdown is not a failed waveform: leave it pending for the retry.
                if context.interrupted:
                    raise JobAborted("interrupted")
                raise DecodeError("cancelled")

        def resolve(session: Session) -> ResolvedFile:
            source = resolve_library_file(session, file_id=file_id, settings=settings)
            if source.revision_id != rev:
                raise DecodeError("changed_on_disk")
            return source

        with factory() as session:
            owner = session.execute(
                select(Job.id, Job.lease_token)
                .join(FilePeaks, FilePeaks.job_id == Job.id)
                .where(*fence)
            ).first()
            if not owner:
                return {"status": "superseded"}
        try:
            with factory() as session:
                source = resolve(session)
                rate, channels = session.execute(
                    select(FileRevision.sample_rate_hz, FileRevision.channels).where(
                        FileRevision.id == rev
                    )
                ).one()
            values = decode(source, rate or 0, channels or 0, settings, checkpoint)
            checkpoint()
            with factory() as session:
                resolve(session)
        except (DecodeError, MediaUnavailable, OSError) as exc:
            reason = "decode_failed" if isinstance(exc, OSError) else str(exc)
            values = {"status": "failed", "detail": unavailable(reason)}
            if reason == "too_long":
                values.update(truncated=True, analysed_seconds=settings.peaks_max_decoded_seconds)
        # A failure keeps the stage it reached.
        context.checkpoint(stage="Recording waveform" if values["status"] == "ok" else None)
        with factory.begin() as session:
            # Checkpoint validated our lease. Lock the job so a reaper cannot
            # transfer it between this token check and the result commit.
            job = session.get(Job, owner.id, with_for_update=True)
            if not job or job.lease_token != owner.lease_token:
                raise JobAborted("waveform lease lost")
            if job.state == JobState.CANCEL_REQUESTED:
                values = {"status": "failed", "detail": unavailable("cancelled")}
            current = session.scalar(
                select(File.current_revision_id)
                .where(File.id == file_id)
                .with_for_update(read=True)
            )
            if current != rev:
                return {"status": "superseded"}
            saved = session.scalar(
                update(FilePeaks)
                .where(*fence)
                .values(
                    **values,
                    computed_at=utc_now(),
                    compute_ms=round((time.monotonic() - started) * 1000),
                )
                .returning(FilePeaks.id)
            )
            if saved:
                session.execute(
                    delete(FilePeaks).where(
                        FilePeaks.file_id == file_id, FilePeaks.revision_id != rev
                    )
                )
        if values["detail"].get("reason") == "cancelled":
            raise JobAborted("waveform cancelled")
        return {
            "status": values["status"] if saved else "superseded",
            "reason": values["detail"].get("reason"),
        }

    return run
