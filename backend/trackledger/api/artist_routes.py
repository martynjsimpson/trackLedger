"""One name for each artist: what a simulation found, and the owner's mappings (ADR-0076)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.api.planning_routes import current_library, inputs_changed
from trackledger.enrichment.matching import credit
from trackledger.logging import get_logger
from trackledger.persistence.catalogue import File, FileTags
from trackledger.persistence.enrichment import MetadataDecision
from trackledger.persistence.library import resolve_library
from trackledger.persistence.planning import ArtistMapping, SimulationRun, SimulationStatus
from trackledger.planning import artist_list
from trackledger.planning.conflicts import favour_hash_joins, is_one_of
from trackledger.providers.musicbrainz import MusicBrainz, recording_url

__all__ = ["artist_router"]

_logger = get_logger(__name__)

artist_router = APIRouter(tags=["metadata"])

_MAX_PAGE_SIZE = 200
_Provider = Literal["musicbrainz"]
_State = Literal["several_spellings", "new_spelling", "chosen", "all"]
_Page = Annotated[int, Query(ge=1)]
_PageSize = Annotated[int, Query(ge=1, le=_MAX_PAGE_SIZE)]
_Spelling = Annotated[str, Field(max_length=10_000)]
_Spellings = Annotated[list[_Spelling], Field(max_length=500)]


class MappingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: _Spelling
    change: _Spellings = []
    keep: _Spellings = []
    unmatched: _Spellings = []

    def wanted(self) -> artist_list.Wanted:
        return artist_list.Wanted(self.name, self.change, self.keep, self.unmatched)


class ConfirmMappingRequest(MappingRequest):
    seen: str


_STATES: dict[str, Callable[[artist_list.Artist], bool]] = {
    "several_spellings": artist_list.several_spellings,
    "new_spelling": lambda artist: bool(artist_list.new_spellings(artist)),
    "chosen": lambda artist: artist.mapping is not None,
    "all": lambda _artist: True,
}


def _artist_url(provider: str, artist_id: str) -> str:
    assert provider == MusicBrainz.key  # noqa: S101
    return f"https://musicbrainz.org/artist/{artist_id}"


def _last_run(session: SessionDep, library_id: uuid.UUID) -> SimulationRun | None:
    return session.scalar(
        select(SimulationRun)
        .where(
            SimulationRun.library_id == library_id,
            SimulationRun.status == SimulationStatus.COMPLETED.value,
        )
        .order_by(SimulationRun.started_at.desc())
        .limit(1)
    )


def _freshness(
    session: SessionDep, library_id: uuid.UUID, run: SimulationRun | None
) -> dict[str, Any]:
    return {
        "simulated_at": None if run is None else run.finished_at,
        "behind": False if run is None else bool(inputs_changed(session, library_id, run)),
    }


def _paged(total: int, page: int, page_size: int) -> dict[str, int]:
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
    }


def _refused(request: Request, exc: artist_list.MappingRefusedError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT
        if exc.invalid
        else status.HTTP_409_CONFLICT,
        content={
            "code": exc.code,
            "message": exc.message,
            "correlation_id": getattr(request.state, "correlation_id", None),
        },
    )


def _missing(exc: LookupError) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))


def _summary_of(mapping: ArtistMapping | None) -> dict[str, Any] | None:
    if mapping is None:
        return None
    return {"id": str(mapping.id), "name": mapping.name, "decided_at": mapping.decided_at}


def _mapping_body(mapping: ArtistMapping) -> dict[str, Any]:
    return {
        "id": str(mapping.id),
        "name": mapping.name,
        "change": mapping.change,
        "keep": mapping.keep,
        "unmatched": mapping.unmatched,
        "decided_at": mapping.decided_at,
    }


def _row(artist: artist_list.Artist) -> dict[str, Any]:
    provider, artist_id = artist.identity
    return {
        "provider": provider,
        "artist_id": artist_id,
        "name": artist.name,
        "provider_name": artist.provider_name,
        "disambiguation": artist.disambiguation,
        "url": _artist_url(provider, artist_id),
        "tracks": artist.tracks,
    }


@artist_router.get("/metadata/artists/summary")
def artist_summary(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    counts = dict.fromkeys(("several_spellings", "new_spelling", "chosen", "all"), 0)
    library = resolve_library(session)
    if library is None:
        return {"counts": counts, "simulated_at": None, "behind": False}
    favour_hash_joins(session)
    run = _last_run(session, library.id)
    found = artist_list.artists(session, library.id, None if run is None else run.id)
    for artist in found.values():
        counts["all"] += 1
        counts["several_spellings"] += artist_list.several_spellings(artist)
        counts["new_spelling"] += bool(artist_list.new_spellings(artist))
        counts["chosen"] += artist.mapping is not None
    return {"counts": counts} | _freshness(session, library.id, run)


@artist_router.get("/metadata/artists")
def list_artists(
    session: SessionDep,
    _owner: OwnerDep,
    state: _State,
    search: Annotated[str | None, Query(max_length=256)] = None,
    page: _Page = 1,
    page_size: _PageSize = 50,
) -> dict[str, Any]:
    library = resolve_library(session)
    if library is None:
        return _paged(0, page, page_size) | {"artists": []}
    favour_hash_joins(session)
    run = _last_run(session, library.id)
    found = artist_list.artists(session, library.id, None if run is None else run.id)
    known = artist_list.known_as(found)
    wanted = _STATES[state]
    listed = sorted(
        (
            artist
            for artist in found.values()
            if wanted(artist) and (not search or artist_list.searched(artist, search.strip()))
        ),
        key=lambda a: (a.name.casefold(), a.identity[1]),
    )
    rows = [
        _row(artist)
        | {
            "spellings": len(artist.written),
            "new_spellings": len(artist_list.new_spellings(artist)),
            "shares_name": any(known[key] - {artist.identity} for key in artist.name_keys()),
            "mapping": _summary_of(artist.mapping),
        }
        for artist in listed[(page - 1) * page_size : page * page_size]
    ]
    return _paged(len(listed), page, page_size) | {"artists": rows}


def _detail(
    session: SessionDep, library_id: uuid.UUID, provider: str, artist_id: uuid.UUID
) -> dict[str, Any]:
    favour_hash_joins(session)
    run = _last_run(session, library_id)
    try:
        found = artist_list.detail(
            session, library_id, None if run is None else run.id, (provider, str(artist_id))
        )
    except LookupError as exc:
        raise _missing(exc) from exc
    artist = found["artist"]
    return (
        _row(artist)
        | {
            "not_found": artist.not_found,
            "shares_name": found["shares_name"],
            "spellings": found["spellings"],
            "unmatched": found["unmatched"],
            "mapping": None if artist.mapping is None else _mapping_body(artist.mapping),
            "history": [
                _mapping_body(mapping)
                | {"revoked_at": mapping.revoked_at, "revoke_reason": mapping.revoke_reason}
                for mapping in found["history"]
            ],
        }
        | _freshness(session, library_id, run)
    )


@artist_router.get("/metadata/artists/{provider}/{artist_id}")
def get_artist(
    provider: _Provider, artist_id: uuid.UUID, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any]:
    return _detail(session, current_library(session).id, provider, artist_id)


@artist_router.get("/metadata/artists/{provider}/{artist_id}/tracks")
def list_artist_tracks(
    provider: _Provider,
    artist_id: uuid.UUID,
    session: SessionDep,
    _owner: OwnerDep,
    spelling: Annotated[str | None, Query(max_length=10_000)] = None,
    unmatched: bool = False,
    page: _Page = 1,
    page_size: _PageSize = 50,
) -> dict[str, Any]:
    if unmatched and spelling is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Say which spelling to list.")
    library = current_library(session)
    favour_hash_joins(session)
    run = _last_run(session, library.id)
    listed, theirs = artist_list.track_ids(
        library.id,
        None if run is None else run.id,
        (provider, str(artist_id)),
        spelling,
        unmatched,
    )
    total = session.scalar(select(func.count()).select_from(listed.subquery())) or 0
    ids = list(
        session.scalars(
            select(File.id)
            .where(File.id.in_(listed))
            .order_by(File.relative_path, File.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    spellings: dict[uuid.UUID, set[str]] = {file_id: set() for file_id in ids}
    source = theirs.subquery()
    for file_id, written in session.execute(
        select(source.c.file_id, source.c.written).where(is_one_of(source.c.file_id, ids))
    ):
        spellings[file_id].add(written)
    matches = {
        file_id: (recording_id, snapshot)
        for file_id, recording_id, snapshot in session.execute(
            select(
                MetadataDecision.file_id,
                MetadataDecision.recording_id,
                MetadataDecision.snapshot,
            )
            .join(File, File.current_revision_id == MetadataDecision.revision_id)
            .where(
                File.id == MetadataDecision.file_id,
                is_one_of(MetadataDecision.file_id, ids),
                MetadataDecision.kind == "match",
                MetadataDecision.recording_id.is_not(None),
                MetadataDecision.revoked_at.is_(None),
            )
        )
    }
    shown = {
        row.id: row
        for row in session.execute(
            select(
                File.id,
                File.relative_path,
                FileTags.artist,
                FileTags.title,
                FileTags.album_artist,
            )
            .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
            .where(is_one_of(File.id, ids))
        )
    }
    tracks = []
    for file_id in ids:
        row, match = shown[file_id], matches.get(file_id)
        tracks.append(
            {
                "file_id": str(file_id),
                "relative_path": row.relative_path,
                "artist": row.artist,
                "title": row.title,
                "album_artist": row.album_artist,
                "spellings": sorted(spellings[file_id]),
                "match": None
                if match is None
                else {
                    "recording_id": str(match[0]),
                    "title": match[1]["title"],
                    "credit": credit(match[1]["artist_credit"]),
                    "url": recording_url(match[0]),
                },
            }
        )
    return _paged(total, page, page_size) | {"tracks": tracks}


@artist_router.post("/metadata/artists/{provider}/{artist_id}/preview", response_model=None)
def preview_mapping(
    provider: _Provider,
    artist_id: uuid.UUID,
    body: MappingRequest,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    favour_hash_joins(session)
    run = _last_run(session, library.id)
    try:
        counted, _wanted, _artist = artist_list.preview(
            session,
            library.id,
            None if run is None else run.id,
            (provider, str(artist_id)),
            body.wanted(),
        )
    except LookupError as exc:
        raise _missing(exc) from exc
    except artist_list.MappingRefusedError as exc:
        return _refused(request, exc)
    return counted


@artist_router.post("/metadata/artists/{provider}/{artist_id}/mapping", response_model=None)
def save_mapping(
    provider: _Provider,
    artist_id: uuid.UUID,
    body: ConfirmMappingRequest,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    favour_hash_joins(session)
    run = _last_run(session, library.id)
    try:
        artist_list.save(
            session,
            library.id,
            None if run is None else run.id,
            (provider, str(artist_id)),
            body.wanted(),
            body.seen,
        )
    except LookupError as exc:
        raise _missing(exc) from exc
    except artist_list.MappingRefusedError as exc:
        session.rollback()
        return _refused(request, exc)
    session.commit()
    _logger.info("artist_mapping_saved", artist_id=str(artist_id))
    return _detail(session, library.id, provider, artist_id)


@artist_router.post(
    "/metadata/artists/{provider}/{artist_id}/mapping/{mapping_id}/undo", response_model=None
)
def undo_mapping(
    provider: _Provider,
    artist_id: uuid.UUID,
    mapping_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    try:
        artist_list.undo(session, library.id, (provider, str(artist_id)), mapping_id)
    except LookupError as exc:
        raise _missing(exc) from exc
    except artist_list.MappingRefusedError as exc:
        session.rollback()
        return _refused(request, exc)
    session.commit()
    _logger.info("artist_mapping_withdrawn", artist_id=str(artist_id))
    return _detail(session, library.id, provider, artist_id)
