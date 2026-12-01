"""Catalogue API: browsing, filtering, selection and the Overview.

Three requirements shape this module, and each is easy to get subtly wrong.

**Filtering and sorting are allowlisted** (``TECHNICAL_ARCHITECTURE.md`` §10).
A query parameter never reaches SQL as an identifier; it is looked up in a map
of permitted columns, and anything else is rejected. This is not only injection
defence — it also stops the API's surface quietly becoming "whatever columns
happen to exist".

**Bulk selection is frozen, not re-evaluated** (CAT-09, §10). "Select all 4,312
matching files" must mean *those* 4,312 files. A filter re-run at action time
would silently include files added since, which is how a bulk operation ends up
touching something nobody reviewed. So selection returns an exact count and a
stored snapshot of ids.

**The Overview never fabricates a value.** A metric whose analysis has not run
reports ``not_analysed``; one whose stage does not exist in this release reports
``unavailable``. Neither is zero, because zero means "I looked and found none"
and claiming that before looking is the single most misleading thing a
dashboard can do (CAT-08).
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, or_, select

from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.logging import get_logger
from trackledger.persistence.catalogue import (
    Asset,
    File,
    FileArtwork,
    FileRevision,
    FileState,
    FileTags,
    Library,
    ParseStatus,
    ScanRun,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

__all__ = ["MetricState", "catalogue_router"]

_logger = get_logger(__name__)

catalogue_router = APIRouter(tags=["catalogue"])

#: Columns a client may sort by. The key is the public name; the value is the
#: column. Anything not here is refused.
SORTABLE: dict[str, Any] = {
    "path": File.relative_path,
    "artist": FileTags.artist_normalised,
    "title": FileTags.title_normalised,
    "album": FileTags.album_normalised,
    "size": FileRevision.size_bytes,
    "duration": FileRevision.duration_seconds,
    "bitrate": FileRevision.bitrate_bps,
    "added": File.first_seen_at,
}

#: Issue filters, each a predicate over the joined catalogue rows. Named so the
#: Overview's counts and the Catalogue's filters are the same definition — a
#: count that opens a view showing a different number is worse than no count.
ISSUE_FILTERS: dict[str, Any] = {
    "missing_artist": or_(FileTags.artist.is_(None), FileTags.artist == ""),
    "missing_title": or_(FileTags.title.is_(None), FileTags.title == ""),
    "missing_album": or_(FileTags.album.is_(None), FileTags.album == ""),
    "no_tags": FileTags.has_tags.is_(False),
    "unreadable": FileRevision.parse_status != ParseStatus.OK.value,
    "no_bitrate": FileRevision.bitrate_bps.is_(None),
    "low_bitrate": FileRevision.bitrate_bps < 192_000,
}

MAX_PAGE_SIZE = 200
MAX_SELECTION = 100_000


class MetricState(BaseModel):
    """A single Overview number, with its honesty about provenance.

    ``state`` distinguishes four things a dashboard usually conflates:
    ``ok`` (measured), ``not_analysed`` (the scan has not run), ``in_progress``
    (it is running now) and ``unavailable`` (this release cannot measure it).
    """

    key: str
    label: str
    state: str
    count: int | None = None
    detail: str | None = None
    filter: str | None = None


class SelectionRequest(BaseModel):
    """Freeze the current filter into an explicit set of ids."""

    search: str | None = None
    state: str | None = None
    issue: str | None = None


def _base_query() -> Select[File, FileRevision, FileTags]:
    """Files with their current revision and tags.

    An outer join to tags, because a file with no readable tags must still
    appear — CAT-02's "explicit errors rather than silent omissions".
    """
    return (
        select(File, FileRevision, FileTags)
        .join(FileRevision, File.current_revision_id == FileRevision.id, isouter=True)
        .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True)
    )


def _apply_filters(query: Any, *, search: str | None, state: str | None, issue: str | None) -> Any:
    """Apply the shared filters to any catalogue query.

    Typed as ``Any`` deliberately. SQLAlchemy 2 types ``Select`` variadically by
    its selected entities, so this is called with
    ``Select[File, FileRevision, FileTags]`` from the listing and ``Select[int]``
    from the counts, and there is no annotation meaning "the same shape back"
    that satisfies both. The alternative is duplicating the predicates per call
    site, which is the worse trade: these are the single definition that the
    Overview's counts and the Catalogue's filters share, and a count that opens
    a view showing a different number is worse than no count at all.
    """
    if state:
        if state not in {s.value for s in FileState}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unknown state '{state}'.",
            )
        query = query.where(File.state == state)
    else:
        # Quarantined files are excluded from the active catalogue by default
        # (CAT-11), and missing ones are not present to act on.
        query = query.where(File.state.in_([FileState.PRESENT.value, FileState.UNSUPPORTED.value]))

    if issue:
        predicate = ISSUE_FILTERS.get(issue)
        if predicate is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Unknown issue filter '{issue}'. "
                    f"Expected one of: {', '.join(sorted(ISSUE_FILTERS))}."
                ),
            )
        query = query.where(predicate)

    if search:
        # Normalised columns, so a search matches regardless of case or
        # Unicode form. The original spelling is what gets displayed.
        pattern = f"%{search.strip().casefold()}%"
        query = query.where(
            or_(
                FileTags.artist_normalised.like(pattern),
                FileTags.title_normalised.like(pattern),
                FileTags.album_normalised.like(pattern),
                File.normalised_path.like(pattern),
            )
        )
    return query


def _row(file: File, revision: FileRevision | None, tags: FileTags | None) -> dict[str, Any]:
    return {
        "id": str(file.id),
        "path": file.relative_path,
        "state": file.state,
        "artist": tags.artist if tags else None,
        "title": tags.title if tags else None,
        "album": tags.album if tags else None,
        "genre": tags.genre if tags else None,
        "year": tags.year if tags else None,
        "track_number": tags.track_number if tags else None,
        "bpm": tags.bpm if tags else None,
        "musical_key": tags.musical_key if tags else None,
        "has_tags": bool(tags.has_tags) if tags else False,
        "size_bytes": revision.size_bytes if revision else None,
        "duration_seconds": revision.duration_seconds if revision else None,
        "bitrate_bps": revision.bitrate_bps if revision else None,
        "bitrate_mode": revision.bitrate_mode if revision else None,
        "sample_rate_hz": revision.sample_rate_hz if revision else None,
        "channels": revision.channels if revision else None,
        "parse_status": revision.parse_status if revision else None,
        "parse_error": revision.parse_error if revision else None,
        "sha256": revision.sha256 if revision else None,
    }


@catalogue_router.get("/catalogue/files")
def list_files(
    session: SessionDep,
    _owner: OwnerDep,
    search: Annotated[str | None, Query(max_length=256)] = None,
    state: Annotated[str | None, Query(max_length=32)] = None,
    issue: Annotated[str | None, Query(max_length=64)] = None,
    sort: Annotated[str, Query(max_length=32)] = "path",
    direction: Annotated[str, Query(pattern="^(asc|desc)$")] = "asc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
) -> dict[str, Any]:
    """A page of the catalogue, with server-side filtering and sorting."""
    column = SORTABLE.get(sort)
    if column is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Cannot sort by '{sort}'. Expected one of: {', '.join(sorted(SORTABLE))}.",
        )

    query = _apply_filters(_base_query(), search=search, state=state, issue=issue)

    total = session.execute(select(func.count()).select_from(query.subquery())).scalar_one()

    ordering = column.desc() if direction == "desc" else column.asc()
    rows = session.execute(
        query.order_by(ordering, File.relative_path).offset((page - 1) * page_size).limit(page_size)
    ).all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if total else 0,
        "files": [_row(file, revision, tags) for file, revision, tags in rows],
    }


@catalogue_router.post("/catalogue/selection")
def create_selection(
    body: SelectionRequest, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any]:
    """Freeze the current filter into an explicit list of file ids.

    CAT-09 and §10 both require this: a bulk operation must act on a snapshot
    with a known count, not on a filter re-evaluated later. Returning the ids
    makes what will be acted on inspectable before anything happens.
    """
    query = (
        _apply_filters(select(File.id), search=body.search, state=body.state, issue=body.issue)
        .join(FileRevision, File.current_revision_id == FileRevision.id, isouter=True)
        .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True)
    )

    ids = [str(row) for row in session.execute(query.limit(MAX_SELECTION + 1)).scalars()]
    truncated = len(ids) > MAX_SELECTION
    if truncated:
        ids = ids[:MAX_SELECTION]

    return {
        "count": len(ids),
        "truncated": truncated,
        "file_ids": ids,
        "filter": body.model_dump(exclude_none=True),
    }


@catalogue_router.get("/catalogue/files/{file_id}")
def get_file(file_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """One file in full: current revision, tags, raw frames and artwork."""
    row = session.execute(_base_query().where(File.id == file_id)).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such file.")

    file, revision, tags = row
    detail = _row(file, revision, tags)
    detail["normalised_path"] = file.normalised_path
    detail["first_seen_at"] = file.first_seen_at.isoformat()
    detail["raw_frames"] = list(tags.raw_frames) if tags else []
    detail["tag_versions"] = list(tags.tag_versions) if tags else []
    detail["artwork"] = _artwork_for(session, revision)
    detail["revisions"] = _revision_history(session, file)
    return detail


def _artwork_for(session: Session, revision: FileRevision | None) -> list[dict[str, Any]]:
    if revision is None:
        return []
    rows = session.execute(
        select(FileArtwork, Asset)
        .join(Asset, Asset.sha256 == FileArtwork.asset_sha256)
        .where(FileArtwork.revision_id == revision.id)
        .order_by(FileArtwork.position)
    ).all()
    return [
        {
            "sha256": asset.sha256,
            "mime_type": asset.mime_type,
            "width": asset.width,
            "height": asset.height,
            "size_bytes": asset.size_bytes,
            "picture_type": link.picture_type,
            "description": link.description,
            "has_thumbnail": asset.thumbnail_key is not None,
            "thumbnail_error": asset.thumbnail_error,
        }
        for link, asset in rows
    ]


def _revision_history(session: Session, file: File) -> list[dict[str, Any]]:
    rows = (
        session.execute(
            select(FileRevision)
            .where(FileRevision.file_id == file.id)
            .order_by(FileRevision.observed_at.desc())
            .limit(10)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(revision.id),
            "sha256": revision.sha256,
            "size_bytes": revision.size_bytes,
            "observed_at": revision.observed_at.isoformat(),
            "is_current": revision.id == file.current_revision_id,
        }
        for revision in rows
    ]


@catalogue_router.get("/catalogue/overview")
def overview(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Issue-driven Overview. The default landing page after a scan (CAT-08).

    Every count is either measured or explicitly labelled as not measured.
    Nothing is reported as zero before it has been looked at.
    """
    library = session.execute(select(Library).limit(1)).scalar_one_or_none()
    last_scan = session.execute(
        select(ScanRun).order_by(ScanRun.started_at.desc()).limit(1)
    ).scalar_one_or_none()

    scanned = last_scan is not None and last_scan.files_seen > 0
    running = last_scan is not None and last_scan.status == "running"

    metrics: list[MetricState] = []

    def measured(key: str, label: str, predicate: Any | None = None) -> None:
        if not scanned:
            metrics.append(
                MetricState(
                    key=key,
                    label=label,
                    state="in_progress" if running else "not_analysed",
                    detail=(
                        "A scan is running."
                        if running
                        else "No scan has completed yet, so this has not been measured."
                    ),
                )
            )
            return
        query = _apply_filters(
            select(func.count())
            .select_from(File)
            .join(FileRevision, File.current_revision_id == FileRevision.id, isouter=True)
            .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True),
            search=None,
            state=None,
            issue=None,
        )
        if predicate is not None:
            query = query.where(predicate)
        metrics.append(
            MetricState(
                key=key,
                label=label,
                state="ok",
                count=session.execute(query).scalar_one(),
                filter=key if key in ISSUE_FILTERS else None,
            )
        )

    measured("total_files", "Files in the catalogue")
    for key, label in (
        ("missing_artist", "Missing artist"),
        ("missing_title", "Missing title"),
        ("missing_album", "Missing album"),
        ("no_tags", "No tags at all"),
        ("unreadable", "Unreadable or malformed"),
        ("no_bitrate", "No bitrate recorded"),
        ("low_bitrate", "Below 192 kbps"),
    ):
        measured(key, label, ISSUE_FILTERS[key])

    # Stages that do not exist in this release. Reported as unavailable rather
    # than zero, so the page never implies the library is clean when it has
    # simply not been examined.
    for key, label, release in (
        ("duplicates", "Duplicate groups", "0.3"),
        ("missing_artwork", "Missing artwork", "0.6"),
        ("missing_bpm_key", "Missing BPM or key", "0.6"),
    ):
        metrics.append(
            MetricState(
                key=key,
                label=label,
                state="unavailable",
                detail=f"Arrives in release {release}.",
            )
        )

    return {
        "library": (
            {
                "id": str(library.id),
                "name": library.name,
                "root_path": library.root_path,
                "quarantine_path": library.quarantine_path,
                "exclusions": list(library.exclusions),
            }
            if library
            else None
        ),
        "last_scan": (
            {
                "id": str(last_scan.id),
                "mode": last_scan.mode,
                "status": last_scan.status,
                "coverage_complete": last_scan.coverage_complete,
                "files_seen": last_scan.files_seen,
                "files_added": last_scan.files_added,
                "files_updated": last_scan.files_updated,
                "files_unchanged": last_scan.files_unchanged,
                "files_missing": last_scan.files_missing,
                "errors": last_scan.errors,
                "inaccessible_paths": list(last_scan.inaccessible_paths),
                "started_at": last_scan.started_at.isoformat(),
                "finished_at": last_scan.finished_at.isoformat() if last_scan.finished_at else None,
            }
            if last_scan
            else None
        ),
        "metrics": [metric.model_dump() for metric in metrics],
    }


