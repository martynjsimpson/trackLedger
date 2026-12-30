"""Measure the audio one track at a time, giving way to other work (ADR-0105).

No library reservation: each track is checked before and after it is measured,
and nothing is saved for a revision that has gone.
"""

from __future__ import annotations

import io
import os
import selectors
import subprocess
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Final, cast
from uuid import UUID

import numpy as np
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from trackledger.analysis.capabilities import Capability, capability_report
from trackledger.analysis.mount import (
    MountIdentityChangedError,
    check_mount_identity,
    identity_of,
)
from trackledger.analysis.payload import (
    PayloadUncertainError,
    PayloadUnsupportedError,
    extract_payload,
)
from trackledger.jobs.handlers import GaveWay, JobAborted, JobFailed
from trackledger.logging import get_logger
from trackledger.measurement import quality, states
from trackledger.measurement.tempo_key import (
    KEYS,
    METHODS,
    RATE,
    Key,
    key,
    key_level,
    onsets,
    tempo,
    tempo_level,
)
from trackledger.media.resolution import MediaUnavailable, resolve_library_file
from trackledger.persistence.catalogue import File, FileRevision, FileState, Library
from trackledger.persistence.measurement import AudioAnalysis
from trackledger.persistence.models import Job
from trackledger.planning.conflicts import favour_hash_joins

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.config import Settings
    from trackledger.jobs.handlers import JobContext
    from trackledger.media.resolution import ResolvedFile

__all__ = ["NO_DECODER", "NO_FOLDER", "STAGE", "make_measurement_handler"]

_logger = get_logger(__name__)

STAGE: Final = "Measuring tempo and key"
NO_DECODER: Final = "FFmpeg is not installed, so the audio cannot be measured."
NO_FOLDER: Final = "The music folder cannot be read."
_STAGES: Final = {"quality": "Checking the audio", "all": "Measuring the audio"}

#: Seconds. Outside these a track is not measured; inside, only the middle is.
_SHORTEST, _LONGEST, _EXCERPT = 30, 1200, 360
#: Only whether anything is there is wanted of the audio past the longest length.
_PROBE_RATE: Final = 1000
#: The key program's spellings that differ from ours.
_SPELL: Final = {"Gb": "F#", "Gbm": "F#m", "Abm": "G#m", "Dbm": "C#m"}
_FRESH: Final = ("measured", "unknown")
#: Windows of samples given to the listener at once. Clipping is looked for block
#: by block, so this is part of the method.
_WINDOWS: Final = 32


class _FailedError(Exception):
    """One reading could not be made. The message is its reason code."""


class _KeyProgramMissingError(Exception):
    pass


class _TooLongError(Exception):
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


@dataclass(frozen=True)
class _Audio:
    """What the catalogue says of the file being measured."""

    duration: float | None
    rate: int | None
    channels: int | None
    lossless: bool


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


def _library_readable(run: _Run) -> bool:
    """Whether the music folder is still there to be read, and is the one catalogued."""
    music = Path(run.settings.music_dir)
    try:
        with os.scandir(music) as entries:
            if next(entries, None) is None:
                return False
    except OSError:
        return False
    with run.factory() as session:
        recorded = session.scalar(
            select(Library.mount_identity).where(Library.id == run.library_id)
        )
    observed = identity_of(music)
    # An unknown identity passes, as it does for analysis.
    return None in (observed, recorded) or observed == recorded


def _require_library(run: _Run) -> None:
    if not _library_readable(run):
        raise JobFailed(NO_FOLDER, retryable=False)


def _stream(
    run: _Run,
    args: list[str],
    pass_fds: tuple[int, ...],
    stdout: Callable[[bytes], object],
    sinks: dict[int, Callable[[bytes], object]],
    write_ends: list[int],
) -> int:
    """Run the decoder, taking each pipe's output as it comes. Its exit code.

    The pipes are read together: waiting on one while the other fills would never
    end. ``write_ends`` are closed here once the child holds them, and the list is
    emptied. The child never outlives this call.
    """
    deadline = time.monotonic() + run.settings.analysis_subprocess_timeout_seconds
    try:
        process = subprocess.Popen(  # noqa: S603 - configured program, argument array, no shell
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            pass_fds=pass_fds,
        )
    except OSError as exc:
        # Every other track would fail the same way, so none is marked failed.
        raise JobFailed(NO_DECODER, retryable=False) from exc
    due = time.monotonic() + 1

    def waiting() -> None:
        nonlocal due
        if time.monotonic() >= due:
            due = time.monotonic() + 1
            run.tick()
            if time.monotonic() > deadline:
                raise _FailedError("timed_out")

    with process, selectors.DefaultSelector() as selector:
        try:
            while write_ends:
                os.close(write_ends.pop())
            readers = {cast("IO[bytes]", process.stdout).fileno(): stdout, **sinks}
            for end in readers:
                selector.register(end, selectors.EVENT_READ)
            while selector.get_map():
                for key, _events in selector.select(timeout=1):
                    chunk = os.read(key.fd, 1 << 20)
                    if not chunk:
                        selector.unregister(key.fd)
                        continue
                    readers[key.fd](chunk)
                waiting()
            while process.poll() is None:
                waiting()
                time.sleep(0.01)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if process.returncode:
        # A signal to the whole process group also ends the child: that is a
        # stopped run, not a file that cannot be read.
        run.tick()
    return process.returncode


