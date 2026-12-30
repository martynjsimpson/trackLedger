"""What is measured from the audio: figures, the tracks, and starting a run.

Every count comes from :mod:`~trackledger.measurement.states`, which the lists and
the job read too.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select

from trackledger.analysis.capabilities import Capability, capability_report
from trackledger.api.admission import admission_lock, pending_job
from trackledger.api.deps import OwnerDep, SessionDep, SettingsDep
from trackledger.api.metadata_routes import file_rows, refused, search_terms, searched
from trackledger.api.planning_routes import current_library
from trackledger.jobs.queue import enqueue
from trackledger.measurement import quality, states
from trackledger.measurement.job import NO_DECODER
from trackledger.measurement.tempo_key import KEYS, relative
from trackledger.persistence.catalogue import File, FileTags
from trackledger.persistence.measurement import AudioAnalysis
from trackledger.persistence.models import JobKind
from trackledger.planning.conflicts import favour_hash_joins, is_one_of

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from trackledger.config import Settings

__all__ = ["ALREADY_MEASURING", "audio_router"]

audio_router = APIRouter(tags=["audio"])

ALREADY_MEASURING: Final = "Tracks are already being measured."
#: Below every other job: measuring gives way to all of them.
_PRIORITY: Final = -10
#: Tracks to have timed before a duration is estimated, and how many it is taken from.
_TIMED_AT_LEAST, _TIMED_FROM = 20, 200
#: How far apart two tempos may be and still be the same one.
_SAME_TEMPO: Final = 0.04

_State = Literal["not_measured", "clear", "check", "unknown", "failed", "unavailable"]


class MeasurementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    what: Literal["missing", "tagged", "quality", "all"]
    retry_failed: bool = False


def _programs(settings: Settings) -> tuple[bool, bool, dict[str, Any]]:
    """Whether tempo and key can be measured, and why not."""
    found = capability_report(settings.ffmpeg_path, settings.fpcalc_path, settings.keyfinder_path)
    decoder = found.available(Capability.DECODE_AUDIO)
    key = decoder and found.available(Capability.MEASURE_KEY)
    why_not = None
    if not key:
        why_not = found.reason_unavailable(Capability.MEASURE_KEY) if decoder else NO_DECODER
    return (
        decoder,
        key,
        {
            "tempo": {"available": decoder, "detail": None if decoder else NO_DECODER},
            "key": {"available": key, "detail": why_not},
        },
    )


def _tracks(session: Session, source: Any, *where: Any) -> int:
    query = select(func.count(func.distinct(source.c.file_id))).where(*where)
    return session.scalar(query) or 0


def _seconds_each(
    session: Session, library_id: uuid.UUID, measures: dict[str, Any]
) -> float | None:
    latest = (
        select(func.max(AudioAnalysis.took_ms).label("took_ms"))
        .where(
            AudioAnalysis.library_id == library_id,
            AudioAnalysis.measure.in_(measures),
            AudioAnalysis.took_ms.is_not(None),
        )
        .group_by(AudioAnalysis.revision_id)
        .order_by(func.max(AudioAnalysis.measured_at).desc())
        .limit(_TIMED_FROM)
        .subquery()
    )
    count, mean = session.execute(select(func.count(), func.avg(latest.c.took_ms))).one()
    return None if count < _TIMED_AT_LEAST else float(mean) / 1000


def _near(found: float, expected: float) -> bool:
    return abs(found - expected) <= _SAME_TEMPO * expected


def _number(tag: str) -> float | None:
    try:
        number = float(tag.strip().replace(",", "."))
    except ValueError:
        return None
    return number if 0 < number < 1000 else None


def _compare(measure: str, tag: str, value: str | None) -> str | None:
    """How a reading stands against the owner's tag, or None where the tag cannot be read."""
    if measure == "tempo":
        tagged = _number(tag)
        if tagged is None:
            return None
        if value is None:
            return "unknown"
        found = float(value)
        if _near(found, tagged):
            return "same"
        if _near(found, tagged * 2) or _near(found, tagged / 2):
            return "half_or_double"
        return "different"
    named = states.key_of(tag)
    if named is None:
        return None
    if value is None:
        return "unknown"
    index = KEYS.index(value)
    if index == named:
        return "same"
    return "related" if relative(index) == named else "different"


def _comparison(session: Session, library_id: uuid.UUID, key_available: bool) -> dict[str, Any]:
    source, sampled = states.within(library_id, "tagged")
    total = _tracks(session, source, sampled)
    left = _tracks(
        session,
        source,
        sampled,
        states.to_do(source, key_available=key_available, retry_failed=False),
    )
    counts = {
        "tempo": dict.fromkeys(("same", "half_or_double", "different", "unknown"), 0),
        "key": dict.fromkeys(("same", "related", "different", "unknown"), 0),
    }
    for row in session.execute(
        select(source.c.measure, FileTags.bpm, FileTags.musical_key, AudioAnalysis.value)
        .join(FileTags, FileTags.revision_id == source.c.revision_id)
        .join(
            AudioAnalysis,
            (AudioAnalysis.revision_id == source.c.revision_id)
            & (AudioAnalysis.measure == source.c.measure),
        )
        .where(sampled, source.c.state.not_in(("not_measured", "unavailable")))
    ):
        tag = row.bpm if row.measure == "tempo" else row.musical_key
        outcome = _compare(row.measure, tag, row.value)
        if outcome is not None:
            counts[row.measure][outcome] += 1
    return {"tracks": total, "compared": total - left, **counts}


