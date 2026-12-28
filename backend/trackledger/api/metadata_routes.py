"""Metadata provider consent, lookups, what they found and the owner's answers.

Counts, lists and the detail all read one definition of a file's state. Only
choosing what to look up reads the approved catalogue, which takes seconds.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, func, insert, literal, or_, select
from sqlalchemy.dialects.postgresql import distinct_on

from trackledger.api.admission import pending_job
from trackledger.api.catalogue_routes import (
    SelectionRequest,
    escape_like,
    selection_query,
    split_search_terms,
)
from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.api.planning_routes import current_library
from trackledger.enrichment import answers, question, results
from trackledger.enrichment.matching import credit
from trackledger.enrichment.results import State
from trackledger.jobs import queue
from trackledger.media.resolution import playable
from trackledger.persistence.catalogue import File, FileRevision, FileTags
from trackledger.persistence.enrichment import (
    MetadataAcceptPreview,
    MetadataAcceptPreviewItem,
    MetadataCandidate,
    MetadataDecision,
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
    from collections.abc import Callable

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

_TagField = Literal[
    "artist",
    "title",
    "genre",
    "bpm",
    "musical_key",
    "comment",
    "album",
    "album_artist",
    "year",
    "track_number",
    "disc_number",
]


class ChosenFields(_Body):
    artist: Literal["fill", "replace"] | None = None
    title: Literal["fill", "replace"] | None = None


class _Answer(_Body):
    revision_id: uuid.UUID


class Accept(_Answer):
    answer: Literal["accept"]
    recording_id: uuid.UUID
    fields: ChosenFields = ChosenFields()


class Reject(_Answer):
    answer: Literal["reject"]
    recording_id: uuid.UUID


class NoneRight(_Answer):
    answer: Literal["none"]


class TypedValue(_Answer):
    answer: Literal["value"]
    field: _TagField
    value: Annotated[str, Field(max_length=10_000)]


class Lock(_Answer):
    answer: Literal["lock"]
    field: _TagField


AnswerRequest = Annotated[
    Accept | Reject | NoneRight | TypedValue | Lock, Field(discriminator="answer")
]


class StillRightRequest(_Answer):
    pass


class AcceptPreviewRequest(_Body):
    search: Annotated[str | None, Field(max_length=256)] = None
    respell: list[Literal["artist", "title"]] = []


class AcceptConfirmRequest(_Body):
    expected_count: Annotated[int, Field(ge=0)]


def _refused(
    request: Request, code: str, message: str, status_code: int = status.HTTP_409_CONFLICT
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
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


def _shown(session: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, Any]]:
    """What a list shows beside each file: the accepted recording, else the best offered."""
    decision, candidate = MetadataDecision, MetadataCandidate
    offered = session.execute(
        select(candidate.file_id, candidate.title, candidate.artist_credit, candidate.version)
        .where(
            candidate.file_id.in_(ids),
            ~select(decision.id)
            .where(
                decision.file_id == candidate.file_id,
                decision.kind == "reject",
                decision.recording_id == candidate.recording_id,
                decision.revoked_at.is_(None),
            )
            .exists(),
        )
        .order_by(candidate.file_id, candidate.position)
        .ext(distinct_on(candidate.file_id))
    )
    found = {
        row.file_id: {
            "title": row.title,
            "artist": credit(row.artist_credit),
            "version": row.version,
        }
        for row in offered
    }
    for file_id, snapshot in session.execute(
        select(decision.file_id, decision.snapshot).where(
            decision.file_id.in_(ids),
            decision.kind == "match",
            decision.recording_id.is_not(None),
            decision.revoked_at.is_(None),
        )
    ):
        found[file_id] = {
            "title": snapshot["title"],
            "artist": credit(snapshot["artist_credit"]),
            "version": snapshot["version"],
        }
    return found


def _file_rows(
    session: Session,
    library: Library,
    ids: list[uuid.UUID],
    states: dict[uuid.UUID, tuple[str, str | None]],
) -> list[dict[str, Any]]:
    """The listed files, in the order of ``ids``; ``states`` holds state and reason."""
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
    best = _shown(session, ids)
    rows = []
    for file_id in ids:
        file, revision, tags, result = found[file_id]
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
        state, reason = states[file_id]
        row |= {
            "state": state,
            "reason": reason,
            "looked_up_at": None if result is None else result.looked_up_at,
            "best": best.get(file_id),
        }
        rows.append(row)
    return rows


def _terms(search: str | None) -> list[str]:
    try:
        return split_search_terms(search or "")
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


def _in_state(library_id: uuid.UUID, state: State, terms: list[str]) -> Any:
    """The ids of the files in ``state`` that match the search."""
    source = results.states(library_id)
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
    return query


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
    terms = _terms(search)
    total, ids, rows = 0, [], []
    if library is not None:
        favour_hash_joins(session)
        query = _in_state(library.id, state, terms)
        total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
        ids = list(
            session.scalars(
                query.order_by(File.relative_path, File.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        source = results.states(library.id)
        reasons = dict(
            session.execute(
                select(source.c.file_id, source.c.reason).where(is_one_of(source.c.file_id, ids))
            ).all()
        )
        favour_hash_joins(session, on=False)
        rows = _file_rows(
            session,
            library,
            ids,
            {file_id: (state.value, reasons[file_id]) for file_id in ids},
        )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
        "files": rows,
    }


def _answers(
    session: Session, file_id: uuid.UUID, revision_id: uuid.UUID | None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``(the answers in force, the last 20 answers given)``."""

    def described(row: MetadataDecision) -> dict[str, Any]:
        snapshot = row.snapshot
        return {
            "id": str(row.id),
            "recording_id": None if row.recording_id is None else str(row.recording_id),
            "title": None if snapshot is None else snapshot["title"],
            "artist": None if snapshot is None else credit(snapshot["artist_credit"]),
            "decided_at": row.decided_at,
        }

    def url(row: MetadataDecision) -> str | None:
        return None if row.snapshot is None else row.snapshot["url"]

    rows = session.scalars(
        select(MetadataDecision)
        .where(MetadataDecision.file_id == file_id)
        .order_by(MetadataDecision.decided_at.desc(), MetadataDecision.id)
    ).all()
    active: dict[str, Any] = {"match": None, "rejected": [], "fields": {}}
    for row in rows:
        if row.revoked_at is not None:
            continue
        stale = row.revision_id != revision_id
        if row.kind == "match":
            active["match"] = described(row) | {
                "provider": row.provider,
                "url": url(row),
                "fields": row.fields,
                "source": row.source,
                "needs_look": stale,
            }
        elif row.kind == "reject":
            active["rejected"].append(described(row) | {"url": url(row)})
        else:
            active["fields"][row.subject] = {
                "id": str(row.id),
                "locked": row.locked,
                "value": row.value,
                "needs_look": stale and row.value is not None,
                "decided_at": row.decided_at,
            }
    history = [
        described(row)
        | {
            "kind": row.kind,
            "subject": row.subject,
            "value": row.value,
            "locked": row.locked,
            "fields": row.fields,
            "source": row.source,
            "revoked_at": row.revoked_at,
            "revoke_reason": row.revoke_reason,
        }
        for row in rows[:20]
    ]
    return active, history