class _Feed:
    """Cuts a pipe's bytes into whole blocks for a :class:`~quality.Listener`."""

    def __init__(self, listener: quality.Listener) -> None:
        self.listener = listener
        self.frame = 4 * listener.channels
        self.block = self.frame * listener.size * _WINDOWS
        self.held = bytearray()
        #: The listener raised. The pipe is still emptied, so tempo and key finish.
        self.broken = False

    def __call__(self, chunk: bytes) -> None:
        self.held += chunk
        while len(self.held) >= self.block:
            self._give(self.block)

    def close(self) -> None:
        self._give(len(self.held) // self.frame * self.frame)

    def _give(self, size: int) -> None:
        if size and not self.broken:
            block = np.frombuffer(bytes(self.held[:size]), "<f4")
            try:
                self.listener.feed(block.reshape(-1, self.listener.channels))
            except Exception:
                _logger.exception("quality_check_failed")
                self.broken = True
        del self.held[:size]


def _decode(
    run: _Run,
    source: ResolvedFile,
    start: float,
    unbounded: bool,
    slow: bool,
    feed: _Feed | None,
) -> bytes:
    """Decode the part to measure once, from the one validated descriptor.

    With ``slow``, returns the mono 16-bit samples tempo and key are measured from.
    A ``feed`` is given float samples at the file's own rate as they arrive.
    With ``unbounded`` the length is not known, so the same process is also asked for
    a second of audio past the longest length: any at all means the track is too long.
    """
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
        ]  # fmt: skip
        samples = bytearray()
        sinks: dict[int, Callable[[bytes], object]] = {}
        read_ends: list[int] = []
        write_ends: list[int] = []
        fds = [file.fileno()]

        def pipe() -> tuple[int, int]:
            read_end, write_end = os.pipe()
            read_ends.append(read_end)
            write_ends.append(write_end)
            fds.append(write_end)
            return read_end, write_end

        past = None
        try:
            if slow:
                args += [
                    "-map", "0:a:0", "-t", str(_EXCERPT), "-ac", "1", "-ar", str(RATE),
                    "-f", "s16le", "pipe:1",
                ]  # fmt: skip
            if feed is not None:
                read_end, write_end = pipe()
                sinks[read_end] = feed
                args += [
                    "-map", "0:a:0", "-t", str(_EXCERPT), "-ac", str(feed.listener.channels),
                    "-ar", str(feed.listener.rate), "-f", "f32le", f"pipe:{write_end}",
                ]  # fmt: skip
            if unbounded:
                # What it writes is far smaller than a pipe holds, so it is read afterwards.
                past, write_end = pipe()
                args += [
                    "-map", "0:a:0", "-ss", str(_LONGEST), "-t", "1", "-ac", "1",
                    "-ar", str(_PROBE_RATE), "-f", "s16le", f"pipe:{write_end}",
                ]  # fmt: skip
            code = _stream(run, args, tuple(fds), samples.extend, sinks, write_ends)
            longer = past is not None and bool(os.read(past, 1))
        finally:
            for end in (*read_ends, *write_ends):
                os.close(end)
    if code:
        raise _FailedError("not_decoded")
    if longer:
        raise _TooLongError
    if feed is not None:
        feed.close()
    return bytes(samples[: len(samples) // 2 * 2])


def _read_tempo(samples: np.ndarray[Any, Any]) -> dict[str, Any]:
    found = tempo(onsets(samples))
    level = tempo_level(found)
    detail = {} if found is None else {"strength": found.strength, "agree": found.agree}
    if found is None or level == "unknown":
        return {"status": "unknown", "reason": "no_steady_beat", "detail": detail}
    return {"status": "measured", "level": level, "value": f"{found.bpm:.2f}", "detail": detail}


def _wav(raw: bytes) -> bytes:
    sound = io.BytesIO()
    with wave.open(sound, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(raw)
    return sound.getvalue()


def _read_key(run: _Run, sound: bytes, own: Key | None) -> dict[str, Any]:
    try:
        code, said = _program(run, [run.settings.keyfinder_path, "pipe:0"], sound)
    except OSError as exc:
        raise _KeyProgramMissingError from exc
    if code:
        raise _FailedError("key_program_failed")
    name = said.decode("ascii", "replace").strip()
    # It answers nothing for silence.
    found = _SPELL.get(name, name) or None
    if found is not None and found not in KEYS:
        raise _FailedError("key_program_failed")
    level = key_level(own, found)
    detail: dict[str, Any] = {"program": run.program}
    if own is not None:
        detail |= {"clarity": own.clarity, "other": KEYS[own.index]}
    if level == "unknown":
        return {"status": "unknown", "reason": "no_clear_key", "detail": detail}
    return {"status": "measured", "level": level, "value": found, "detail": detail}


def _heard(feed: _Feed, start: float, lossless: bool, wanted: list[str]) -> Readings:
    listener = feed.listener
    if feed.broken:
        return _all(wanted, "failed", "not_decoded")
    seconds = listener.frames / listener.rate
    if not listener.frames:
        return _all(wanted, "failed", "not_decoded")
    if seconds < quality.SHORTEST:
        return _all(wanted, "unknown", "too_quiet")
    made = quality.readings(listener.result(), lossless=lossless)
    part = {"from": round(start, 1), "seconds": round(seconds, 1)}
    for measure in wanted:
        made[measure]["detail"].update(part)
    return {measure: made[measure] for measure in wanted}


def _measure(
    run: _Run, source: ResolvedFile, audio: _Audio, wanted: list[str]
) -> tuple[Readings, bool]:
    """``(readings, whether the file was decoded)``."""
    found: Readings = {}
    if "key" in wanted and not run.key_available:
        found = _all(["key"], "unavailable", "no_key_program")
        wanted = [m for m in wanted if m != "key"]
    slow = [m for m in wanted if m in states.FIELDS]
    fine = [m for m in wanted if m in quality.METHODS]
    if fine and not audio.rate:
        found |= _all(fine, "unknown", "low_rate")
        fine = []
    if not slow and not fine:
        return found, False
    duration = audio.duration
    start = max(0.0, (duration - _EXCERPT) / 2) if duration else 0.0
    feed = None
    if fine and audio.rate:
        try:
            feed = _Feed(quality.Listener(audio.rate, min(audio.channels or 2, 2)))
        except Exception:
            _logger.exception("quality_check_failed")
            found |= _all(fine, "failed", "not_decoded")
            fine = []
            if not slow:
                return found, True
    try:
        raw = _decode(run, source, start, duration is None, bool(slow), feed)
    except _FailedError as exc:
        return found | _all(slow + fine, "failed", str(exc)), True
    except _TooLongError:
        return found | _all(slow + fine, "unknown", "too_long"), True
    # Each kind is guarded on its own: a fault in one method does not fail the other.
    if feed is not None:
        try:
            found |= _heard(feed, start, audio.lossless, fine)
        except Exception:
            _logger.exception("quality_check_failed")
            found |= _all(fine, "failed", "not_decoded")
        # Nothing of it is held while the key program runs.
        del feed
    if not slow:
        return found, True
    seconds = len(raw) / 2 / RATE
    if not seconds:
        return found | _all(slow, "failed", "not_decoded"), True
    if seconds < _SHORTEST:
        return found | _all(slow, "unknown", "too_short"), True
    part = {"from": round(start, 1), "seconds": round(seconds, 1)}

    def made(measure: str, reading: dict[str, Any]) -> None:
        reading.setdefault("detail", {}).update(part)
        found[measure] = reading

    try:
        samples = np.frombuffer(raw, "<i2").astype("f4") / 32768
        run.tick()
        if "tempo" in slow:
            made("tempo", _read_tempo(samples))
        if "key" not in slow:
            return found, True
        run.tick()
        own = key(samples)
        # Nothing but the one copy the key program is given is held while it runs.
        del samples
        sound = _wav(raw)
        del raw
        try:
            made("key", _read_key(run, sound, own))
        except _KeyProgramMissingError:
            found |= _all(["key"], "unavailable", "no_key_program")
        except _FailedError as exc:
            made("key", {"status": "failed", "reason": str(exc)})
    except (JobAborted, JobFailed, SQLAlchemyError):
        raise
    except Exception:
        _logger.exception("measurement_failed")
        found |= _all([m for m in slow if m not in found], "failed", "not_decoded")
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
                or_(states.current_method(AudioAnalysis), states.current_quality(AudioAnalysis)),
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
    took_ms: int | None = None,
    timed: frozenset[str] = frozenset(),
) -> None:
    """Store what was found. ``timed`` are the measures the decoding was for."""
    with run.factory.begin() as session:
        current = session.scalar(select(File.current_revision_id).where(File.id == file_id))
        if current != revision_id:
            return
        for measure, reading in found.items():
            algorithm, version = (METHODS | quality.METHODS)[measure]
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
                took_ms=took_ms if measure in timed else None,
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


def _ruled_out(duration: float | None, measures: list[str]) -> Readings:
    """What the length alone settles, without opening the audio."""
    if duration is None:
        return {}
    if duration > _LONGEST:
        return _all(measures, "unknown", "too_long")
    found: Readings = {}
    if duration < _SHORTEST:
        found |= _all([m for m in measures if m in states.FIELDS], "unknown", "too_short")
    if duration < quality.SHORTEST:
        found |= _all([m for m in measures if m in quality.METHODS], "unknown", "too_quiet")
    return found


def _track(run: _Run, file_id: UUID, revision_id: UUID, measures: list[str]) -> None:
    started = time.monotonic()

    def resolve() -> tuple[ResolvedFile, _Audio]:
        with run.factory() as session:
            source = resolve_library_file(session, file_id=file_id, settings=run.settings)
            told = session.execute(
                select(
                    FileRevision.duration_seconds,
                    FileRevision.sample_rate_hz,
                    FileRevision.channels,
                    FileRevision.lossless,
                ).where(FileRevision.id == source.revision_id)
            ).one()
            return source, _Audio(
                told.duration_seconds,
                told.sample_rate_hz,
                told.channels,
                told.lossless is True,
            )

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
        source, audio = resolve()
    except (MediaUnavailable, OSError):
        _require_library(run)
        _save(run, file_id, revision_id, None, _all(measures, "failed", "not_opened"))
        return
    if source.revision_id != revision_id:
        return

    audio_key, timed = None, frozenset[str]()
    try:
        found = _ruled_out(audio.duration, measures)
        left = [m for m in measures if m not in found]
        if left:
            try:
                payload = extract_payload(
                    source.path, source.container, file_size=source.size_bytes
                )
                audio_key = f"{payload.comparison_domain}:{payload.digest}"
            except (PayloadUncertainError, PayloadUnsupportedError):
                pass
            if audio_key is not None:
                found |= _reused(run, audio_key, left)
            left = [m for m in measures if m not in found]
            if left:
                measured, decoded = _measure(run, source, audio, left)
                found |= measured
                timed = frozenset(measured) if decoded else timed
    except (JobAborted, JobFailed, SQLAlchemyError):
        raise
    except OSError:
        found = _all(measures, "failed", "not_opened")
    except Exception:
        # One file must not stop the run, then stop it again every time it carries on.
        _logger.exception("measurement_failed", file_id=str(file_id))
        found = _all(measures, "failed", "not_decoded")
    try:
        after, _audio = resolve()
    except (MediaUnavailable, OSError):
        _require_library(run)
        return
    if any(reading["status"] == "failed" for reading in found.values()):
        _require_library(run)
    if after.revision_id != revision_id:
        return
    took = round((time.monotonic() - started) * 1000) if timed else None
    _save(run, file_id, revision_id, audio_key, found, took, timed)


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
        stage = _STAGES.get(what, STAGE)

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
                context.checkpoint(current=done, total=total, stage=stage)

        run = _Run(
            settings=settings,
            factory=factory,
            library_id=library_id,
            program=capabilities.keyfinder.version,
            key_available=key_available,
            tick=tick,
        )
        context.checkpoint(current=done, total=total, stage=stage)
        try:
            with factory.begin() as session:
                check_mount_identity(session, library_id, Path(settings.music_dir))
        except MountIdentityChangedError as exc:
            raise JobFailed(NO_FOLDER, retryable=False) from exc
        _require_library(run)
        for (file_id, revision_id), measures in tracks.items():
            tick()
            if context.others_waiting():
                context.checkpoint(current=done, total=total)
                raise GaveWay("other work is waiting")
            _track(run, file_id, revision_id, measures)
            done += 1
        context.checkpoint(current=total, total=total, stage="Measured")

        # From the readings, since the run may have been carried out in pieces.
        def files(*where: Any) -> Any:
            return select(func.count(func.distinct(source.c.file_id))).where(covered, *where)

        result: dict[str, object] = {}
        with factory() as session:
            favour_hash_joins(session)
            if what != "quality":
                counts: dict[str, int] = dict(
                    session.execute(
                        select(source.c.state, func.count(func.distinct(source.c.file_id)))
                        .where(covered, source.c.measure.in_(states.FIELDS))
                        .group_by(source.c.state)
                    ).all()
                )
                result = {name: counts.get(name, 0) for name in ("clear", "check", "unknown")}
            if what in _STAGES:
                result["signs"] = session.scalar(
                    files(source.c.measure == "clipping", source.c.state == "sign")
                )
            result["failed"] = session.scalar(files(source.c.state == "failed"))
        return result

    return handle
