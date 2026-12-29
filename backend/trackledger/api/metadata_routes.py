"""Metadata provider consent, lookups and what they found (ADR-0055, ADR-0058).

Counts, lists and the detail all read one definition of a file's state. Only
choosing what to look up reads the approved catalogue, which takes seconds.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, insert, literal, or_, select

from trackledger.api.admission import pending_job
from trackledger.api.catalogue_routes import (
    SelectionRequest,
    escape_like,
    selection_query,
    split_search_terms,
)
from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.api.planning_routes import current_library
from trackledger.enrichment import question, results
from trackledger.enrichment.results import State
from trackledger.jobs import queue
from trackledger.media.resolution import playable
from trackledger.persistence.catalogue import File, FileRevision, FileTags
from trackledger.persistence.enrichment import (
    MetadataCandidate,
    MetadataLookupItem,
    MetadataResult,
    ProviderConsent,
)
from trackledger.persistence.library import resolve_library
from trackledger.persistence.models import JobKind
from trackledger.planning import projection
from trackledger.planning.conflicts import favour_hash_joins, is_one_of
from trackledger.providers.gate import INTERVAL, is_enabled
from trackledger.providers.musicbrainz import MusicBrainz, recording_url

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from trackledger.persistence.catalogue import Library

__all__ = ["lookup_refusal", "metadata_router"]

metadata_router = APIRouter(tags=["metadata"])

_PROVIDER = MusicBrainz.key
_MAX_PAGE_SIZE = 200
_LOOKUP_ATTEMPTS = 5


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConsentRequest(_Body):
    enabled: bool


class FileScope(_Body):
    scope: Literal["file"]
    file_id: uuid.UUID


class FilterScope(_Body):
    scope: Literal["filter"]
    filter: SelectionRequest


class StateScope(_Body):
    scope: Literal["state"]
    state: State


LookupRequest = Annotated[FileScope | FilterScope | StateScope, Field(discriminator="scope")]


def _refused(request: Request, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "code": code,
            "message": message,
            "correlation_id": getattr(request.state, "correlation_id", None),
        },
    )


def lookup_refusal(session: Session, library_id: uuid.UUID) -> tuple[str, str] | None:
    """Why a lookup may not be queued now, as ``(code, message)``.

    Takes a lock that lasts until the caller's transaction ends, so enqueue and
    commit in that same transaction.
    """
    session.execute(
        select(
            func.pg_advisory_xact_lock(func.hashtextextended(f"metadata-lookup:{library_id}", 0))
        )
    )
    if pending_job(session, library_id, JobKind.METADATA_LOOKUP.value) is not None:
        return "lookup_running", "A lookup is already running."
    if not is_enabled(session, _PROVIDER):
        return "provider_off", "MusicBrainz is turned off."
    return None


def _provider(session: Session) -> dict[str, Any]:
    consent = session.get(ProviderConsent, _PROVIDER)
    return {
        "key": _PROVIDER,
        "name": MusicBrainz.name,
        "enabled": consent is not None and consent.enabled,
        "changed_at": None if consent is None else consent.changed_at,
    }


@metadata_router.get("/metadata/summary")
def summary(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = resolve_library(session)
    counted = {state.value: 0 for state in State}
    lookup = None
    if library is not None:
        favour_hash_joins(session)
        counted = results.counts(session, library.id)
        job = pending_job(session, library.id, JobKind.METADATA_LOOKUP.value)
        if job is not None:
            lookup = {
                "job_id": str(job.id),
                "state": job.state,
                "done": job.progress_current or 0,
                "total": job.progress_total or job.payload.get("files", 0),
                "stage": job.progress_stage,
            }
    return {"provider": _provider(session), "counts": counted, "lookup": lookup}


@metadata_router.put("/metadata/providers/{provider}")
def set_consent(
    provider: str, body: ConsentRequest, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any]:
    """Turn a provider on or off. Off stops a running lookup at its next request."""
    if provider != _PROVIDER:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such provider.")
    consent = session.get(ProviderConsent, provider, with_for_update=True)
    if consent is None:
        session.add(ProviderConsent(provider=provider, enabled=body.enabled))
    elif consent.enabled != body.enabled:
        consent.enabled = body.enabled
        consent.changed_at = func.now()
    session.commit()
    return _provider(session)


def _chosen(session: Session, library: Library, body: LookupRequest) -> tuple[Any, int]:
    """The eligible files of ``body``'s scope, and how many in it are not eligible.

    Returns ``(rows of enrichment_selection as a subquery, skipped)``.
    """
    applied = None
    if isinstance(body, FileScope):
        if session.scalar(select(File.id).where(File.id == body.file_id)) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such file.")
        ids = [body.file_id]
    elif isinstance(body, FilterScope):
        query, applied = selection_query(session, body.filter)
        ids = list(session.scalars(query))
    else:
        favour_hash_joins(session)
        source = results.states(library.id)
        ids = list(
            session.scalars(select(source.c.file_id).where(source.c.state == body.state.value))
        )
    selection = projection.enrichment_selection(session, library.id, applied=applied).where(
        is_one_of(File.id, ids)
    )
    chosen = selection.subquery()
    eligible = session.scalar(select(func.count()).select_from(chosen)) or 0
    return chosen, len(ids) - eligible


@metadata_router.post("/metadata/lookups/preview")
def preview_lookup(body: LookupRequest, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """How many tracks and questions a lookup would be. Sends nothing."""
    library = current_library(session)
    chosen, skipped = _chosen(session, library, body)
    rows = session.execute(
        select(chosen.c.artist, chosen.c.title, FileRevision.duration_seconds).outerjoin(
            FileRevision, FileRevision.id == chosen.c.revision_id
        )
    ).all()
    questions = len(
        {
            (row.artist, row.title, question.rounded_duration(row.duration_seconds))
            for row in rows
            if row.artist and row.title
        }
    )
    return {
        "files": len(rows),
        "skipped": skipped,
        "questions": questions,
        "seconds": round(questions * INTERVAL),
    }


@metadata_router.post(
    "/metadata/lookups", status_code=status.HTTP_202_ACCEPTED, response_model=None
)
def start_lookup(
    body: LookupRequest, request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    refusal = lookup_refusal(session, library.id)
    if refusal is not None:
        return _refused(request, *refusal)
    chosen, _skipped = _chosen(session, library, body)
    run_id = uuid.uuid4()
    session.execute(
        insert(MetadataLookupItem).from_select(
            ["run_id", "file_id", "library_id"],
            select(
                literal(run_id, MetadataLookupItem.run_id.type),
                chosen.c.file_id,
                literal(library.id, MetadataLookupItem.library_id.type),
            ),
        )
    )
    files = session.scalar(select(func.count()).where(MetadataLookupItem.run_id == run_id)) or 0
    if not files:
        return _refused(request, "nothing_to_look_up", "There are no tracks to look up.")
    job = queue.enqueue(
        session,
        kind=JobKind.METADATA_LOOKUP.value,
        pool="metadata",
        payload={"library_id": str(library.id), "run_id": str(run_id), "files": files},
        max_attempts=_LOOKUP_ATTEMPTS,
    )
    job_id = str(job.id)
    session.commit()
    return {"job_id": job_id, "state": "queued", "files": files}


def _file_rows(
    session: Session, library: Library, ids: list[uuid.UUID], states: dict[uuid.UUID, str]
) -> list[dict[str, Any]]:
    """The listed files, in the order of ``ids``."""
    if not ids:
        return []
    found = {
        file.id: (file, revision, tags, result)
        for file, revision, tags, result in session.execute(
            select(File, FileRevision, FileTags, MetadataResult)
            .outerjoin(FileRevision, FileRevision.id == File.current_revision_id)
            .outerjoin(FileTags, FileTags.revision_id == FileRevision.id)
            .outerjoin(MetadataResult, MetadataResult.file_id == File.id)
            .where(File.id.in_(ids))
        )
    }
    best = {
        candidate.file_id: candidate
        for candidate in session.scalars(
            select(MetadataCandidate).where(
                MetadataCandidate.file_id.in_(ids), MetadataCandidate.position == 0
            )
        )
    }
    rows = []
    for file_id in ids:
        file, revision, tags, result = found[file_id]
        candidate = best.get(file_id)
        row: dict[str, Any] = {
            "file_id": str(file.id),
            "relative_path": file.relative_path,
            "revision_id": None if revision is None else str(revision.id),
            "playable": playable(file, revision, library),
            "artist": None if tags is None else tags.artist,
            "title": None if tags is None else tags.title,
            "album": None if tags is None else tags.album,
        }
        for name in (
            "duration_seconds",
            "container",
            "audio_codec",
            "codec",
            "lossless",
            "bitrate_bps",
            "bitrate_mode",
            "bit_depth",
            "sample_rate_hz",
        ):
            row[name] = None if revision is None else getattr(revision, name)
        row |= {
            "state": states[file_id],
            "reason": None if result is None else result.reason,
            "looked_up_at": None if result is None else result.looked_up_at,
            "best": None
            if candidate is None
            else {
                "title": candidate.title,
                "artist": _credit(candidate.artist_credit),
                "version": candidate.version,
            },
        }
        rows.append(row)
    return rows


def _credit(credit: list[dict[str, Any]]) -> str:
    return "".join(part["name"] + part["joinphrase"] for part in credit)


@metadata_router.get("/metadata/files")
def list_files(
    session: SessionDep,
    _owner: OwnerDep,
    state: State,
    search: Annotated[str | None, Query(max_length=256)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=_MAX_PAGE_SIZE)] = 50,
) -> dict[str, Any]:
    library = resolve_library(session)
    try:
        terms = split_search_terms(search or "")
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    total, ids, rows = 0, [], []
    if library is not None:
        favour_hash_joins(session)
        source = results.states(library.id)
        query = (
            select(File.id)
            .join(source, source.c.file_id == File.id)
            .where(source.c.state == state.value)
        )
        if terms:
            query = query.outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
            fields = (
                FileTags.artist_normalised,
                FileTags.title_normalised,
                FileTags.album_normalised,
                File.normalised_path,
            )
            for term in terms:
                pattern = f"%{escape_like(term)}%"
                query = query.where(or_(*(field.like(pattern, escape="/") for field in fields)))
        total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
        ids = list(
            session.scalars(
                query.order_by(File.relative_path, File.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        favour_hash_joins(session, on=False)
        rows = _file_rows(session, library, ids, dict.fromkeys(ids, state.value))
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
        "files": rows,
    }


@metadata_router.get("/metadata/files/{file_id}")
def get_file(file_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = current_library(session)
    favour_hash_joins(session)
    source = results.states(library.id, file_id=file_id)
    state = session.scalar(select(source.c.state))
    if state is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such file.")
    favour_hash_joins(session, on=False)
    (file,) = _file_rows(session, library, [file_id], {file_id: state})
    result = session.get(MetadataResult, file_id)
    candidates = session.scalars(
        select(MetadataCandidate)
        .where(MetadataCandidate.file_id == file_id)
        .order_by(MetadataCandidate.position)
    )
    return {
        "file": file,
        "state": state,
        "status": None if result is None else result.status,
        "reason": file["reason"],
        "looked_up_at": file["looked_up_at"],
        "current": {name: file[name] for name in ("artist", "title", "album", "duration_seconds")},
        "asked": None
        if result is None
        else {
            "artist": result.asked_artist,
            "title": result.asked_title,
            "duration_seconds": result.asked_duration_seconds,
        },
        "candidates": [
            {
                column.key: getattr(candidate, column.key)
                for column in MetadataCandidate.__table__.columns
                if column.key != "file_id"
            }
            | {
                "artist": _credit(candidate.artist_credit),
                "url": recording_url(candidate.recording_id),
            }
            for candidate in candidates
        ],
    }
