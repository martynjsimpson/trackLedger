"""Measure tempo and key one track at a time, giving way to other work (ADR-0105).

No library reservation: each track is checked before and after it is measured,
and nothing is saved for a revision that has gone.
"""

from __future__ import annotations

import io
import os
import subprocess
import time
import wave
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from trackledger.analysis.capabilities import Capability, capability_report
from trackledger.analysis.payload import (
    PayloadUncertainError,
    PayloadUnsupportedError,
    extract_payload,
)
from trackledger.jobs.handlers import GaveWay, JobAborted, JobFailed
from trackledger.logging import get_logger
from trackledger.measurement import states
from trackledger.measurement.tempo_key import (
    KEYS,
    METHODS,
    RATE,
    key,
    key_level,
    onsets,
    tempo,
    tempo_level,
)
from trackledger.media.resolution import MediaUnavailable, resolve_library_file
from trackledger.persistence.catalogue import File, FileRevision, FileState
from trackledger.persistence.measurement import AudioAnalysis
from trackledger.persistence.models import Job
from trackledger.planning.conflicts import favour_hash_joins

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.config import Settings
    from trackledger.jobs.handlers import JobContext
    from trackledger.media.resolution import ResolvedFile

__all__ = ["NO_DECODER", "STAGE", "make_measurement_handler"]

_logger = get_logger(__name__)

STAGE: Final = "Measuring tempo and key"
NO_DECODER: Final = "FFmpeg is not installed, so tempo and key cannot be measured."

#: Seconds. Outside these a track is not measured; inside, only the middle is.
_SHORTEST, _LONGEST, _EXCERPT = 30, 1200, 360
#: The key program's spellings that differ from ours.
_SPELL: Final = {"Gb": "F#", "Gbm": "F#m", "Abm": "G#m", "Dbm": "C#m"}
_FRESH: Final = ("measured", "unknown")


class _FailedError(Exception):
    """One reading could not be made. The message is its reason code."""


class _KeyProgramMissingError(Exception):
    pass


@dataclass(frozen=True)
class _Run:
    settings: Settings
    factory: sessionmaker[Session]
    library_id: UUID
    #: The key program's version, and whether it can be run at all.
    program: str | None
    key_available: bool
    #: Raises if the run has been asked to stop, and keeps the lease.
    tick: Callable[[], None]


Readings = dict[str, dict[str, Any]]


def _all(measures: list[str], status: str, reason: str) -> Readings:
    return {m: {"status": status, "reason": reason} for m in measures}