def _file_detail(session: Session, library: Library, file_id: uuid.UUID) -> dict[str, Any]:
    favour_hash_joins(session)
    source = results.states(library.id, file_id=file_id)
    found = session.execute(select(source.c.state, source.c.reason)).first()
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such file.")
    state, reason = found
    favour_hash_joins(session, on=False)
    (file,) = _file_rows(session, library, [file_id], {file_id: (state, reason)})
    result = session.get(MetadataResult, file_id)
    candidates = session.scalars(
        select(MetadataCandidate)
        .where(MetadataCandidate.file_id == file_id)
        .order_by(MetadataCandidate.position)
    ).all()
    tags = projection.projected_tags(session, library.id, file_id, projection.View.OBSERVED)
    revision_id = None if file["revision_id"] is None else uuid.UUID(file["revision_id"])
    active, history = _answers(session, file_id, revision_id)
    rejected = {row["recording_id"] for row in active["rejected"]}
    approved: dict[str, str | None] = {}
    if candidates and any(not (tags[name] or "").strip() for name in ("artist", "title")):
        approved = projection.projected_tags(session, library.id, file_id, projection.View.APPROVED)

    def offer(name: str, value: str) -> dict[str, Any]:
        compared = answers.compared(tags[name], value)
        return {
            "value": value,
            "compared": compared,
            "approved": approved.get(name) if compared == "blank" else None,
        }

    return {
        "file": file,
        "revision_id": file["revision_id"],
        "state": state,
        "status": None if result is None else result.status,
        "reason": reason,
        "looked_up_at": file["looked_up_at"],
        "current": tags | {"duration_seconds": file["duration_seconds"]},
        "asked": None
        if result is None
        else {
            "artist": result.asked_artist,
            "title": result.asked_title,
            "duration_seconds": result.asked_duration_seconds,
        },
        "answers": active,
        "history": history,
        "candidates": [
            {
                column.key: getattr(candidate, column.key)
                for column in MetadataCandidate.__table__.columns
                if column.key != "file_id"
            }
            | {
                "artist": credit(candidate.artist_credit),
                "url": recording_url(candidate.recording_id),
                "rejected": str(candidate.recording_id) in rejected,
                "offer": {
                    "artist": offer("artist", credit(candidate.artist_credit)),
                    "title": offer("title", candidate.title),
                },
            }
            for candidate in candidates
        ],
    }