@catalogue_router.get("/catalogue/artwork/{sha256}")
def get_artwork(
    sha256: str, session: SessionDep, _owner: OwnerDep, thumbnail: bool = True
) -> Response:
    """Serve a stored image.

    The API mounts assets read-only, which is exactly right here: it serves
    what the workers wrote and can never modify it.
    """
    from pathlib import Path

    from trackledger.config import get_settings

    if len(sha256) != 64 or not all(c in "0123456789abcdef" for c in sha256.lower()):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Not a content hash."
        )

    asset = session.get(Asset, sha256)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such asset.")

    key = asset.thumbnail_key if (thumbnail and asset.thumbnail_key) else asset.storage_key
    root = Path(get_settings().assets_dir).resolve()
    path = (root / key).resolve()

    # The key comes from the database, but a path escape here would serve any
    # file the API can read, so containment is checked rather than assumed.
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset file missing.")

    media_type = "image/webp" if key.endswith(".webp") else (asset.mime_type or "image/jpeg")
    return Response(
        content=path.read_bytes(),
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


class ScanRequest(BaseModel):
    """Start a scan. Owner-initiated only; nothing scans on deployment."""

    mode: Annotated[str, Field(pattern="^(incremental|full)$")] = "incremental"


@catalogue_router.post("/catalogue/scans", status_code=status.HTTP_202_ACCEPTED)
def start_scan(body: ScanRequest, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Enqueue a library scan."""
    from trackledger.jobs import queue
    from trackledger.persistence.models import JobKind

    library = session.execute(select(Library).limit(1)).scalar_one_or_none()
    if library is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No library is configured. Set one in Settings first.",
        )

    running = session.execute(
        select(func.count()).select_from(ScanRun).where(ScanRun.status == "running")
    ).scalar_one()
    if running:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A scan is already running. Wait for it to finish, or cancel it.",
        )

    # No `with session.begin()` here: SQLAlchemy 2 autobegins on first use, and
    # the checks above have already queried, so opening an explicit transaction
    # raises "A transaction is already begun on this Session".
    job = queue.enqueue(
        session,
        kind=JobKind.LIBRARY_SCAN.value,
        pool="analysis",
        payload={"library_id": str(library.id), "mode": body.mode},
        max_attempts=1,  # A scan is resumable by re-running it, not by blind retry.
    )
    job_id = job.id
    session.commit()

    return {"job_id": str(job_id), "mode": body.mode, "state": "queued"}


@catalogue_router.get("/catalogue/scans")
def list_scans(session: SessionDep, _owner: OwnerDep, limit: int = 10) -> dict[str, Any]:
    """Recent scan runs, newest first."""
    bounded = max(1, min(limit, 50))
    runs = (
        session.execute(select(ScanRun).order_by(ScanRun.started_at.desc()).limit(bounded))
        .scalars()
        .all()
    )
    return {
        "scans": [
            {
                "id": str(run.id),
                "mode": run.mode,
                "status": run.status,
                "coverage_complete": run.coverage_complete,
                "files_seen": run.files_seen,
                "files_added": run.files_added,
                "files_updated": run.files_updated,
                "files_unchanged": run.files_unchanged,
                "files_missing": run.files_missing,
                "errors": run.errors,
                # `errors` is a count; `error` is what actually went wrong, and
                # `inaccessible_paths` says which parts of the tree could not
                # be read. Both were recorded but unreachable before 0.2.3.
                "error": run.error,
                "inaccessible_paths": list(run.inaccessible_paths),
                "started_at": run.started_at.isoformat(),
                "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            }
            for run in runs
        ]
    }