def _program(
    run: _Run,
    args: list[str],
    data: bytes | None = None,
    pass_fds: tuple[int, ...] = (),
) -> tuple[int, bytes]:
    """``(exit code, stdout)``. The child never outlives this call."""
    deadline = time.monotonic() + run.settings.analysis_subprocess_timeout_seconds
    with subprocess.Popen(  # noqa: S603 - configured programs, argument array, no shell
        args,
        stdin=subprocess.DEVNULL if data is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        pass_fds=pass_fds,
    ) as process:
        try:
            while True:
                try:
                    out, _ = process.communicate(data, timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    # Input already given is remembered; giving it twice is an error.
                    data = None
                    run.tick()
                    if time.monotonic() > deadline:
                        raise _FailedError("timed_out") from None
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if process.returncode:
        # A signal to the whole process group also ends the child: that is a
        # stopped run, not a file that cannot be read.
        run.tick()
    return process.returncode, out


def _decode(run: _Run, source: ResolvedFile, start: float) -> bytes:
    """Mono 16-bit samples of the part to measure, from the one validated descriptor."""
    with os.fdopen(os.open(source.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
        found = os.fstat(file.fileno())
        if not os.path.samestat(found, source.stat_result) or (
            found.st_size,
            found.st_mtime_ns,
        ) != (source.size_bytes, source.mtime_ns):
            raise _FailedError("not_opened")
        # No -xerror: slight damage must not fail a track.
        args = [
            run.settings.ffmpeg_path, "-nostdin", "-v", "error", "-threads", "1",
            "-protocol_whitelist", "file",
            "-f", "mov" if source.container == "mp4" else source.container,
            "-ss", f"{start:.3f}", "-i", f"/dev/fd/{file.fileno()}",
            "-map", "0:a:0", "-t", str(_EXCERPT), "-ac", "1", "-ar", str(RATE),
            "-f", "s16le", "pipe:1",
        ]  # fmt: skip
        try:
            code, raw = _program(run, args, pass_fds=(file.fileno(),))
        except OSError as exc:
            # Every other track would fail the same way, so none is marked failed.
            raise JobFailed(NO_DECODER, retryable=False) from exc
    if code:
        raise _FailedError("not_decoded")
    return raw[: len(raw) // 2 * 2]


def _read_tempo(samples: np.ndarray[Any, Any]) -> dict[str, Any]:
    found = tempo(onsets(samples))
    level = tempo_level(found)
    detail = {} if found is None else {"strength": found.strength, "agree": found.agree}
    if found is None or level == "unknown":
        return {"status": "unknown", "reason": "no_steady_beat", "detail": detail}
    return {"status": "measured", "level": level, "value": f"{found.bpm:.2f}", "detail": detail}


def _read_key(run: _Run, raw: bytes, samples: np.ndarray[Any, Any]) -> dict[str, Any]:
    sound = io.BytesIO()
    with wave.open(sound, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(raw)
    try:
        code, said = _program(run, [run.settings.keyfinder_path, "pipe:0"], sound.getvalue())
    except OSError as exc:
        raise _KeyProgramMissingError from exc
    if code:
        raise _FailedError("key_program_failed")
    name = said.decode("ascii", "replace").strip()
    # It answers nothing for silence.
    found = _SPELL.get(name, name) or None
    if found is not None and found not in KEYS:
        raise _FailedError("key_program_failed")
    own = key(samples)
    level = key_level(own, found)
    detail: dict[str, Any] = {"program": run.program}
    if own is not None:
        detail |= {"clarity": own.clarity, "other": KEYS[own.index]}
    if level == "unknown":
        return {"status": "unknown", "reason": "no_clear_key", "detail": detail}
    return {"status": "measured", "level": level, "value": found, "detail": detail}


def _measure(
    run: _Run, source: ResolvedFile, duration: float | None, wanted: list[str]
) -> tuple[Readings, bool]:
    """``(readings, whether the file was decoded)``."""
    found: Readings = {}
    if "key" in wanted and not run.key_available:
        found = _all(["key"], "unavailable", "no_key_program")
        wanted = [m for m in wanted if m != "key"]
    if not wanted:
        return found, False
    start = max(0.0, (duration - _EXCERPT) / 2) if duration else 0.0
    try:
        raw = _decode(run, source, start)
    except _FailedError as exc:
        return found | _all(wanted, "failed", str(exc)), True
    samples = np.frombuffer(raw, "<i2").astype("f4") / 32768
    seconds = len(samples) / RATE
    if not seconds:
        return found | _all(wanted, "failed", "not_decoded"), True
    if seconds < _SHORTEST:
        return found | _all(wanted, "unknown", "too_short"), True
    for measure in wanted:
        run.tick()
        try:
            reading = _read_tempo(samples) if measure == "tempo" else _read_key(run, raw, samples)
        except _KeyProgramMissingError:
            found |= _all([measure], "unavailable", "no_key_program")
            continue
        except _FailedError as exc:
            reading = {"status": "failed", "reason": str(exc)}
        reading.setdefault("detail", {}).update(
            {"from": round(start, 1), "seconds": round(seconds, 1)}
        )
        found[measure] = reading
    return found, True


def _reused(run: _Run, audio_key: str, measures: list[str]) -> Readings:
    """Readings already made of the same encoded audio."""
    with run.factory() as session:
        rows = session.scalars(
            select(AudioAnalysis)
            .where(
                AudioAnalysis.library_id == run.library_id,
                AudioAnalysis.audio_key == audio_key,
                AudioAnalysis.measure.in_(measures),
                states.current_method(AudioAnalysis),
                AudioAnalysis.status.in_(_FRESH),
            )
            .order_by(AudioAnalysis.measured_at)
        )
        return {
            row.measure: {
                "status": row.status,
                "level": row.level,
                "value": row.value,
                "reason": row.reason,
                "detail": row.detail,
            }
            for row in rows
        }


def _save(
    run: _Run,
    file_id: UUID,
    revision_id: UUID,
    audio_key: str | None,
    found: Readings,
    took_ms: int | None,
) -> None:
    with run.factory.begin() as session:
        current = session.scalar(select(File.current_revision_id).where(File.id == file_id))
        if current != revision_id:
            return
        for measure, reading in found.items():
            algorithm, version = METHODS[measure]
            values: dict[str, Any] = {
                "level": None,
                "value": None,
                "reason": None,
                "detail": {},
            } | reading
            statement = insert(AudioAnalysis).values(
                revision_id=revision_id,
                measure=measure,
                library_id=run.library_id,
                audio_key=audio_key,
                algorithm=algorithm,
                version=version,
                took_ms=took_ms,
                measured_at=func.now(),
                **values,
            )
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=["revision_id", "measure"],
                    set_={
                        name: statement.excluded[name]
                        for name in (
                            "audio_key",
                            "status",
                            "level",
                            "value",
                            "reason",
                            "algorithm",
                            "version",
                            "detail",
                            "took_ms",
                            "measured_at",
                        )
                    },
                )
            )


def _track(run: _Run, file_id: UUID, revision_id: UUID, measures: list[str]) -> None:
    started = time.monotonic()

    def resolve() -> tuple[ResolvedFile, float | None]:
        with run.factory() as session:
            source = resolve_library_file(session, file_id=file_id, settings=run.settings)
            duration = session.scalar(
                select(FileRevision.duration_seconds).where(FileRevision.id == source.revision_id)
            )
            return source, duration

    with run.factory() as session:
        listed = session.execute(
            select(File.current_revision_id, File.state).where(File.id == file_id)
        ).first()
    # Changed or gone since the run listed it: the next run takes it as it then is.
    if listed is None or listed.current_revision_id != revision_id:
        return
    if listed.state != FileState.PRESENT.value:
        return
    try:
        source, duration = resolve()
    except MediaUnavailable:
        _save(run, file_id, revision_id, None, _all(measures, "failed", "not_opened"), None)
        return
    if source.revision_id != revision_id:
        return

    audio_key, decoded = None, False
    try:
        if duration is not None and duration < _SHORTEST:
            found = _all(measures, "unknown", "too_short")
        elif duration is not None and duration > _LONGEST:
            found = _all(measures, "unknown", "too_long")
        else:
            try:
                payload = extract_payload(
                    source.path, source.container, file_size=source.size_bytes
                )
                audio_key = f"{payload.comparison_domain}:{payload.digest}"
            except (PayloadUncertainError, PayloadUnsupportedError):
                pass
            found = {} if audio_key is None else _reused(run, audio_key, measures)
            left = [m for m in measures if m not in found]
            if left:
                measured, decoded = _measure(run, source, duration, left)
                found |= measured
    except (JobAborted, JobFailed, SQLAlchemyError):
        raise
    except OSError:
        found = _all(measures, "failed", "not_opened")
    except Exception:
        # One file must not stop the run, then stop it again every time it carries on.
        _logger.exception("measurement_failed", file_id=str(file_id))
        found = _all(measures, "failed", "not_decoded")
    try:
        after, _duration = resolve()
    except MediaUnavailable:
        return
    if after.revision_id != revision_id:
        return
    took = round((time.monotonic() - started) * 1000) if decoded else None
    _save(run, file_id, revision_id, audio_key, found, took)


def make_measurement_handler(
    settings: Settings, factory: sessionmaker[Session]
) -> Callable[[JobContext], dict[str, object]]:
    def handle(context: JobContext) -> dict[str, object]:
        payload = context.payload
        library_id = UUID(str(payload["library_id"]))
        what = str(payload["what"])
        capabilities = capability_report(
            settings.ffmpeg_path, settings.fpcalc_path, settings.keyfinder_path
        )
        if not capabilities.available(Capability.DECODE_AUDIO):
            raise JobFailed(NO_DECODER, retryable=False)
        key_available = capabilities.available(Capability.MEASURE_KEY)

        source, covered = states.within(library_id, what)
        with factory() as session:
            favour_hash_joins(session)
            asked = session.scalar(
                select(Job.created_at).where(Job.id == UUID(str(payload["job_id"])))
            )
            wanted = states.to_do(
                source,
                key_available=key_available,
                retry_failed=bool(payload.get("retry_failed")),
                before=asked,
            )
            total = session.scalar(
                select(func.count(func.distinct(source.c.file_id))).where(covered)
            )
            total = total or 0
            tracks: dict[tuple[UUID, UUID], list[str]] = {}
            for row in session.execute(
                select(source.c.file_id, source.c.revision_id, source.c.measure)
                .where(covered, wanted)
                .order_by(source.c.relative_path, source.c.file_id, source.c.measure)
            ):
                tracks.setdefault((row.file_id, row.revision_id), []).append(row.measure)

        done = total - len(tracks)
        last = 0.0

        def tick() -> None:
            nonlocal last
            if context.should_stop():
                raise JobAborted("stopped")
            if time.monotonic() - last >= 1:
                last = time.monotonic()
                context.checkpoint(current=done, total=total, stage=STAGE)

        run = _Run(
            settings=settings,
            factory=factory,
            library_id=library_id,
            program=capabilities.keyfinder.version,
            key_available=key_available,
            tick=tick,
        )
        context.checkpoint(current=done, total=total, stage=STAGE)
        for (file_id, revision_id), measures in tracks.items():
            tick()
            if context.others_waiting():
                context.checkpoint(current=done, total=total)
                raise GaveWay("other work is waiting")
            _track(run, file_id, revision_id, measures)
            done += 1
        context.checkpoint(current=total, total=total, stage="Measured")

        # From the readings, since the run may have been carried out in pieces.
        with factory() as session:
            favour_hash_joins(session)
            counts: dict[str, int] = dict(
                session.execute(
                    select(source.c.state, func.count(func.distinct(source.c.file_id)))
                    .where(covered)
                    .group_by(source.c.state)
                ).all()
            )
        return {name: counts.get(name, 0) for name in ("clear", "check", "unknown", "failed")}

    return handle
