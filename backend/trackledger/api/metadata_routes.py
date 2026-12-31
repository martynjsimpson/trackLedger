"""Metadata provider consent, lookups, what they found, review, albums, the owner's
answers and rules, searches by hand, tag problems and the credit format.

Counts, lists and the detail all read one definition of a file's state. Only
choosing what to look up reads the approved catalogue, which takes seconds.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated, Any, Literal, get_args

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import (
    String,
    and_,
    any_,
    cast,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    true,
)
from sqlalchemy.dialects.postgresql import distinct_on

from trackledger.analysis.review import lock_review
from trackledger.api.admission import pending_job
from trackledger.api.catalogue_routes import (
    SelectionRequest,
    escape_like,
    selection_query,
    split_search_terms,
)
from trackledger.api.deps import OwnerDep, SessionDep, SettingsDep
from trackledger.api.planning_routes import current_library, inputs_changed
from trackledger.enrichment import albums, answers, manual, question, results, rules
from trackledger.enrichment.covers import (
    COVER_PROVIDER,
    CoverState,
    cover_counts,
    cover_states,
    file_cover,
    reason_text,
    without_release,
)
from trackledger.enrichment.effective import effective_answers
from trackledger.enrichment.matching import compared, credit
from trackledger.enrichment.results import AlbumState, Group, State
from trackledger.enrichment.sound import stored_fingerprints
from trackledger.jobs import queue
from trackledger.logging import get_logger
from trackledger.measurement.states import measured_of
from trackledger.media.resolution import playable
from trackledger.persistence.catalogue import Asset, File, FileRevision, FileState, FileTags
from trackledger.persistence.enrichment import (
    MetadataAcceptPreview,
    MetadataAcceptPreviewItem,
    MetadataAlbum,
    MetadataCandidate,
    MetadataDecision,
    MetadataLookupItem,
    MetadataManualSearch,
    MetadataResult,
    MetadataRule,
    ProviderConsent,
    ProviderThrottle,
    ReleaseCover,
)
from trackledger.persistence.library import resolve_library
from trackledger.persistence.models import Job, JobKind
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionStatus,
    ActionType,
    EvidenceClass,
    MetadataProblem,
    PolicyKind,
    SimulationRun,
    SimulationStatus,
    Verdict,
)
from trackledger.planning import artist_list, projection
from trackledger.planning.conflicts import conflicted_ids, favour_hash_joins, is_one_of
from trackledger.planning.credits import main_artist
from trackledger.planning.policies import (
    TemplateChangedError,
    current_policies,
    save_template,
)
from trackledger.planning.problems import reason_words, spelling_group
from trackledger.planning.rules import RELEASE_FIELDS
from trackledger.providers.acoustid import AcoustID
from trackledger.providers.coverart import CoverArtArchive
from trackledger.providers.gate import INTERVAL, is_enabled
from trackledger.providers.musicbrainz import MusicBrainz, recording_url, release_url

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from sqlalchemy.orm import Session

    from trackledger.config import Settings
    from trackledger.persistence.catalogue import Library

__all__ = ["lookup_refusal", "metadata_router", "problem_tracks_now", "sound_in_use"]

_logger = get_logger(__name__)

metadata_router = APIRouter(tags=["metadata"])

_PROVIDER = MusicBrainz.key
_SOUND = AcoustID.key
_MAX_PAGE_SIZE = 200
_LOOKUP_ATTEMPTS = 5
#: How many tracks a preview shows to check at a time.
_SAMPLE = 24
#: The album states a run can be asked to take.
_ASKABLE = (AlbumState.TO_FIND, AlbumState.OUT_OF_DATE, AlbumState.UNRESOLVED)
_JUDGED = (AlbumState.CLEAR, AlbumState.REVIEW, AlbumState.UNRESOLVED)
#: The cover states a run can be asked to take.
_ASKABLE_COVERS = (CoverState.TO_FIND, CoverState.FAILED, CoverState.NOT_FOUND)
_ProblemKind = Literal["placeholder", "malformed", "conflicting", "spelled", "credit"]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConsentRequest(_Body):
    enabled: bool


class _Lookup(_Body):
    question: Literal["recording", "album", "cover"] = "recording"


class FileScope(_Lookup):
    scope: Literal["file"]
    file_id: uuid.UUID


class FilterScope(_Lookup):
    scope: Literal["filter"]
    filter: SelectionRequest

    @model_validator(mode="after")
    def _not_for_covers(self) -> FilterScope:
        if self.question == "cover":
            raise ValueError("Covers are asked for one track or one state at a time.")
        return self


class StateScope(_Lookup):
    scope: Literal["state"]
    state: State | AlbumState | CoverState

    @model_validator(mode="after")
    def _state_of_the_question(self) -> StateScope:
        wanted: dict[str, Sequence[str]] = {
            "recording": [s.value for s in State],
            "album": [s.value for s in _ASKABLE],
            "cover": [s.value for s in _ASKABLE_COVERS],
        }
        if self.state.value not in wanted[self.question]:
            raise ValueError("That is not a state this question can be asked about.")
        return self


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


class ChooseAlbum(_Answer):
    answer: Literal["album"]
    release_id: uuid.UUID


class NoAlbum(_Answer):
    answer: Literal["no_album"]


class CoverAnswer(_Answer):
    """``use`` names the release and image the owner was looking at; nothing else does."""

    answer: Literal["cover"]
    choice: Literal["use", "keep", "remove"]
    release_id: uuid.UUID | None = None
    asset_sha256: Annotated[str | None, Field(pattern="^[0-9a-f]{64}$")] = None

    @model_validator(mode="after")
    def _named_for_use_only(self) -> CoverAnswer:
        named = (self.release_id is not None, self.asset_sha256 is not None)
        if named != ((True, True) if self.choice == "use" else (False, False)):
            raise ValueError("Give the release and image to use a cover, and only then.")
        return self


AnswerRequest = Annotated[
    Accept | Reject | NoneRight | TypedValue | Lock | ChooseAlbum | NoAlbum | CoverAnswer,
    Field(discriminator="answer"),
]


class StillRightRequest(_Answer):
    pass


_Strength = Literal["named", "agrees", "partly"]
_Source = Literal["recording_id", "isrc", "search", "sound", "manual"]
_Compared = Literal["blank", "same", "spelling", "different"]
_Respelled = Literal["artist", "title"]
_Problem = Literal["placeholder", "malformed", "conflicting", "spelled", "credit", "missing"]


class _Filters(_Body):
    """What review and bulk acceptance can narrow by, all combinable."""

    group: Group | None = None
    #: The lookup state, as ``/metadata/summary`` counts it.
    state: State | None = None
    #: ``to_ask``: no settled match, and not yet asked about by sound.
    sound: Literal["to_ask"] | None = None
    strength: _Strength | None = None
    source: _Source | None = None
    field: _Respelled | None = None
    compared: _Compared | None = None
    problem: _Problem | None = None
    folder: Annotated[str | None, Field(max_length=4096)] = None
    recording_id: uuid.UUID | None = None
    #: ``owner``, or a rule's key.
    accepted_by: Literal["owner"] | uuid.UUID | None = None
    search: Annotated[str | None, Field(max_length=256)] = None

    @model_validator(mode="after")
    def _paired(self) -> _Filters:
        if (self.field is None) != (self.compared is None):
            raise ValueError("Give a field and how it compares together.")
        return self


class ReviewQuery(_Filters):
    page: Annotated[int, Field(ge=1)] = 1
    page_size: Annotated[int, Field(ge=1, le=_MAX_PAGE_SIZE)] = 50


class AcceptPreviewRequest(_Filters):
    kind: Literal["match", "album", "cover"] = "match"
    respell: list[_Respelled] = []

    @model_validator(mode="after")
    def _filters_of_the_kind(self) -> AcceptPreviewRequest:
        matches_only = self.model_fields_set - {"kind", "respell", "search", "accepted_by"}
        if self.kind == "album" and any(getattr(self, name) is not None for name in matches_only):
            raise ValueError("Albums can only be narrowed by search and who accepted.")
        given = self.model_fields_set - {"kind", "respell", "search"}
        if self.kind == "cover" and any(getattr(self, name) is not None for name in given):
            raise ValueError("Covers can only be narrowed by search.")
        return self


class LeaveOutRequest(_Body):
    file_ids: Annotated[list[uuid.UUID], Field(max_length=1000)]
    left_out: bool


class _RuleBody(_Body):
    kind: Literal["accept_match", "accept_album", "keep_value"]
    folder: Annotated[str | None, Field(max_length=4096)] = None
    settings: dict[str, Any] = {}


class RulePreviewRequest(_RuleBody):
    rule_key: uuid.UUID | None = None


class RuleRequest(_RuleBody):
    name: Annotated[str, Field(max_length=80)]
    digest: str | None = None


class RevokeRequest(_Body):
    digest: str


class SearchRequest(_Body):
    artist: Annotated[str | None, Field(max_length=256)] = None
    title: Annotated[str | None, Field(max_length=256)] = None
    recording: Annotated[str | None, Field(max_length=2048)] = None
    #: Identify the track by how it sounds.
    sound: Literal[True] | None = None

    @model_validator(mode="after")
    def _one_way(self) -> SearchRequest:
        words = self.artist is not None or self.title is not None
        if self.sound:
            if words or self.recording is not None:
                raise ValueError("Ask by sound on its own.")
        elif words == (self.recording is not None):
            raise ValueError("Give an artist and a title, or a recording.")
        return self


class AcceptConfirmRequest(_Body):
    expected_count: Annotated[int, Field(ge=0)]


def refused(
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


def lookup_refusal(
    session: Session, library_id: uuid.UUID, asked: str = "recording"
) -> tuple[str, str] | None:
    """Why a lookup may not be queued now, as ``(code, message)``.

    Takes a lock that lasts until the caller's transaction ends, so enqueue and
    commit in that same transaction.
    """
    manual.admission_lock(session, library_id)
    if _lookup_job(session, library_id) is not None:
        return "lookup_running", "A lookup is already running."
    if asked == "cover":
        if not is_enabled(session, COVER_PROVIDER):
            return "provider_off", "The Cover Art Archive is turned off."
    elif not is_enabled(session, _PROVIDER):
        return "provider_off", "MusicBrainz is turned off."
    return None


def _lookup_job(session: Session, library_id: uuid.UUID) -> Job | None:
    """The lookup now queued or running; a search by hand is not one."""
    question_asked = Job.payload["question"].as_string()
    return pending_job(
        session,
        library_id,
        JobKind.METADATA_LOOKUP.value,
        question_asked.is_distinct_from("manual"),
    )


def _answering(session: Session, library_id: uuid.UUID) -> bool:
    """Whether a job now queued or running will take a search by hand."""
    closed = Job.payload["closed"].as_string()
    kind = JobKind.METADATA_LOOKUP.value
    return pending_job(session, library_id, kind, closed.is_(None)) is not None


def _provider(session: Session) -> dict[str, Any]:
    consent = session.get(ProviderConsent, _PROVIDER)
    return {
        "key": _PROVIDER,
        "name": MusicBrainz.name,
        "enabled": consent is not None and consent.enabled,
        "changed_at": None if consent is None else consent.changed_at,
    }


def _sound(session: Session, settings: Settings) -> dict[str, Any]:
    consent = session.get(ProviderConsent, _SOUND)
    throttle = session.get(ProviderThrottle, _SOUND)
    refused = None
    if throttle is not None and throttle.refused_at is not None:
        refused = {"at": throttle.refused_at, "because": throttle.refused_for}
    missing = settings.acoustid_missing
    return {
        "key": _SOUND,
        "name": AcoustID.name,
        "enabled": consent is not None and consent.enabled,
        "changed_at": None if consent is None else consent.changed_at,
        "configured": not missing,
        "missing": missing,
        "refused": refused,
    }


def _covers(session: Session) -> dict[str, Any]:
    consent = session.get(ProviderConsent, COVER_PROVIDER)
    throttle = session.get(ProviderThrottle, COVER_PROVIDER)
    refused = None
    if throttle is not None and throttle.refused_at is not None:
        refused = {"at": throttle.refused_at, "because": throttle.refused_for}
    return {
        "key": COVER_PROVIDER,
        "name": CoverArtArchive.name,
        "enabled": consent is not None and consent.enabled,
        "changed_at": None if consent is None else consent.changed_at,
        "refused": refused,
    }


def _running(session: Session, library_id: uuid.UUID) -> dict[str, Any] | None:
    """The lookup now queued or running, if any."""
    job = _lookup_job(session, library_id)
    if job is None:
        return None
    return {
        "job_id": str(job.id),
        "state": job.state,
        "done": job.progress_current or 0,
        "total": job.progress_total or job.payload.get("files", 0),
        "stage": job.progress_stage,
        "question": job.payload.get("question", "recording"),
    }


@metadata_router.get("/metadata/summary")
def summary(session: SessionDep, settings: SettingsDep, _owner: OwnerDep) -> dict[str, Any]:
    library = resolve_library(session)
    counted = {state.value: 0 for state in State}
    lookup = None
    if library is not None:
        favour_hash_joins(session)
        counted = results.counts(session, library.id)
        lookup = _running(session, library.id)
    return {
        "provider": _provider(session),
        "sound": _sound(session, settings),
        "covers": _covers(session),
        "counts": counted,
        "lookup": lookup,
    }


@metadata_router.put("/metadata/providers/{provider}", response_model=None)
def set_consent(
    provider: str,
    body: ConsentRequest,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    """Turn a provider on or off. Off stops a running lookup at its next request."""
    if provider not in (_PROVIDER, _SOUND, COVER_PROVIDER):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such provider.")
    if provider == _SOUND and body.enabled and settings.acoustid_missing:
        return refused(request, "sound_not_set_up", "Identifying by sound is not set up.")
    consent = session.get(ProviderConsent, provider, with_for_update=True)
    if consent is None:
        session.add(ProviderConsent(provider=provider, enabled=body.enabled))
    elif consent.enabled != body.enabled:
        consent.enabled = body.enabled
        consent.changed_at = func.now()
    session.commit()
    if provider == COVER_PROVIDER:
        return _covers(session)
    return _sound(session, settings) if provider == _SOUND else _provider(session)


def _chosen(session: Session, library: Library, body: LookupRequest) -> tuple[Any, int]:
    """The eligible files of ``body``'s scope, and how many in it are not eligible.

    Returns ``(rows of enrichment_selection as a subquery, skipped)``; for an
    album, ``(ids as a subquery of file_id, skipped)``.
    """
    if body.question == "album":
        return _chosen_albums(session, library, body)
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


def _album_states_wanted(body: LookupRequest) -> list[str] | None:
    """The states a track must still be in when its turn comes; None for a named one."""
    if isinstance(body, FileScope):
        return None
    if isinstance(body, StateScope):
        return [body.state.value]
    return [AlbumState.TO_FIND.value, AlbumState.OUT_OF_DATE.value]


def _chosen_albums(session: Session, library: Library, body: LookupRequest) -> tuple[Any, int]:
    ids = None
    if isinstance(body, FileScope):
        if session.scalar(select(File.id).where(File.id == body.file_id)) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such file.")
        ids = [body.file_id]
    elif isinstance(body, FilterScope):
        query, _applied = selection_query(session, body.filter)
        ids = list(session.scalars(query))
    favour_hash_joins(session)
    source = results.album_states(library.id)
    query = select(source.c.file_id)
    if ids is not None:
        query = query.where(is_one_of(source.c.file_id, ids))
    states = _album_states_wanted(body)
    if states is not None:
        query = query.where(source.c.state.in_(states))
    eligible = list(session.scalars(query))
    chosen = select(File.id.label("file_id")).where(is_one_of(File.id, eligible)).subquery()
    return chosen, 0 if ids is None else len(ids) - len(eligible)


def _chosen_covers(session: Session, library: Library, body: LookupRequest) -> Any:
    """``(file_id, release_id, held)`` for the scope's tracks; ``held`` needs no request.

    A named track is taken whatever it has, so that its cover can be replaced.
    """
    favour_hash_joins(session)
    if isinstance(body, FileScope):
        if session.scalar(select(File.id).where(File.id == body.file_id)) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such file.")
        source = cover_states(library.id, file_ids=[body.file_id])
    else:
        source = cover_states(library.id)
    held = exists().where(
        ReleaseCover.provider == COVER_PROVIDER,
        ReleaseCover.release_id == source.c.release_id,
        or_(ReleaseCover.outcome == "found", ReleaseCover.expires_at > func.now()),
    )
    query = select(source.c.file_id, source.c.release_id, held.label("held"))
    if isinstance(body, StateScope):
        query = query.where(source.c.state == body.state.value)
    return query.cte("chosen_covers").prefix_with("MATERIALIZED")


def _cover_preview(session: Session, library: Library, body: LookupRequest) -> dict[str, Any]:
    chosen = _chosen_covers(session, library, body)
    found = session.execute(
        select(
            func.count().label("files"),
            func.count().filter(chosen.c.held).label("held"),
            func.count(chosen.c.release_id.distinct()).filter(~chosen.c.held).label("questions"),
        ).select_from(chosen)
    ).one()
    return {
        "files": found.files,
        "skipped": 1 - found.files if isinstance(body, FileScope) else 0,
        "questions": found.questions,
        "seconds": round(found.questions * INTERVAL),
        "no_request": found.held,
        "sound": None,
    }


def _album_preview(
    session: Session, library_id: uuid.UUID, chosen: Any, skipped: int
) -> dict[str, Any]:
    """Tracks whose held releases settle the album need no request."""
    decision = effective_answers(library_id)
    judged = (
        select(decision.c.recording_id, results.needs_request(decision.c.snapshot).label("needs"))
        .select_from(chosen)
        .join(
            decision,
            and_(decision.c.file_id == chosen.c.file_id, decision.c.kind == "match"),
        )
        .cte("judged")
        # Judged once a row, not once for each count.
        .prefix_with("MATERIALIZED")
    )
    found = session.execute(
        select(
            func.count().label("files"),
            func.count().filter(~judged.c.needs).label("held"),
            func.count(judged.c.recording_id.distinct()).filter(judged.c.needs).label("questions"),
        ).select_from(judged)
    ).one()
    return {
        "files": found.files,
        "skipped": skipped,
        "questions": found.questions,
        "seconds": round(found.questions * INTERVAL),
        "no_request": found.held,
        "sound": None,
    }


@metadata_router.post("/metadata/lookups/preview")
def preview_lookup(
    body: LookupRequest, session: SessionDep, settings: SettingsDep, _owner: OwnerDep
) -> dict[str, Any]:
    """How many tracks and questions a lookup would be. Sends nothing."""
    library = current_library(session)
    if body.question == "cover":
        return _cover_preview(session, library, body)
    chosen, skipped = _chosen(session, library, body)
    if body.question == "album":
        return _album_preview(session, library.id, chosen, skipped)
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
        "no_request": 0,
        "sound": _unanalysed(session, chosen) if sound_in_use(session, settings) else None,
    }


def sound_in_use(session: Session, settings: Settings) -> bool:
    """Whether a lookup of recordings also asks by sound."""
    return not settings.acoustid_missing and is_enabled(session, _SOUND)


def _unanalysed(session: Session, chosen: Any) -> dict[str, int]:
    """How many of ``chosen`` have nothing to be identified by."""
    fingerprints = stored_fingerprints().subquery()
    count = session.scalar(
        select(func.count())
        .select_from(chosen)
        .outerjoin(FileRevision, FileRevision.id == chosen.c.revision_id)
        .outerjoin(fingerprints, fingerprints.c.revision_id == chosen.c.revision_id)
        .where(
            or_(
                fingerprints.c.value.is_(None),
                func.coalesce(FileRevision.duration_seconds, 0) == 0,
            )
        )
    )
    return {"unanalysed": count or 0}


@metadata_router.post(
    "/metadata/lookups", status_code=status.HTTP_202_ACCEPTED, response_model=None
)
def start_lookup(
    body: LookupRequest, request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    refusal = lookup_refusal(session, library.id, body.question)
    if refusal is not None:
        return refused(request, *refusal)
    if body.question == "cover":
        chosen = _chosen_covers(session, library, body)
        # Tracks whose release is already answered for would give a run nothing to do.
        if not session.scalar(select(exists().where(~chosen.c.held))):
            return refused(request, "nothing_to_look_up", "There are no covers to look for.")
    else:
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
        return refused(request, "nothing_to_look_up", "There are no tracks to look up.")
    payload: dict[str, Any] = {
        "library_id": str(library.id),
        "run_id": str(run_id),
        "files": files,
    }
    if body.question == "album":
        payload |= {"question": "album", "states": _album_states_wanted(body)}
    elif body.question == "cover":
        payload |= {"question": "cover"}
    job = queue.enqueue(
        session,
        kind=JobKind.METADATA_LOOKUP.value,
        pool="metadata",
        payload=payload,
        max_attempts=_LOOKUP_ATTEMPTS,
    )
    job_id = str(job.id)
    session.commit()
    return {"job_id": job_id, "state": "queued", "files": files}


def _shown(
    session: Session, library_id: uuid.UUID, ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]]:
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
    accepted = effective_answers(library_id).c
    for file_id, snapshot in session.execute(
        select(accepted.file_id, accepted.snapshot).where(
            accepted.file_id.in_(ids),
            accepted.kind == "match",
            accepted.recording_id.is_not(None),
        )
    ):
        found[file_id] = {
            "title": snapshot["title"],
            "artist": credit(snapshot["artist_credit"]),
            "version": snapshot["version"],
        }
    return found


def file_rows(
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
    best = _shown(session, library.id, ids)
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


def search_terms(search: str | None) -> list[str]:
    try:
        return split_search_terms(search or "")
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


def _in_state(
    library_id: uuid.UUID, state: State | AlbumState | CoverState, terms: list[str]
) -> Any:
    """The ids of the files in ``state`` that match the search."""
    if isinstance(state, CoverState):
        source = cover_states(library_id)
    elif isinstance(state, AlbumState):
        source = results.album_states(library_id)
    else:
        source = results.states(library_id)
    query = (
        select(File.id)
        .join(source, source.c.file_id == File.id)
        .where(source.c.state == state.value)
    )
    return searched(query, terms) if terms else query


def searched(query: Any, terms: list[str]) -> Any:
    """``query`` over files, narrowed to those matching every term."""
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
    terms = search_terms(search)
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
        rows = file_rows(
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


def _rule_ids(rule_key: uuid.UUID) -> Any:
    """Every version of a rule."""
    return select(MetadataRule.id).where(MetadataRule.rule_key == rule_key)


def _problem_tracks(session: Session, library_id: uuid.UUID, kind: str) -> Any:
    """The ids of tracks the last simulation found a problem of ``kind`` with."""
    if kind == "missing":
        blank = (
            func.coalesce(func.btrim(value), "") == ""
            for value in (FileTags.artist, FileTags.title)
        )
        return (
            select(File.id)
            .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
            .where(File.library_id == library_id, or_(*blank))
        )
    run = _last_run(session, library_id)
    run_id = None if run is None else run.id
    return _found(library_id, run_id, MetadataProblem.file_id).where(
        MetadataProblem.kind == kind, MetadataProblem.action_id.is_(None)
    )


def _album_accepted(library_id: uuid.UUID, rule_key: uuid.UUID) -> Any:
    """The ids of the tracks whose album the rule accepted."""
    answered = effective_answers(library_id)
    return select(answered.c.file_id).where(
        answered.c.kind == "album", answered.c.rule_id.in_(_rule_ids(rule_key))
    )


def _reviewed(session: Session, library_id: uuid.UUID, source: Any, filters: _Filters) -> Any:
    """The ids of the tracks in ``source``, a :func:`results.review`, that pass."""
    query = (
        select(File.id)
        .join(source, source.c.file_id == File.id)
        .where(rules.covered((filters.folder or "").strip("/") or None))
    )
    for column, value in (
        (source.c["group"], filters.group),
        (source.c.strength, filters.strength),
        (source.c.state, None if filters.state is None else filters.state.value),
        (source.c.source, filters.source),
        (source.c.recording_id, filters.recording_id),
    ):
        if value is not None:
            query = query.where(column == value)
    if filters.sound is not None:
        query = query.outerjoin(MetadataResult, MetadataResult.file_id == File.id).where(
            results.to_ask_by_sound(source.c.state)
        )
    if filters.field is not None:
        query = query.where(source.c[f"compared_{filters.field}"] == filters.compared)
    if filters.problem is not None:
        query = query.where(File.id.in_(_problem_tracks(session, library_id, filters.problem)))
    if filters.accepted_by == "owner":
        query = query.where(source.c.state == State.ACCEPTED.value, source.c.rule_id.is_(None))
    elif filters.accepted_by is not None:
        query = query.where(
            or_(
                source.c.rule_id.in_(_rule_ids(filters.accepted_by)),
                File.id.in_(_album_accepted(library_id, filters.accepted_by)),
            )
        )
    terms = search_terms(filters.search)
    return searched(query, terms) if terms else query


def _acceptable(source: Any, filters: _Filters) -> Any:
    """Which of them bulk acceptance takes: never an ambiguous one (ADR-0081)."""
    if isinstance(filters.accepted_by, uuid.UUID):
        # Not one the owner accepted: that is theirs already.
        return or_(
            source.c.state == State.MATCHED.value,
            and_(source.c.state == State.ACCEPTED.value, source.c.rule_id.is_not(None)),
        )
    return source.c.state == State.MATCHED.value


@metadata_router.get("/metadata/review/summary")
def review_summary(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = resolve_library(session)
    counted = {group.value: 0 for group in Group}
    lookup, behind = None, True
    if library is not None:
        run = _last_run(session, library.id)
        behind = run is None or bool(inputs_changed(session, library.id, run))
        favour_hash_joins(session)
        source = results.review(library.id)
        counted |= dict(
            session.execute(
                select(source.c["group"], func.count()).group_by(source.c["group"])
            ).all()
        )
        lookup = _running(session, library.id)
    return {
        "provider": _provider(session),
        "lookup": lookup,
        "counts": counted,
        "behind": behind,
    }


@metadata_router.get("/metadata/review/files")
def review_files(
    session: SessionDep, _owner: OwnerDep, query: Annotated[ReviewQuery, Query()]
) -> dict[str, Any]:
    library = resolve_library(session)
    page, size = query.page, query.page_size
    total, acceptable, files = 0, 0, []
    if library is not None:
        favour_hash_joins(session)
        source = results.review(library.id)
        # One statement: working out every track's group costs most of the time.
        passing = (
            _reviewed(session, library.id, source, query)
            .add_columns(
                File.relative_path,
                source.c["group"],
                source.c.strength,
                source.c.state,
                source.c.reason,
                source.c.rule_id,
                _acceptable(source, query).label("acceptable"),
            )
            .cte("passing")
            .prefix_with("MATERIALIZED")
        )
        totals = select(
            func.count().label("total"),
            func.count().filter(passing.c.acceptable).label("accepted"),
        ).cte("totals")
        shown = (
            select(passing)
            .order_by(passing.c.relative_path, passing.c.id)
            .offset((page - 1) * size)
            .limit(size)
            .subquery()
        )
        rows = session.execute(
            select(totals, shown)
            .outerjoin(shown, true())
            .order_by(shown.c.relative_path, shown.c.id)
        ).all()
        total, acceptable = rows[0].total, rows[0].accepted
        found = {row.id: row for row in rows if row.id is not None}
        ids = list(found)
        names = {
            rule_id: {"kind": "rule", "rule_key": str(key), "name": name}
            for rule_id, key, name in session.execute(
                select(MetadataRule.id, MetadataRule.rule_key, MetadataRule.name).where(
                    MetadataRule.library_id == library.id
                )
            )
        }
        favour_hash_joins(session, on=False)
        files = file_rows(
            session,
            library,
            ids,
            {file_id: (found[file_id].state, found[file_id].reason) for file_id in ids},
        )
        for file_id, row in zip(ids, files, strict=True):
            of = found[file_id]
            by = None
            if of.state == State.ACCEPTED.value:
                by = {"kind": "owner"} if of.rule_id is None else names[of.rule_id]
            row |= {"group": of.group, "strength": of.strength, "accepted_by": by}
    return {
        "total": total,
        "page": page,
        "page_size": size,
        "pages": (total + size - 1) // size,
        "acceptable": acceptable,
        "files": files,
    }


@metadata_router.get("/metadata/review/recordings")
def review_recordings(
    session: SessionDep,
    _owner: OwnerDep,
    search: Annotated[str | None, Query(max_length=256)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=_MAX_PAGE_SIZE)] = 50,
) -> dict[str, Any]:
    """Recordings matched to two or more tracks, the most first."""
    library = resolve_library(session)
    terms = search_terms(search)
    total, listed = 0, []
    if library is not None:
        favour_hash_joins(session)
        source = results.review(library.id)
        query = select(source.c.recording_id, source.c.file_id).where(
            source.c.recording_id.is_not(None),
            source.c.state.in_((State.MATCHED.value, State.ACCEPTED.value)),
        )
        if terms:
            query = searched(query.join(File, File.id == source.c.file_id), terms)
        members = query.subquery()
        grouped = (
            select(
                members.c.recording_id,
                func.count().label("tracks"),
                func.array_agg(members.c.file_id)[1].label("file_id"),
            )
            .group_by(members.c.recording_id)
            .having(func.count() > 1)
        )
        # Counted with the page, so the groups are worked out once.
        rows = session.execute(
            grouped.add_columns(func.count().over().label("total"))
            .order_by(func.count().desc(), members.c.recording_id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        if rows:
            total = rows[0].total
        elif page > 1:
            total = session.scalar(select(func.count()).select_from(grouped.subquery())) or 0
        favour_hash_joins(session, on=False)
        shown = _shown(session, library.id, [row.file_id for row in rows])
        listed = [
            {
                "recording_id": str(row.recording_id),
                "url": recording_url(row.recording_id),
                "tracks": row.tracks,
            }
            | shown.get(row.file_id, {"title": None, "artist": None, "version": None})
            for row in rows
        ]
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
        "recordings": listed,
    }


def _release(release: dict[str, Any], present: dict[str, str | None]) -> dict[str, Any]:
    """A release as it is shown, with each value it would give beside the file's."""

    def offer(name: str, value: str | None) -> dict[str, str | None]:
        there = (present.get(name) or "").strip()
        if value is None:
            how = None
        elif not there:
            how = "blank"
        elif albums.unchanged(name, there, value):
            how = "same"
        elif name in ("album", "album_artist"):
            how = compared(there, value)
        else:
            how = "different"
        return {"value": value, "compared": how}

    return {
        "release_id": release["id"],
        "url": release_url(release["id"]),
        "offer": {name: offer(name, value) for name, value in albums.values_of(release).items()},
    } | {
        name: release.get(name)
        for name in (
            "title",
            "credit",
            "date",
            "country",
            "format",
            "status",
            "primary_type",
            "secondary_types",
            "disc",
            "track",
        )
    }