@audio_router.get("/audio/summary")
def audio_summary(session: SessionDep, settings: SettingsDep, _owner: OwnerDep) -> dict[str, Any]:
    library = current_library(session)
    decoder, key_available, programs = _programs(settings)
    favour_hash_joins(session)
    source = states.readings(library.id)
    counts = dict.fromkeys(states.STATES, 0)
    counts.update(
        session.execute(
            select(source.c.state, func.count(func.distinct(source.c.file_id))).group_by(
                source.c.state
            )
        ).all()
    )
    to_measure = _tracks(
        session,
        source,
        states.to_do(source, key_available=key_available, retry_failed=False),
    )
    each = _seconds_each(session, library.id, states.FIELDS)
    checks = states.quality_readings(library.id)
    to_check = _tracks(
        session, checks, states.to_do(checks, key_available=key_available, retry_failed=False)
    )
    each_check = _seconds_each(session, library.id, quality.METHODS)
    job = pending_job(session, library.id, JobKind.AUDIO_MEASUREMENT.value)
    return {
        "programs": programs,
        "counts": counts,
        "to_measure": to_measure,
        "seconds": None if each is None else round(to_measure * each),
        "job": None
        if job is None
        else {
            "job_id": str(job.id),
            "state": job.state,
            "what": job.payload["what"],
            "current": job.progress_current,
            "total": job.progress_total,
            "stage": job.progress_stage,
        },
        "tagged": _comparison(session, library.id, key_available),
        "quality": {
            "available": decoder,
            "detail": None if decoder else NO_DECODER,
            "to_check": to_check,
            "seconds": None if each_check is None else round(to_check * each_check),
            **states.quality_counts(session, library.id),
        },
    }


@audio_router.get("/audio/tracks")
def audio_tracks(
    session: SessionDep,
    _owner: OwnerDep,
    state: _State | None = None,
    search: Annotated[str | None, Query(max_length=256)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    """Tracks with a blank BPM or key. ``tempo`` or ``key`` is null where it is not blank."""
    library = current_library(session)
    terms = search_terms(search)
    favour_hash_joins(session)
    source = states.readings(library.id)
    matched = select(source.c.file_id)
    if state is not None:
        matched = matched.where(source.c.state == state)
    query = select(File.id).where(File.id.in_(matched))
    if terms:
        query = searched(query, terms)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    ids = list(
        session.scalars(
            query.order_by(File.relative_path, File.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    wanted = set(
        session.execute(
            select(source.c.file_id, source.c.measure).where(is_one_of(source.c.file_id, ids))
        ).all()
    )
    favour_hash_joins(session, on=False)
    rows = file_rows(session, library, ids, dict.fromkeys(ids, ("", None)))
    revisions = [uuid.UUID(row["revision_id"]) for row in rows]
    tags = {
        found.revision_id: found
        for found in session.execute(
            select(FileTags.revision_id, FileTags.bpm, FileTags.musical_key).where(
                FileTags.revision_id.in_(revisions)
            )
        )
    }
    read = {
        (found.revision_id, found.measure): found
        for found in session.scalars(
            select(AudioAnalysis).where(AudioAnalysis.revision_id.in_(revisions))
        )
    }
    for file_id, revision_id, row in zip(ids, revisions, rows, strict=True):
        for unused in ("state", "reason", "looked_up_at", "best"):
            del row[unused]
        tag = tags.get(revision_id)
        row["bpm"] = None if tag is None else tag.bpm
        row["musical_key"] = None if tag is None else tag.musical_key
        for measure in states.FIELDS:
            row[measure] = (
                states.shown(read.get((revision_id, measure)), measure)
                if (file_id, measure) in wanted
                else None
            )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
        "files": rows,
    }


@audio_router.post("/audio/measurements", status_code=status.HTTP_202_ACCEPTED, response_model=None)
def start_measuring(
    body: MeasurementRequest,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    _owner: OwnerDep,
) -> dict[str, str] | JSONResponse:
    library = current_library(session)
    decoder, key_available, _programs_found = _programs(settings)
    if not decoder:
        return refused(request, "no_decoder", NO_DECODER)
    admission_lock(session, library.id)
    if pending_job(session, library.id, JobKind.AUDIO_MEASUREMENT.value):
        return refused(request, "already_measuring", ALREADY_MEASURING)
    favour_hash_joins(session)
    source, covered = states.within(library.id, body.what)
    left = states.to_do(source, key_available=key_available, retry_failed=body.retry_failed)
    if not _tracks(session, source, covered, left):
        return refused(request, "nothing_to_measure", "There is nothing to measure.")
    job = enqueue(
        session,
        kind=JobKind.AUDIO_MEASUREMENT.value,
        pool="analysis",
        priority=_PRIORITY,
        payload={
            "library_id": str(library.id),
            "what": body.what,
            "retry_failed": body.retry_failed,
        },
    )
    session.commit()
    return {"job_id": str(job.id)}