@metadata_router.get("/metadata/files/{file_id}")
def get_file(file_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    return _file_detail(session, current_library(session), file_id)


def _answered(
    request: Request,
    session: Session,
    library: Library,
    file_id: uuid.UUID,
    write: Callable[[], None],
) -> dict[str, Any] | JSONResponse:
    """Do one write and return the file as it now stands."""
    try:
        write()
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except answers.AnswerRefusedError as exc:
        session.rollback()
        return _refusal(request, exc)
    session.commit()
    return _file_detail(session, library, file_id)


def _refusal(request: Request, exc: answers.AnswerRefusedError) -> JSONResponse:
    code = status.HTTP_422_UNPROCESSABLE_CONTENT if exc.invalid else status.HTTP_409_CONFLICT
    return _refused(request, exc.code, exc.message, code)


@metadata_router.post("/metadata/files/{file_id}/answers", response_model=None)
def answer(
    file_id: uuid.UUID,
    body: AnswerRequest,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    about = (session, library.id, file_id, body.revision_id)

    def write() -> None:
        match body:
            case Accept():
                chosen = body.fields.model_dump(exclude_none=True)
                answers.accept(*about, body.recording_id, chosen)
            case Reject():
                answers.reject(*about, body.recording_id)
            case NoneRight():
                answers.no_match(*about)
            case TypedValue():
                answers.type_value(*about, body.field, body.value)
            case Lock():
                answers.lock(*about, body.field)

    return _answered(request, session, library, file_id, write)


@metadata_router.post("/metadata/files/{file_id}/answers/{answer_id}/undo", response_model=None)
def undo_answer(
    file_id: uuid.UUID,
    answer_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    return _answered(
        request,
        session,
        library,
        file_id,
        lambda: answers.undo(session, library.id, file_id, answer_id),
    )


@metadata_router.post(
    "/metadata/files/{file_id}/answers/{answer_id}/still-right", response_model=None
)
def confirm_answer(
    file_id: uuid.UUID,
    answer_id: uuid.UUID,
    body: StillRightRequest,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    return _answered(
        request,
        session,
        library,
        file_id,
        lambda: answers.still_right(session, library.id, file_id, answer_id, body.revision_id),
    )


def _accept_preview(session: Session, preview_id: uuid.UUID) -> MetadataAcceptPreview:
    preview = session.get(MetadataAcceptPreview, preview_id)
    if preview is None or preview.library_id != current_library(session).id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such preview.")
    return preview


@metadata_router.post("/metadata/accept-previews", status_code=status.HTTP_201_CREATED)
def create_accept_preview(
    body: AcceptPreviewRequest, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any]:
    library = current_library(session)
    preview, respelled = answers.create_preview(
        session,
        library.id,
        files=_in_state(library.id, State.MATCHED, _terms(body.search)),
        filters={"search": body.search},
        respell=body.respell,
    )
    left_out = preview.matched - preview.eligible
    content = {
        "id": str(preview.id),
        "matched": preview.matched,
        "eligible": preview.eligible,
        "respelled": respelled,
        "exceptions": [
            {
                "code": "no_longer_matched",
                "message": answers.SKIP_MEANING["no_longer_matched"],
                "count": left_out,
            }
        ]
        if left_out
        else [],
        "expires_at": preview.expires_at.isoformat(),
    }
    session.commit()
    return content


@metadata_router.get("/metadata/accept-previews/{preview_id}/items")
def accept_preview_items(
    preview_id: uuid.UUID,
    session: SessionDep,
    _owner: OwnerDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=_MAX_PAGE_SIZE)] = 50,
) -> dict[str, Any]:
    preview = _accept_preview(session, preview_id)
    item, candidate = MetadataAcceptPreviewItem, MetadataCandidate
    rows = session.execute(
        select(
            item.file_id,
            item.fields,
            File.relative_path,
            FileTags.artist,
            FileTags.title,
            item.recording_id,
            candidate.title.label("recording_title"),
            candidate.artist_credit,
        )
        .join(File, File.id == item.file_id)
        .outerjoin(FileTags, FileTags.revision_id == item.revision_id)
        # A later lookup may have dropped it; confirming then skips the item.
        .outerjoin(
            candidate,
            and_(candidate.file_id == item.file_id, candidate.recording_id == item.recording_id),
        )
        .where(item.preview_id == preview.id)
        .order_by(item.position)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    listed = []
    for row in rows:
        new = {chosen["field"]: chosen["value"] for chosen in row.fields}
        listed.append(
            {
                "file_id": str(row.file_id),
                "relative_path": row.relative_path,
                "artist": row.artist,
                "title": row.title,
                "new_artist": new.get("artist"),
                "new_title": new.get("title"),
                "recording": {
                    "recording_id": str(row.recording_id),
                    "title": row.recording_title,
                    "artist": credit(row.artist_credit or []),
                    "url": recording_url(row.recording_id),
                },
            }
        )
    return {
        "items": listed,
        "total": preview.eligible,
        "page": page,
        "page_size": page_size,
        "pages": (preview.eligible + page_size - 1) // page_size,
    }


@metadata_router.post("/metadata/accept-previews/{preview_id}/confirm", response_model=None)
def confirm_accept_preview(
    preview_id: uuid.UUID,
    body: AcceptConfirmRequest,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    try:
        preview = answers.confirm_preview(session, library.id, preview_id, body.expected_count)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except answers.AnswerRefusedError as exc:
        session.rollback()
        return _refusal(request, exc)
    item = MetadataAcceptPreviewItem
    skips = dict(
        session.execute(
            select(item.skip_reason, func.count())
            .where(item.preview_id == preview.id, item.skip_reason.is_not(None))
            .group_by(item.skip_reason)
        ).all()
    )
    content = {
        "applied": preview.applied,
        "skipped": preview.skipped,
        "skips": [
            {"code": code, "message": message, "count": skips[code]}
            for code, message in answers.SKIP_MEANING.items()
            if code in skips
        ],
        "confirmed_at": None if preview.confirmed_at is None else preview.confirmed_at.isoformat(),
    }
    session.commit()
    return content