def _copy_proposals(
    session: Session, library_id: uuid.UUID, ids: list[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """A proposal from a copy that offers each file an album."""
    rows = session.execute(
        select(Action.target_file_id, Action.id)
        .outerjoin(
            ActionDecision,
            and_(ActionDecision.action_id == Action.id, ActionDecision.revoked_at.is_(None)),
        )
        .where(
            Action.library_id == library_id,
            Action.status == ActionStatus.PROPOSED.value,
            Action.facet == "release",
            Action.evidence_class != EvidenceClass.METADATA_MATCH.value,
            Action.changes.contains([{"field": "album"}]),
            Action.target_file_id.in_(ids),
            ActionDecision.verdict.is_distinct_from(Verdict.REJECTED.value),
        )
        .order_by(Action.target_file_id, Action.id)
        .ext(distinct_on(Action.target_file_id))
    )
    return {file_id: str(action_id) for file_id, action_id in rows}


def _reason(row: Any) -> dict[str, str | None]:
    reason = row.reason if row.current and row.state in _JUDGED else None
    return {
        "reason": reason,
        "reason_text": None if reason is None else albums.REASON_WORDS[reason],
    }


@metadata_router.get("/metadata/albums/summary")
def album_summary(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = resolve_library(session)
    counted = {state.value: 0 for state in AlbumState}
    lookup = None
    if library is not None:
        favour_hash_joins(session)
        counted = results.album_counts(session, library.id)
        lookup = _running(session, library.id)
    return {"counts": counted, "lookup": lookup}


@metadata_router.get("/metadata/albums")
def list_albums(
    session: SessionDep,
    _owner: OwnerDep,
    state: AlbumState,
    search: Annotated[str | None, Query(max_length=256)] = None,
    accepted_by: uuid.UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=_MAX_PAGE_SIZE)] = 50,
) -> dict[str, Any]:
    library = resolve_library(session)
    terms = search_terms(search)
    total, files = 0, []
    if library is not None:
        favour_hash_joins(session)
        query = _in_state(library.id, state, terms)
        if accepted_by is not None:
            query = query.where(File.id.in_(_album_accepted(library.id, accepted_by)))
        total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
        ids = list(
            session.scalars(
                query.order_by(File.relative_path, File.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        source = results.album_states(library.id, file_ids=ids)
        found = {row.file_id: row for row in session.execute(select(source))}
        favour_hash_joins(session, on=False)
        shown = {
            row.id: row
            for row in session.execute(
                select(
                    File.id,
                    File.relative_path,
                    File.current_revision_id,
                    FileTags.artist,
                    FileTags.title,
                    MetadataAlbum.release,
                    *(getattr(FileTags, name) for name in RELEASE_FIELDS),
                )
                .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
                .outerjoin(MetadataAlbum, MetadataAlbum.file_id == File.id)
                .where(File.id.in_(ids))
            )
        }
        proposals = {}
        if state is AlbumState.COPY_OFFERS:
            proposals = _copy_proposals(session, library.id, ids)
        for file_id in ids:
            row, album = shown[file_id], found[file_id]
            present = {name: getattr(row, name) for name in RELEASE_FIELDS}
            suggested = album.current and state in _JUDGED and row.release is not None
            files.append(
                {
                    "file_id": str(file_id),
                    "relative_path": row.relative_path,
                    "revision_id": str(row.current_revision_id),
                    "artist": row.artist,
                    "title": row.title,
                    "album": row.album,
                    "state": state.value,
                    **_reason(album),
                    "suggestion": _release(row.release, present) if suggested else None,
                    "proposal_id": proposals.get(file_id),
                }
            )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
        "files": files,
    }


def _cover_rows(
    session: Session, library_id: uuid.UUID, state: CoverState, ids: list[uuid.UUID]
) -> list[dict[str, Any]]:
    favour_hash_joins(session)
    source = cover_states(library_id, file_ids=ids)
    found = {row.file_id: row for row in session.execute(select(source))}
    answered = effective_answers(library_id)
    releases = {
        row.file_id: row.snapshot
        for row in session.execute(
            select(answered.c.file_id, answered.c.snapshot).where(
                is_one_of(answered.c.file_id, ids), answered.c.kind == "album"
            )
        )
    }
    favour_hash_joins(session, on=False)
    shown = {
        row.id: row
        for row in session.execute(
            select(File.id, File.relative_path, FileTags.artist, FileTags.title)
            .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
            .where(File.id.in_(ids))
        )
    }
    images = {
        asset.sha256: asset
        for asset in session.scalars(
            select(Asset).where(Asset.sha256.in_([row.asset_sha256 for row in found.values()]))
        )
    }
    proposals: dict[uuid.UUID, str] = {}
    if state in (CoverState.COPY_OFFERS, CoverState.ANSWERED):
        for file_id, action_id in session.execute(
            select(Action.target_file_id, Action.id)
            .outerjoin(
                ActionDecision,
                and_(ActionDecision.action_id == Action.id, ActionDecision.revoked_at.is_(None)),
            )
            .where(
                Action.library_id == library_id,
                Action.status == ActionStatus.PROPOSED.value,
                Action.type == ActionType.SET_ARTWORK.value,
                Action.target_file_id.in_(ids),
                ActionDecision.verdict.is_distinct_from(Verdict.REJECTED.value),
            )
            .order_by(Action.id)
        ):
            proposals.setdefault(file_id, str(action_id))
    rows = []
    for file_id in ids:
        row, cover, release = shown[file_id], found[file_id], releases[file_id]
        image = None if cover.asset_sha256 is None else images[cover.asset_sha256]
        rows.append(
            {
                "file_id": str(file_id),
                "revision_id": str(cover.revision_id),
                "relative_path": row.relative_path,
                "artist": row.artist,
                "title": row.title,
                "state": state.value,
                "release": {
                    "id": str(cover.release_id),
                    "title": release["title"],
                    "credit": release["credit"],
                    "url": release_url(cover.release_id),
                },
                "cover": None
                if image is None
                else {"asset_sha256": image.sha256, "width": image.width, "height": image.height},
                "reason_text": reason_text(state, cover.reason),
                "proposal_id": proposals.get(file_id),
            }
        )
    return rows


@metadata_router.get("/metadata/covers/summary")
def cover_summary(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = resolve_library(session)
    counted = {state.value: 0 for state in CoverState}
    without = 0
    if library is not None:
        counted = cover_counts(session, library.id)
        without = without_release(session, library.id)
    return {"counts": counted, "no_release": without}


@metadata_router.get("/metadata/covers")
def list_covers(
    session: SessionDep,
    _owner: OwnerDep,
    state: CoverState,
    search: Annotated[str | None, Query(max_length=256)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=_MAX_PAGE_SIZE)] = 50,
) -> dict[str, Any]:
    library = resolve_library(session)
    terms = search_terms(search)
    total, files = 0, []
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
        files = _cover_rows(session, library.id, state, ids)
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
        "files": files,
    }


def _album(
    session: Session,
    library_id: uuid.UUID,
    file_id: uuid.UUID,
    revision_id: uuid.UUID | None,
    present: dict[str, str | None],
) -> dict[str, Any] | None:
    """A file's album, or None without an accepted match to look for one with."""
    source = results.album_states(library_id, file_ids=[file_id])
    found = session.execute(select(source)).first()
    if found is None:
        return None
    stored = session.get(MetadataAlbum, file_id) if found.current else None
    answered = effective_answers(library_id)
    answer = session.execute(
        select(answered).where(answered.c.file_id == file_id, answered.c.kind == "album")
    ).first()
    chosen = None
    if answer is not None:
        release = None
        if answer.release_id is not None:
            assert answer.snapshot is not None  # noqa: S101
            release = _release(answer.snapshot, present)
        chosen = {
            "id": None if answer.id is None else str(answer.id),
            "answer": "no_album" if answer.release_id is None else "album",
            "release": release,
            "decided_at": answer.decided_at,
            "needs_look": answer.revision_id != revision_id,
            "rule": _rule(session, answer.rule_id),
        }
    proposal_id = None
    if found.state == AlbumState.COPY_OFFERS.value:
        proposal_id = _copy_proposals(session, library_id, [file_id]).get(file_id)
    return {
        "state": found.state,
        **_reason(found),
        "suggestion": None
        if stored is None or stored.release is None
        else _release(stored.release, present),
        "alternatives": []
        if stored is None
        else [_release(release, present) for release in stored.alternatives],
        "release_count": 0 if stored is None else stored.release_count,
        "proposal_id": proposal_id,
        "answer": chosen,
    }


def _rule(session: Session, rule_id: uuid.UUID | None) -> dict[str, str] | None:
    if rule_id is None:
        return None
    rule = session.get_one(MetadataRule, rule_id)
    return {"rule_key": str(rule.rule_key), "name": rule.name}


def _answers(
    session: Session,
    library_id: uuid.UUID,
    file_id: uuid.UUID,
    revision_id: uuid.UUID | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``(the answers in force, the last 20 answers given)``."""

    def described(row: MetadataDecision) -> dict[str, Any]:
        snapshot = row.snapshot
        title = artist = None
        # An album or cover answer is described by its release.
        if row.kind in ("album", "cover"):
            if snapshot is not None:
                title, artist = snapshot.get("title"), snapshot.get("credit")
        elif snapshot is not None:
            title, artist = snapshot["title"], credit(snapshot["artist_credit"])
        return {
            "id": str(row.id),
            "recording_id": None if row.recording_id is None else str(row.recording_id),
            "title": title,
            "artist": artist,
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
        # Album and cover answers are shown with the album and the cover.
        if row.revoked_at is not None or row.kind in ("album", "cover"):
            continue
        stale = row.revision_id != revision_id
        if row.kind == "match":
            active["match"] = described(row) | {
                "provider": row.provider,
                "url": url(row),
                "fields": row.fields,
                "source": row.source,
                "needs_look": stale,
                "rule": None,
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
    answered = effective_answers(library_id)
    ruled = session.execute(
        select(answered).where(
            answered.c.file_id == file_id,
            answered.c.kind == "match",
            answered.c.rule_id.is_not(None),
        )
    ).first()
    if ruled is not None:
        snapshot = ruled.snapshot
        active["match"] = {
            "id": None,
            "recording_id": str(ruled.recording_id),
            "title": snapshot["title"],
            "artist": credit(snapshot["artist_credit"]),
            "decided_at": ruled.decided_at,
            "provider": ruled.provider,
            "url": snapshot["url"],
            "fields": ruled.fields,
            "source": "rule",
            "needs_look": False,
            "rule": _rule(session, ruled.rule_id),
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
    (file,) = file_rows(session, library, [file_id], {file_id: (state, reason)})
    result = session.get(MetadataResult, file_id)
    candidates = session.scalars(
        select(MetadataCandidate)
        .where(MetadataCandidate.file_id == file_id)
        .order_by(MetadataCandidate.position)
    ).all()
    problems = _file_problems(session, library.id, file_id)
    tags = projection.projected_tags(session, library.id, file_id, projection.View.OBSERVED)
    revision_id = None if file["revision_id"] is None else uuid.UUID(file["revision_id"])
    measured = measured_of(session, revision_id)
    active, history = _answers(session, library.id, file_id, revision_id)
    rejected = {row["recording_id"] for row in active["rejected"]}
    search = _search(session, library.id, file_id, revision_id)
    approved: dict[str, str | None] = {}
    if (candidates or search) and any(
        not (tags[name] or "").strip() for name in ("artist", "title")
    ):
        approved = projection.projected_tags(session, library.id, file_id, projection.View.APPROVED)

    def offer(name: str, value: str) -> dict[str, Any]:
        how = compared(tags[name], value)
        return {
            "value": value,
            "compared": how,
            "approved": approved.get(name) if how == "blank" else None,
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
        "sound": None if result is None else result.sound,
        "album": _album(session, library.id, file_id, revision_id, tags),
        "cover": file_cover(session, library.id, file_id),
        "problems": problems,
        "measured": measured,
        "search": None
        if search is None
        else search
        | {
            "candidates": [
                # A search stored before there was sound says nothing of it.
                {"heard": False}
                | found
                | {
                    # Stored is how it was asked for; the owner's asking is what counts.
                    "source": "manual",
                    "artist": credit(found["artist_credit"]),
                    "url": recording_url(found["recording_id"]),
                    "rejected": found["recording_id"] in rejected,
                    "offer": {
                        "artist": offer("artist", credit(found["artist_credit"])),
                        "title": offer("title", found["title"]),
                    },
                }
                for found in search["candidates"]
            ]
        },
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


def _search(
    session: Session, library_id: uuid.UUID, file_id: uuid.UUID, revision_id: uuid.UUID | None
) -> dict[str, Any] | None:
    """The newest search by hand for a file."""
    search = session.scalar(
        select(MetadataManualSearch)
        .where(MetadataManualSearch.file_id == file_id)
        .order_by(MetadataManualSearch.requested_at.desc())
        .limit(1)
    )
    if search is None:
        return None
    status_shown, reason = search.status, search.reason
    # Its job was cancelled before it ran, or died.
    if status_shown == "waiting" and not _answering(session, library_id):
        status_shown, reason = "stopped", "stopped"
    # What it found was compared with a file that is no longer there to accept it for.
    if status_shown == "done" and search.revision_id != revision_id:
        reason = "file_changed"
    asked = None if search.recording_id is None else str(search.recording_id)
    return {
        "id": str(search.id),
        "kind": search.kind,
        "artist": search.artist,
        "title": search.title,
        "recording_id": asked,
        "status": status_shown,
        "reason": reason,
        "reason_text": None if reason is None else manual.REASON_WORDS[reason],
        "joined": bool(
            asked and search.candidates and search.candidates[0]["recording_id"] != asked
        ),
        "requested_at": search.requested_at,
        "answered_at": search.answered_at,
        "candidates": search.candidates,
    }


@metadata_router.post(
    "/metadata/files/{file_id}/searches",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=None,
)
def search_by_hand(
    file_id: uuid.UUID,
    body: SearchRequest,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    """Queue a search; the lookup job asks it under the same limit and switch."""
    library = current_library(session)
    manual.admission_lock(session, library.id)
    if not is_enabled(session, _PROVIDER):
        return refused(request, "provider_off", "MusicBrainz is turned off.")
    if body.sound:
        if settings.acoustid_missing:
            return refused(request, "sound_not_set_up", "Identifying by sound is not set up.")
        if not is_enabled(session, _SOUND):
            return refused(request, "sound_off", "AcoustID is turned off.")
    answering = _answering(session, library.id)
    try:
        manual.request(
            session,
            library.id,
            file_id,
            artist=body.artist,
            title=body.title,
            recording=body.recording,
            sound=bool(body.sound),
            answering=answering,
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except answers.AnswerRefusedError as exc:
        session.rollback()
        return _refusal(request, exc)
    if not answering:
        queue.enqueue(
            session,
            kind=JobKind.METADATA_LOOKUP.value,
            pool="metadata",
            payload={
                "library_id": str(library.id),
                "run_id": str(uuid.uuid4()),
                "files": 0,
                "question": "manual",
            },
            max_attempts=1,
        )
    session.commit()
    return _file_detail(session, library, file_id)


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
    return refused(request, exc.code, exc.message, code)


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
            case ChooseAlbum():
                answers.choose_album(*about, body.release_id)
            case NoAlbum():
                answers.choose_album(*about, None)
            case CoverAnswer(choice="keep"):
                answers.keep_cover(*about)
            case CoverAnswer(choice="remove"):
                answers.remove_cover(*about)
            case CoverAnswer():
                assert body.release_id is not None  # noqa: S101
                assert body.asset_sha256 is not None  # noqa: S101
                answers.use_cover(*about, body.release_id, body.asset_sha256)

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
    filters = body.model_dump(mode="json", exclude={"kind", "respell"}, exclude_unset=True)
    lock_review(session, library.id)
    favour_hash_joins(session)
    if body.kind == "album":
        if isinstance(body.accepted_by, uuid.UUID):
            files = select(File.id).where(
                File.id.in_(_album_accepted(library.id, body.accepted_by))
            )
            if terms := search_terms(body.search):
                files = searched(files, terms)
        else:
            files = _in_state(library.id, AlbumState.CLEAR, search_terms(body.search))
        preview, left_out = answers.create_album_preview(
            session, library.id, files=files, filters=filters
        )
        respelled = {"artist": 0, "title": 0}
    elif body.kind == "cover":
        files = _in_state(library.id, CoverState.READY, search_terms(body.search))
        preview, left_out = answers.create_cover_preview(
            session, library.id, files=files, filters=filters
        )
        respelled = {"artist": 0, "title": 0}
    else:
        source = results.review(library.id)
        preview, respelled = answers.create_preview(
            session,
            library.id,
            files=_reviewed(session, library.id, source, body).where(_acceptable(source, body)),
            filters=filters,
            respell=body.respell,
        )
        left = preview.matched - preview.eligible
        left_out = {"no_longer_matched": left} if left else {}
    content = {
        "id": str(preview.id),
        "matched": preview.matched,
        "eligible": preview.eligible,
        "left_out": 0,
        "respelled": respelled,
        "exceptions": [
            {"code": code, "message": answers.SKIP_MEANING[code], "count": count}
            for code, count in left_out.items()
        ],
        "expires_at": preview.expires_at.isoformat(),
        "rule_suggestion": _rule_suggestion(session, preview, body),
    }
    session.commit()
    return content


def _rule_suggestion(
    session: Session, preview: MetadataAcceptPreview, body: AcceptPreviewRequest
) -> dict[str, Any] | None:
    """A rule that would do the same for tracks found later. Saved only if asked."""
    item = MetadataAcceptPreviewItem
    found = set(
        session.scalars(select(item.strength).where(item.preview_id == preview.id).distinct())
    )
    strengths = [name for name in ("named", "agrees") if name in found]
    if not strengths:
        return None
    return {
        "kind": "accept_match",
        "folder": (body.folder or "").strip("/") or None,
        "settings": {"strengths": strengths, "respell": sorted(body.respell)},
    }


def _preview_counts(session: Session, preview: MetadataAcceptPreview) -> int:
    """How many the owner left out."""
    item = MetadataAcceptPreviewItem
    return session.execute(
        select(func.count()).where(item.preview_id == preview.id, item.left_out)
    ).scalar_one()


def _paged(items: list[Any], total: int, page: int, page_size: int) -> dict[str, Any]:
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
    }


def _album_items(
    session: Session, preview: MetadataAcceptPreview, page: int, page_size: int
) -> list[dict[str, Any]]:
    item = MetadataAcceptPreviewItem
    rows = session.execute(
        select(
            item.file_id,
            item.release_id,
            item.fields,
            File.relative_path,
            FileTags.artist,
            FileTags.title,
            MetadataAlbum.release,
            *(getattr(FileTags, name) for name in RELEASE_FIELDS),
        )
        .join(File, File.id == item.file_id)
        .outerjoin(FileTags, FileTags.revision_id == item.revision_id)
        # A later lookup may have replaced it; confirming then skips the item.
        .outerjoin(MetadataAlbum, MetadataAlbum.file_id == item.file_id)
        .where(item.preview_id == preview.id)
        .order_by(item.position)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    listed = []
    for row in rows:
        release = row.release
        if release is None or release["id"] != str(row.release_id):
            # Only what was to be written is still known.
            values = {chosen["field"]: chosen["value"] for chosen in row.fields}
            release = {
                "id": str(row.release_id),
                "title": values.get("album"),
                "credit": values.get("album_artist"),
                "date": values.get("year"),
                "track": values.get("track_number"),
                "disc": values.get("disc_number"),
            }
        present = {name: getattr(row, name) for name in RELEASE_FIELDS}
        listed.append(
            {
                "file_id": str(row.file_id),
                "relative_path": row.relative_path,
                "artist": row.artist,
                "title": row.title,
                "album": row.album,
                "release": _release(release, present),
            }
        )
    return listed


def _cover_items(
    session: Session, preview: MetadataAcceptPreview, page: int, page_size: int
) -> list[dict[str, Any]]:
    item = MetadataAcceptPreviewItem
    favour_hash_joins(session)
    answered = effective_answers(preview.library_id)
    album = select(answered).where(answered.c.kind == "album").subquery()
    rows = session.execute(
        select(
            item.file_id,
            item.release_id,
            item.left_out,
            File.relative_path,
            FileTags.artist,
            FileTags.title,
            Asset.sha256,
            Asset.width,
            Asset.height,
            album.c.snapshot,
        )
        .join(File, File.id == item.file_id)
        .outerjoin(FileTags, FileTags.revision_id == item.revision_id)
        .join(Asset, Asset.sha256 == item.offered["asset_sha256"].astext)
        # A release changed since has no words here; confirming then skips the item.
        .outerjoin(
            album,
            and_(album.c.file_id == item.file_id, album.c.release_id == item.release_id),
        )
        .where(item.preview_id == preview.id)
        .order_by(item.position)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return [
        {
            "file_id": str(row.file_id),
            "relative_path": row.relative_path,
            "artist": row.artist,
            "title": row.title,
            "release": {
                "id": str(row.release_id),
                "title": None if row.snapshot is None else row.snapshot["title"],
                "credit": None if row.snapshot is None else row.snapshot["credit"],
                "url": release_url(row.release_id),
            },
            "cover": {"asset_sha256": row.sha256, "width": row.width, "height": row.height},
            "left_out": row.left_out,
        }
        for row in rows
    ]


@metadata_router.get("/metadata/accept-previews/{preview_id}/items")
def accept_preview_items(
    preview_id: uuid.UUID,
    session: SessionDep,
    _owner: OwnerDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=_MAX_PAGE_SIZE)] = 50,
) -> dict[str, Any]:
    preview = _accept_preview(session, preview_id)
    if preview.kind == "album":
        return _paged(
            _album_items(session, preview, page, page_size), preview.eligible, page, page_size
        )
    total = preview.eligible + _preview_counts(session, preview)
    if preview.kind == "cover":
        return _paged(_cover_items(session, preview, page, page_size), total, page, page_size)
    item = MetadataAcceptPreviewItem
    ids = select(item.file_id).where(item.preview_id == preview.id).order_by(item.position)
    listed = _match_items(session, preview, ids.offset((page - 1) * page_size).limit(page_size))
    return _paged(listed, total, page, page_size)


def _match_items(
    session: Session, preview: MetadataAcceptPreview, wanted: Any
) -> list[dict[str, Any]]:
    """The items of the files ``wanted`` selects, in its order."""
    item, candidate = MetadataAcceptPreviewItem, MetadataCandidate
    ids = list(session.scalars(wanted))
    found = session.execute(
        select(
            item.file_id,
            item.fields,
            item.strength,
            item.left_out,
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
        .where(item.preview_id == preview.id, is_one_of(item.file_id, ids))
    ).all()
    rows = {row.file_id: row for row in found}
    listed = []
    for row in (rows[file_id] for file_id in ids):
        new = {chosen["field"]: chosen["value"] for chosen in row.fields}
        listed.append(
            {
                "file_id": str(row.file_id),
                "relative_path": row.relative_path,
                "artist": row.artist,
                "title": row.title,
                "new_artist": new.get("artist"),
                "new_title": new.get("title"),
                "strength": row.strength,
                "changes": "both" if len(new) > 1 else next(iter(new), "nothing"),
                "left_out": row.left_out,
                "recording": {
                    "recording_id": str(row.recording_id),
                    "title": row.recording_title,
                    "artist": credit(row.artist_credit or []),
                    "url": recording_url(row.recording_id),
                },
            }
        )
    return listed


@metadata_router.get("/metadata/accept-previews/{preview_id}/sample", response_model=None)
def accept_preview_sample(
    preview_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
    page: Annotated[int, Query(ge=1)] = 1,
) -> dict[str, Any] | JSONResponse:
    """A few of each kind to check, always the same ones for one preview."""
    preview = _accept_preview(session, preview_id)
    if preview.kind == "album":
        return refused(request, "no_sample", "An album preview has no sample.")
    if preview.kind == "cover":
        return refused(request, "no_sample", "A cover preview has no sample.")
    item = MetadataAcceptPreviewItem

    def respells(name: str) -> Any:
        return item.fields.contains([{"field": name}])

    bucket = (item.strength, respells("artist"), respells("title"))
    shuffled = func.md5(func.concat(cast(item.preview_id, String), cast(item.file_id, String)))
    ranked = (
        select(
            item.file_id,
            shuffled.label("shuffled"),
            func.row_number().over(partition_by=bucket, order_by=shuffled).label("rank"),
        )
        .where(item.preview_id == preview.id)
        .subquery()
    )
    favour_hash_joins(session)
    total = preview.eligible + _preview_counts(session, preview)
    # Each kind in turn, so that they share the sample as evenly as there are of them.
    wanted = (
        select(ranked.c.file_id)
        .order_by(ranked.c.rank, ranked.c.shuffled)
        .offset((page - 1) * _SAMPLE)
        .limit(_SAMPLE)
    )
    listed = _match_items(session, preview, wanted)
    return _paged(listed, total, page, _SAMPLE)


@metadata_router.post("/metadata/accept-previews/{preview_id}/leave-out", response_model=None)
def leave_out_of_preview(
    preview_id: uuid.UUID,
    body: LeaveOutRequest,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    try:
        preview = answers.leave_out(session, library.id, preview_id, body.file_ids, body.left_out)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except answers.AnswerRefusedError as exc:
        session.rollback()
        return _refusal(request, exc)
    content = {
        "id": str(preview.id),
        "matched": preview.matched,
        "eligible": preview.eligible,
        "left_out": _preview_counts(session, preview),
        "expires_at": preview.expires_at.isoformat(),
    }
    session.commit()
    return content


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
        "left_out": _preview_counts(session, preview),
        "skips": [
            {"code": code, "message": message, "count": skips[code]}
            for code, message in answers.SKIP_MEANING.items()
            if code in skips
        ],
        "confirmed_at": None if preview.confirmed_at is None else preview.confirmed_at.isoformat(),
    }
    session.commit()
    return content


# ---------------------------------------------------------------------------
# Rules (ADR-0081)
# ---------------------------------------------------------------------------


def _ruled(
    request: Request, session: Session, work: Callable[[], dict[str, Any]]
) -> dict[str, Any] | JSONResponse:
    """Do one thing with the rules and commit it, or say why not."""
    try:
        content = work()
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except rules.RuleRefusedError as exc:
        session.rollback()
        code = status.HTTP_422_UNPROCESSABLE_CONTENT if exc.invalid else status.HTTP_409_CONFLICT
        return refused(request, exc.code, exc.message, code)
    session.commit()
    return content


def _one_rule(session: Session, library_id: uuid.UUID, rule_key: uuid.UUID) -> dict[str, Any]:
    found = rules.listed(session, library_id)["rules"]
    return next(rule for rule in found if rule["rule_key"] == str(rule_key))


@metadata_router.get("/metadata/rules")
def list_rules(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = resolve_library(session)
    if library is None:
        return {"rules": [], "revoked": []}
    return rules.listed(session, library.id)


@metadata_router.post("/metadata/rules/preview", response_model=None)
def preview_rule(
    body: RulePreviewRequest, request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    """What saving would do now. Saves nothing."""
    library = current_library(session)

    def work() -> dict[str, Any]:
        spec = rules.checked_spec(body.kind, body.folder, body.settings)
        found = rules.preview(session, library.id, spec, body.rule_key)
        return {
            "digest": found.digest,
            "sentence": found.sentence,
            "covers": found.covers,
            "approvals_ending": found.approvals_ending,
        }

    return _ruled(request, session, work)


def _save_rule(
    session: Session,
    request: Request,
    library_id: uuid.UUID,
    body: RuleRequest,
    rule_key: uuid.UUID | None,
) -> dict[str, Any] | JSONResponse:
    def work() -> dict[str, Any]:
        spec = rules.checked_spec(body.kind, body.folder, body.settings)
        key = rules.save(session, library_id, body.name, spec, body.digest, rule_key)
        return _one_rule(session, library_id, key)

    return _ruled(request, session, work)


@metadata_router.post("/metadata/rules", status_code=status.HTTP_201_CREATED, response_model=None)
def create_rule(
    body: RuleRequest, request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    return _save_rule(session, request, current_library(session).id, body, None)


@metadata_router.put("/metadata/rules/{rule_key}", response_model=None)
def edit_rule(
    rule_key: uuid.UUID,
    body: RuleRequest,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    return _save_rule(session, request, current_library(session).id, body, rule_key)


@metadata_router.get("/metadata/rules/{rule_key}/revoke-preview", response_model=None)
def preview_revoke_rule(
    rule_key: uuid.UUID, request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)

    def work() -> dict[str, Any]:
        found = rules.preview_revoke(session, library.id, rule_key)
        return {
            "digest": found.digest,
            "tracks": found.tracks,
            "albums": found.albums,
            "approvals_ending": found.approvals_ending,
        }

    return _ruled(request, session, work)


@metadata_router.post("/metadata/rules/{rule_key}/revoke", response_model=None)
def revoke_rule(
    rule_key: uuid.UUID,
    body: RevokeRequest,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)

    def work() -> dict[str, Any]:
        rules.revoke(session, library.id, rule_key, body.digest)
        return rules.listed(session, library.id)

    return _ruled(request, session, work)


# ---------------------------------------------------------------------------
# Tag problems
# ---------------------------------------------------------------------------


def _last_run(session: Session, library_id: uuid.UUID) -> SimulationRun | None:
    return session.scalar(
        select(SimulationRun)
        .where(
            SimulationRun.library_id == library_id,
            SimulationRun.status == SimulationStatus.COMPLETED.value,
        )
        .order_by(SimulationRun.started_at.desc())
        .limit(1)
    )


def _found(library_id: uuid.UUID, run_id: uuid.UUID | None, *columns: Any) -> Any:
    """What a run found about files that are still as it saw them."""
    problem = MetadataProblem
    return (
        select(*columns)
        .select_from(problem)
        .join(
            File,
            and_(
                File.id == problem.file_id,
                File.current_revision_id == problem.revision_id,
                File.state == FileState.PRESENT.value,
            ),
        )
        .where(problem.library_id == library_id, problem.run_id == run_id)
    )


def problem_tracks_now(
    session: Session, library_id: uuid.UUID, run_id: uuid.UUID
) -> dict[str, int]:
    """Tracks with each kind of problem, as ``/metadata/problems`` lists them now."""
    problem = MetadataProblem
    tracks = func.count(problem.file_id.distinct())
    query = _found(library_id, run_id, problem.kind, tracks)
    rows = session.execute(query.where(problem.action_id.is_(None)).group_by(problem.kind))
    return dict(rows.all())


def _counting_approvals(session: Session, library_id: uuid.UUID) -> list[uuid.UUID]:
    """The approvals that still apply, as the Catalogue's approved view judges them."""
    approved = select(ActionDecision.action_id).where(
        ActionDecision.library_id == library_id,
        ActionDecision.revoked_at.is_(None),
        ActionDecision.verdict == Verdict.APPROVED.value,
    )
    if session.scalar(approved.limit(1)) is None:
        return []
    source = projection.judged(library_id, conflicted_ids(session, library_id), approved)
    applying = projection.applies(source, projection.View.APPROVED)
    # A move changes a path, which no tag problem is about.
    tags_only = source.c.type != ActionType.MOVE_FILE.value
    return list(session.scalars(select(source.c.action_id).where(applying, tags_only)))


def _once_approved(approvals: list[uuid.UUID], query: Any) -> tuple[Any, Any]:
    """``query`` joined to the approvals, and what still holds once they are applied.

    An approved removal or change of the field settles a problem; an approved
    change that writes a bad value brings one.
    """
    change = func.jsonb_array_elements(Action.changes).table_valued("value")
    approved = (
        select(
            Action.target_file_id.label("file_id"),
            func.bool_or(Action.type == ActionType.QUARANTINE_FILE.value).label("removed"),
            func.array_agg(change.c.value.op("->>")("field")).label("fields"),
            func.array_agg(Action.id).label("ids"),
        )
        .select_from(Action)
        .join(change, true())
        .where(is_one_of(Action.id, approvals))
        .group_by(Action.target_file_id)
        .cte("approved_changes")
        .prefix_with("MATERIALIZED")
    )
    problem = MetadataProblem
    changed = func.coalesce(
        or_(
            and_(
                problem.kind == "credit",
                or_(*(literal(name) == any_(approved.c.fields) for name in ("artist", "title"))),
            ),
            problem.field == any_(approved.c.fields),
        ),
        False,
    )
    kept = approved.c.removed.is_not(True)
    still = and_(
        kept,
        or_(
            and_(problem.action_id.is_(None), ~changed),
            func.coalesce(problem.action_id == any_(approved.c.ids), False),
        ),
    )
    return query.outerjoin(approved, approved.c.file_id == problem.file_id), still


def _spelled_name(row: MetadataProblem) -> str:
    """The group of spellings a row is about, when it is about an artist's name."""
    if row.kind != "spelled" or row.field not in ("artist", "album_artist"):
        return ""
    return spelling_group(main_artist(row.value))


def _problems(
    session: Session, library_id: uuid.UUID, run_id: uuid.UUID, rows: list[MetadataProblem]
) -> list[dict[str, Any]]:
    groups = {group for row in rows if (group := _spelled_name(row))}
    links = artist_list.linked(session, library_id, run_id, groups) if groups else {}
    return [_problem(row) | {"artists": links.get(_spelled_name(row), [])} for row in rows]


def _problem(row: MetadataProblem) -> dict[str, Any]:
    return {
        "field": row.field,
        "kind": row.kind,
        "reason": row.reason,
        "reason_text": reason_words(row.field, row.reason, row.other, row.other_tracks),
        "value": row.value,
        "other": row.other,
        "other_file_id": None if row.other_file_id is None else str(row.other_file_id),
    }


def _file_problems(
    session: Session, library_id: uuid.UUID, file_id: uuid.UUID
) -> list[dict[str, Any]]:
    run = _last_run(session, library_id)
    if run is None:
        return []
    rows = session.scalars(
        _found(library_id, run.id, MetadataProblem)
        .where(MetadataProblem.file_id == file_id, MetadataProblem.action_id.is_(None))
        .order_by(MetadataProblem.id)
    )
    return _problems(session, library_id, run.id, list(rows))


@metadata_router.get("/metadata/problems/summary")
def problem_summary(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Tracks with each kind of problem, now and once approved."""
    library = resolve_library(session)
    counts = {kind: {"now": 0, "once_approved": 0} for kind in get_args(_ProblemKind)}
    run = None if library is None else _last_run(session, library.id)
    behind = False
    if library is not None and run is not None:
        behind = bool(inputs_changed(session, library.id, run))
        favour_hash_joins(session)
        problem = MetadataProblem
        tracks = func.count(problem.file_id.distinct())
        approvals = _counting_approvals(session, library.id)
        query, still = _once_approved(approvals, _found(library.id, run.id, problem.kind))
        for row in session.execute(
            query.add_columns(
                tracks.filter(problem.action_id.is_(None)).label("now"),
                tracks.filter(still).label("once_approved"),
            ).group_by(problem.kind)
        ):
            counts[row.kind] = {"now": row.now, "once_approved": row.once_approved}
    return {
        "kinds": counts,
        "simulated_at": None if run is None else run.finished_at,
        "behind": behind,
    }


@metadata_router.get("/metadata/problems")
def list_problems(
    session: SessionDep,
    _owner: OwnerDep,
    kind: _ProblemKind,
    field: Annotated[str | None, Query(max_length=32)] = None,
    view: Literal["now", "approved"] = "now",
    search: Annotated[str | None, Query(max_length=256)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=_MAX_PAGE_SIZE)] = 50,
) -> dict[str, Any]:
    library = resolve_library(session)
    terms = search_terms(search)
    run = None if library is None else _last_run(session, library.id)
    total, files = 0, []
    if library is not None and run is not None:
        favour_hash_joins(session)
        problem = MetadataProblem
        approvals = [] if view == "now" else _counting_approvals(session, library.id)

        def wanted(*columns: Any) -> Any:
            query = _found(library.id, run.id, *columns).where(problem.kind == kind)
            if field is not None:
                query = query.where(problem.field == field)
            if view == "now":
                return query.where(problem.action_id.is_(None))
            query, still = _once_approved(approvals, query)
            return query.where(still)

        listed = wanted(problem.file_id).distinct().subquery()
        matching = select(File.id).join(listed, listed.c.file_id == File.id)
        if terms:
            matching = searched(matching, terms)
        total = session.scalar(select(func.count()).select_from(matching.subquery())) or 0
        ids = list(
            session.scalars(
                matching.order_by(File.relative_path, File.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        found: dict[uuid.UUID, list[dict[str, Any]]] = {file_id: [] for file_id in ids}
        rows = list(
            session.scalars(
                wanted(problem).where(is_one_of(problem.file_id, ids)).order_by(problem.id)
            )
        )
        for row, body in zip(rows, _problems(session, library.id, run.id, rows), strict=True):
            found[row.file_id].append(body)
        shown = {
            row.id: row
            for row in session.execute(
                select(File.id, File.relative_path, FileTags.artist, FileTags.title)
                .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
                .where(is_one_of(File.id, ids))
            )
        }
        files = [
            {
                "file_id": str(file_id),
                "relative_path": shown[file_id].relative_path,
                "artist": shown[file_id].artist,
                "title": shown[file_id].title,
                "problems": found[file_id],
            }
            for file_id in ids
        ]
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
        "files": files,
    }


# ---------------------------------------------------------------------------
# Credit format
# ---------------------------------------------------------------------------


class CreditFormatRequest(_Body):
    mode: Literal["feat_in_title", "keep"]
    expected_version: int


def _credit_format(session: Session, library_id: uuid.UUID) -> dict[str, Any]:
    current = current_policies(session, library_id).get(PolicyKind.CREDIT_FORMAT)
    if current is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No credit format yet.")
    resting = session.scalar(
        select(func.count())
        .select_from(ActionDecision)
        .join(Action, Action.id == ActionDecision.action_id)
        .where(
            ActionDecision.library_id == library_id,
            ActionDecision.verdict == Verdict.APPROVED.value,
            ActionDecision.revoked_at.is_(None),
            Action.status == ActionStatus.PROPOSED.value,
            Action.evidence_class == EvidenceClass.CREDIT_FORMAT.value,
        )
    )
    return {
        "mode": current.rules["mode"],
        "version": current.version,
        "approvals_resting": resting or 0,
    }


@metadata_router.get("/metadata/credit-format")
def get_credit_format(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    return _credit_format(session, current_library(session).id)


@metadata_router.put("/metadata/credit-format", response_model=None)
def put_credit_format(
    body: CreditFormatRequest, request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    """Turn credit tidying on or off. Only tidying approvals rest on it."""
    library = current_library(session)
    try:
        saved = save_template(
            session,
            library.id,
            {"schema": 1, "mode": body.mode, "engine": 1},
            body.expected_version,
            kind=PolicyKind.CREDIT_FORMAT,
        )
    except TemplateChangedError:
        session.rollback()
        return refused(
            request,
            "credit_format_changed",
            "This setting has changed since you opened it. Load it again.",
        )
    version = saved.version
    session.commit()
    _logger.info("credit_format_saved", version=version)
    return _credit_format(session, library.id)
