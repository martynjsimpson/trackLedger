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
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, Final

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Row, Select, and_, case, func, literal, or_, select, true
from sqlalchemy.dialects.postgresql import distinct_on

from trackledger.api.admission import refuse_if_busy
from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.api.job_table import shown_error
from trackledger.catalogue.formats import SUPPORTED_FORMATS, AudioCodec, Container
from trackledger.logging import get_logger
from trackledger.measurement import states
from trackledger.media.resolution import playable
from trackledger.persistence.analysis import EvidenceMechanism, FileEvidence
from trackledger.persistence.catalogue import (
    Asset,
    File,
    FileArtwork,
    FileKind,
    FileRevision,
    FileState,
    FileTags,
    ParseStatus,
    ScanRun,
    ScanStatus,
)
from trackledger.persistence.library import resolve_library
from trackledger.persistence.planning import (
    Action,
    ActionType,
    SimulationRun,
    SimulationStatus,
)
from trackledger.planning import projection
from trackledger.planning.conflicts import conflicted_ids, favour_hash_joins
from trackledger.planning.projection import TAG_FIELDS, View
from trackledger.planning.stages import Stage, stage_of
from trackledger.planning.validity import BLOCKED_MEANING, Blocked

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

__all__ = ["MetricState", "catalogue_router"]

_logger = get_logger(__name__)

catalogue_router = APIRouter(tags=["catalogue"])

#: Files this release can say anything about. CAT-02 requires the traversal to
#: inventory everything it finds, so the catalogue holds the artwork, playlists,
#: project files and stray backups that live alongside the music. Those have no
#: tags, no bitrate and no artist — not as a defect, but because the question
#: does not apply to them.
#:
#: Counting them as issues made the Overview useless on a real library: of
#: 14,198 files reported as "missing album", 6,676 were files that could not
#: have one. An issue count has to mean "this many files need attention", so
#: every issue predicate below is restricted to audio.
IS_AUDIO = File.state != FileState.UNSUPPORTED.value
IS_NOT_AUDIO = File.state == FileState.UNSUPPORTED.value

#: MP3 specifically, by the codec the reader detected — not by the file
#: extension, which is a claim rather than evidence.
#:
#: This exists because the 192 kbps threshold is an MP3 threshold. Applying it
#: across codecs would be meaningless for FLAC and actively wrong for ALAC,
#: whose container-declared bitrate is the *decoded* PCM rate: a 2-second ALAC
#: file occupying 34,875 bytes reports 1,411,200 bps. Every lossless file would
#: pass a "320 kbps and above" test while telling you nothing, and a
#: cross-codec quality number would be worse than no number.
IS_MP3 = FileRevision.container == Container.MP3.value

#: Files whose format this release reads but which were inventoried before it
#: could — the owner's FLAC and M4A files between upgrading to 0.2.5 and
#: running the next incremental scan. Reported so the figure can be watched
#: reaching zero rather than leaving the owner to wonder.
AWAITING_ANALYSIS = and_(IS_NOT_AUDIO, File.kind == FileKind.AUDIO_SUPPORTED.value)


#: Files a duplicate check can say something about.
COMPARABLE = and_(
    File.state == FileState.PRESENT.value,
    File.kind == FileKind.AUDIO_SUPPORTED.value,
    FileRevision.parse_status != ParseStatus.UNREADABLE.value,
)

#: The evidence a full check records for every comparable file. Payload is left
#: out: some formats never get a row.
_COMPARED_BY = (
    EvidenceMechanism.DECODED.value,
    EvidenceMechanism.FINGERPRINT.value,
    EvidenceMechanism.TEXT.value,
)


def _audio_only(predicate: Any) -> Any:
    """Restrict an issue predicate to files the issue can apply to."""
    return and_(IS_AUDIO, predicate)


@dataclass(frozen=True)
class Columns:
    """What filters, sorts and search read, in one state of the catalogue."""

    state: Any
    artist: Any
    title: Any
    album: Any
    artist_normalised: Any
    title_normalised: Any
    album_normalised: Any
    no_tags: Any
    no_artwork: Any
    bpm: Any
    musical_key: Any


OBSERVED = Columns(
    state=File.state,
    artist=FileTags.artist,
    title=FileTags.title,
    album=FileTags.album,
    artist_normalised=FileTags.artist_normalised,
    title_normalised=FileTags.title_normalised,
    album_normalised=FileTags.album_normalised,
    no_tags=FileTags.has_tags.is_(False),
    no_artwork=~select(FileArtwork.id).where(FileArtwork.revision_id == FileRevision.id).exists(),
    bpm=FileTags.bpm,
    musical_key=FileTags.musical_key,
)


def _projected(changed: Any, *, normalised: bool) -> Columns:
    """:data:`OBSERVED` with an overlay, outer-joined on the file id, laid over it."""

    def effective(name: str, observed: Any) -> Any:
        return func.coalesce(changed.c[name], observed)

    def form(name: str) -> Any:
        observed = getattr(FileTags, name)
        return effective(name, observed) if normalised else observed

    return Columns(
        state=case(
            (changed.c.removed.is_(True), literal(FileState.QUARANTINED.value)), else_=File.state
        ),
        artist=effective("artist", FileTags.artist),
        title=effective("title", FileTags.title),
        album=effective("album", FileTags.album),
        artist_normalised=form("artist_normalised"),
        title_normalised=form("title_normalised"),
        album_normalised=form("album_normalised"),
        no_tags=and_(OBSERVED.no_tags, *(changed.c[name].is_(None) for name in TAG_FIELDS)),
        no_artwork=or_(
            changed.c.artwork_removed.is_(True),
            and_(OBSERVED.no_artwork, changed.c.artwork.is_(None)),
        ),
        bpm=effective("bpm", FileTags.bpm),
        musical_key=effective("musical_key", FileTags.musical_key),
    )


def _sortable(columns: Columns) -> dict[str, Any]:
    """Columns a client may sort by, keyed by public name. Anything else is refused."""
    return {
        "path": File.relative_path,
        "artist": columns.artist_normalised,
        "title": columns.title_normalised,
        "album": columns.album_normalised,
        "size": FileRevision.size_bytes,
        "duration": FileRevision.duration_seconds,
        "bitrate": FileRevision.bitrate_bps,
        "added": File.first_seen_at,
    }


SORTABLE: dict[str, Any] = _sortable(OBSERVED)


def _issue_filters(columns: Columns) -> dict[str, Any]:
    """Issue filters, each a predicate over the joined catalogue rows.

    Named so the Overview's counts and the Catalogue's filters are the same
    definition: a count that opens a view showing a different number is worse
    than no count.
    """
    return {
        "missing_artist": _audio_only(or_(columns.artist.is_(None), columns.artist == "")),
        "missing_title": _audio_only(or_(columns.title.is_(None), columns.title == "")),
        "missing_album": _audio_only(or_(columns.album.is_(None), columns.album == "")),
        "no_tags": _audio_only(columns.no_tags),
        "unreadable": _audio_only(FileRevision.parse_status != ParseStatus.OK.value),
        "no_bitrate": _audio_only(FileRevision.bitrate_bps.is_(None)),
        # Scoped to MP3, and to a bitrate that was actually measured. See IS_MP3.
        "low_bitrate": _audio_only(and_(IS_MP3, FileRevision.bitrate_bps < 192_000)),
        # Embedded artwork only: what the file carries, for all three formats.
        "no_artwork": _audio_only(columns.no_artwork),
        # Blank as measuring means it: a tag of spaces holds nothing.
        "missing_bpm_key": _audio_only(
            or_(
                func.coalesce(func.btrim(columns.bpm), "") == "",
                func.coalesce(func.btrim(columns.musical_key), "") == "",
            )
        ),
        # Not issues: destinations. The Overview links here so these files have
        # somewhere to live other than everyone else's totals.
        "unsupported": IS_NOT_AUDIO,
        "unsupported_audio": and_(IS_NOT_AUDIO, File.kind == FileKind.AUDIO_UNSUPPORTED.value),
        "ancillary": and_(IS_NOT_AUDIO, File.kind == FileKind.ANCILLARY.value),
        "other_files": and_(IS_NOT_AUDIO, File.kind == FileKind.OTHER.value),
        "awaiting_analysis": AWAITING_ANALYSIS,
        "not_compared": and_(
            COMPARABLE,
            select(func.count())
            .where(
                FileEvidence.revision_id == FileRevision.id,
                FileEvidence.mechanism.in_(_COMPARED_BY),
            )
            .correlate(FileRevision)
            .scalar_subquery()
            < len(_COMPARED_BY),
        ),
    }


ISSUE_FILTERS: dict[str, Any] = _issue_filters(OBSERVED)

#: Containers and codecs a client may filter by. Allowlisted for the same
#: reason sorting is: a format never arrives as a string and reaches SQL.
FILTERABLE_CONTAINERS = {container.value for container in Container}
FILTERABLE_CODECS = {codec.value for codec in AudioCodec}

MAX_PAGE_SIZE = 200
#: What a listing shows when no state is asked for.
DEFAULT_STATES = [FileState.PRESENT.value, FileState.UNSUPPORTED.value]
MAX_SELECTION = 100_000

#: The file's extension, lowercased, or NULL when it has none. Anchored so a
#: dot in a *directory* name is not mistaken for one: "Mixes.2019/track" has no
#: extension. Verified against PostgreSQL 16 rather than assumed.
EXTENSION = func.lower(func.substring(File.relative_path, r"\.([^./]+)$"))

#: Bitrate bands for the distribution CAT-06 asks for. Edges chosen to match
#: the thresholds the Overview already uses, so the two agree.
#:
#: These edges are MP3 edges. They are applied *within* a codec, never across
#: codecs — `_bands` always takes a codec scope — because 192 kbps means
#: something for MP3, something different for AAC, and nothing at all for FLAC.
BITRATE_BANDS: list[tuple[str, int | None, int | None]] = [
    ("Below 128 kbps", None, 128_000),
    ("128-191 kbps", 128_000, 192_000),
    ("192-255 kbps", 192_000, 256_000),
    ("256-319 kbps", 256_000, 320_000),
    ("320 kbps and above", 320_000, None),
]

#: What a client may group the library by (CAT-09). Allowlisted for the same
#: reason sorting is: a grouping column never arrives as a string from a query.
#: Both are indexed, which is what makes grouping over a 50,000-row catalogue
#: answerable. Grouping on the normalised column and displaying the original
#: spelling means "Royksopp" and "Röyksopp" are one artist, shown as written.
BROWSABLE: dict[str, tuple[Any, Any]] = {
    "artist": (FileTags.artist_normalised, FileTags.artist),
    "album": (FileTags.album_normalised, FileTags.album),
}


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
    """Freeze the current filter into an explicit set of ids.

    Unknown fields are refused: an ignored filter would widen the selection.
    """

    model_config = ConfigDict(extra="forbid")

    # Same 256-character limit as the ``search`` query parameter.
    search: str | None = Field(default=None, max_length=256)
    state: str | None = None
    issue: str | None = None
    artist: str | None = None
    album: str | None = None
    format: str | None = None
    codec: str | None = None
    quality: str | None = None
    view: View = View.OBSERVED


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


# Search terms. The query is split on whitespace and every term must match
# (CAT-05). The 256-character query limit is enforced at the API edge; this
# bound is additional. Each term adds one OR of four LIKEs, so at most
# MAX_SEARCH_TERMS * 4 LIKE predicates are ever built, whatever the query. Eight
# covers a realistic "artist title album path-fragment" search with room to
# spare. Beyond it the query is rejected, not truncated: silently dropping
# terms would loosen the search and return files the user excluded.
MAX_SEARCH_TERMS = 8

# LIKE escape character. "/" rather than backslash, matching SQLAlchemy's
# own autoescape=True convention already used in persistence/library.py. It is
# passed as an explicit ESCAPE clause, so correctness does not depend on
# PostgreSQL's default escape or on standard_conforming_strings, and the
# literal needs no backslash handling anywhere between Python and the server.
LIKE_ESCAPE = "/"


def split_search_terms(search: str) -> list[str]:
    """Split a search string into normalised terms, in order.

    Splits on any run of whitespace (``str.split()``), so repeated or extra
    whitespace changes nothing, and casefolds each term to match the
    normalised columns. Terms are kept in order; the match is order-independent
    but the order is stable for callers. A blank query yields no terms.

    Raises ``ValueError`` if there are more than ``MAX_SEARCH_TERMS``.
    """
    terms = search.casefold().split()
    if len(terms) > MAX_SEARCH_TERMS:
        raise ValueError(f"Search accepts at most {MAX_SEARCH_TERMS} words; got {len(terms)}.")
    return terms


def escape_like(term: str) -> str:
    """Escape LIKE metacharacters so ``term`` matches literally.

    The escape character is escaped first, then ``%`` and ``_``.
    """
    return (
        term.replace(LIKE_ESCAPE, LIKE_ESCAPE + LIKE_ESCAPE)
        .replace("%", LIKE_ESCAPE + "%")
        .replace("_", LIKE_ESCAPE + "_")
    )


def like_contains_pattern(term: str) -> str:
    """The ``%term%`` substring pattern for an already-casefolded term."""
    return f"%{escape_like(term)}%"


def _apply_filters(
    query: Any,
    *,
    search: str | None,
    state: str | None,
    issue: str | None,
    artist: str | None = None,
    album: str | None = None,
    file_format: str | None = None,
    codec: str | None = None,
    quality: str | None = None,
    columns: Columns = OBSERVED,
) -> Any:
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
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unknown state '{state}'.",
            )
        query = query.where(columns.state == state)
    else:
        # Quarantined files are excluded from the active catalogue by default
        # (CAT-11), and missing ones are not present to act on.
        query = query.where(columns.state.in_(DEFAULT_STATES))

    if issue:
        predicate = _issue_filters(columns).get(issue)
        if predicate is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Unknown issue filter '{issue}'. "
                    f"Expected one of: {', '.join(sorted(ISSUE_FILTERS))}."
                ),
            )
        query = query.where(predicate)

    # Container and codec, matched on what the reader detected rather than on
    # the file extension. An `.m4a` holding ALAC and one holding AAC share an
    # extension and nothing else that matters here.
    if file_format:
        if file_format not in FILTERABLE_CONTAINERS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Unknown format '{file_format}'. "
                    f"Expected one of: {', '.join(sorted(FILTERABLE_CONTAINERS))}."
                ),
            )
        query = query.where(FileRevision.container == file_format)
    if codec:
        if codec not in FILTERABLE_CODECS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Unknown codec '{codec}'. "
                    f"Expected one of: {', '.join(sorted(FILTERABLE_CODECS))}."
                ),
            )
        query = query.where(FileRevision.audio_codec == codec)

    if quality:
        measure, _, reading = quality.partition(":")
        if measure not in states.FILTERED_QUALITY or reading not in states.quality_states(measure):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unknown audio sign filter '{quality}'.",
            )
        query = query.where(states.has_quality(measure, reading))

    # Exact-value filters, matched on the same normalised column the browse
    # view groups by, so the count on a browse row and the number of files its
    # drill-down shows are necessarily the same.
    if artist is not None:
        query = query.where(columns.artist_normalised == artist.strip().casefold())
    if album is not None:
        query = query.where(columns.album_normalised == album.strip().casefold())

    if search:
        try:
            terms = split_search_terms(search)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc
        # Every term must match, and each term may match any of the four
        # fields (CAT-05). Normalised columns, so a search matches regardless
        # of case or Unicode form. The original spelling is what gets displayed.
        for term in terms:
            pattern = like_contains_pattern(term)
            query = query.where(
                or_(
                    columns.artist_normalised.like(pattern, escape=LIKE_ESCAPE),
                    columns.title_normalised.like(pattern, escape=LIKE_ESCAPE),
                    columns.album_normalised.like(pattern, escape=LIKE_ESCAPE),
                    File.normalised_path.like(pattern, escape=LIKE_ESCAPE),
                )
            )
    return query


def _row(file: File, revision: FileRevision | None, tags: FileTags | None) -> dict[str, Any]:
    return {
        "id": str(file.id),
        "revision_id": str(revision.id) if revision else None,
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
        # How the bitrate was obtained, sent with the bitrate itself so a
        # client cannot show the number without the means of reading it.
        "bitrate_source": revision.bitrate_source if revision else None,
        "sample_rate_hz": revision.sample_rate_hz if revision else None,
        "channels": revision.channels if revision else None,
        "kind": file.kind,
        "container": revision.container if revision else None,
        "audio_codec": revision.audio_codec if revision else None,
        "codec": revision.codec if revision else None,
        "lossless": revision.lossless if revision else None,
        "bit_depth": revision.bit_depth if revision else None,
        "parse_status": revision.parse_status if revision else None,
        "parse_error": revision.parse_error if revision else None,
        "sha256": revision.sha256 if revision else None,
    }


@dataclass(frozen=True)
class _Projected:
    view: View
    applied: Any
    changed: Any
    columns: Columns


def _project(session: Session, view: View, *, normalised: bool) -> _Projected | None:
    """The overlay for ``view``, or ``None`` when observed rows are the answer."""
    library = resolve_library(session)
    if view is View.OBSERVED or library is None:
        return None
    applied = projection.applying_once(session, library.id)
    changed = projection.overlay(applied, view, normalised=normalised)
    return _Projected(view, applied, changed, _projected(changed, normalised=normalised))


def _first_artwork(session: Session, revision_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    return dict(
        session.execute(
            select(FileArtwork.revision_id, FileArtwork.asset_sha256)
            .where(FileArtwork.revision_id.in_(revision_ids))
            .ext(distinct_on(FileArtwork.revision_id))
            .order_by(FileArtwork.revision_id, FileArtwork.position)
        ).all()
    )


_CHANGE_ORDER = ("state", "artwork", *TAG_FIELDS)


def _project_rows(session: Session, projected: _Projected, found: Any, rows: list[Any]) -> None:
    """Lay what applies over each listed row, recording the observed value beside it."""
    if not found:
        return
    applied = projected.applied
    statement = select(applied).where(
        applied.c.target_file_id.in_([file.id for file, _revision, _tags in found])
    )
    if projected.view is View.APPROVED:
        statement = statement.where(applied.c.approved)
    by_file: dict[uuid.UUID, list[Any]] = {}
    for action in session.execute(statement):
        by_file.setdefault(action.target_file_id, []).append(action)
    artwork = _first_artwork(session, [r.id for f, r, _t in found if f.id in by_file and r])

    for (file, revision, tags), row in zip(found, rows, strict=True):
        changes = []
        for action in by_file.get(file.id, []):
            for change in action.changes:
                name, after = change["field"], change["after"]
                if name == "state":
                    observed = file.state
                    row["state"] = after
                elif name == "artwork":
                    observed = artwork.get(revision.id) if revision else None
                else:
                    observed = getattr(tags, name) if tags else None
                    row["has_tags"] = True
                    if name in row:
                        row[name] = after
                changes.append(
                    {
                        "field": name,
                        "observed": observed,
                        "projected": after,
                        "action_id": str(action.action_id),
                        "approved": action.approved,
                    }
                )
        row["projected_changes"] = sorted(changes, key=lambda c: _CHANGE_ORDER.index(c["field"]))


@catalogue_router.get("/catalogue/files")
def list_files(
    session: SessionDep,
    _owner: OwnerDep,
    search: Annotated[str | None, Query(max_length=256)] = None,
    state: Annotated[str | None, Query(max_length=32)] = None,
    issue: Annotated[str | None, Query(max_length=64)] = None,
    artist: Annotated[str | None, Query(max_length=512)] = None,
    album: Annotated[str | None, Query(max_length=512)] = None,
    file_format: Annotated[str | None, Query(alias="format", max_length=16)] = None,
    codec: Annotated[str | None, Query(max_length=16)] = None,
    quality: Annotated[str | None, Query(max_length=32)] = None,
    sort: Annotated[str, Query(max_length=32)] = "path",
    direction: Annotated[str, Query(pattern="^(asc|desc)$")] = "asc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    view: View = View.OBSERVED,
) -> dict[str, Any]:
    """A page of the catalogue, with server-side filtering and sorting."""
    if sort not in SORTABLE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Cannot sort by '{sort}'. Expected one of: {', '.join(sorted(SORTABLE))}.",
        )

    projected = _project(
        session,
        view,
        normalised=bool(search)
        or artist is not None
        or album is not None
        or sort in projection.NORMALISED_FIELDS,
    )
    columns, base = OBSERVED, _base_query()
    if projected is not None:
        columns = projected.columns
        base = base.outerjoin(projected.changed, projected.changed.c.file_id == File.id)
    column = _sortable(columns)[sort]

    query = _apply_filters(
        base,
        columns=columns,
        search=search,
        state=state,
        issue=issue,
        artist=artist,
        album=album,
        file_format=file_format,
        codec=codec,
        quality=quality,
    )

    total = session.execute(select(func.count()).select_from(query.subquery())).scalar_one()

    ordering = column.desc() if direction == "desc" else column.asc()
    rows = session.execute(
        query.order_by(ordering, File.relative_path).offset((page - 1) * page_size).limit(page_size)
    ).all()

    library = resolve_library(session)
    listed = [
        dict(
            _row(file, revision, tags),
            playable=playable(file, revision, library),
            projected_changes=[],
        )
        for file, revision, tags in rows
    ]
    if projected is not None:
        _project_rows(session, projected, rows, listed)
    return {
        "view": view.value,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if total else 0,
        "files": listed,
    }


def selection_query(session: Session, body: SelectionRequest) -> tuple[Any, Any]:
    """Ids of the files ``body`` matches, and what :func:`~.projection.applying_once`
    answered for its view, if it was asked.
    """
    projected = _project(
        session,
        body.view,
        normalised=bool(body.search) or body.artist is not None or body.album is not None,
    )
    query = (
        _apply_filters(
            select(File.id),
            columns=OBSERVED if projected is None else projected.columns,
            search=body.search,
            state=body.state,
            issue=body.issue,
            artist=body.artist,
            album=body.album,
            file_format=body.format,
            codec=body.codec,
            quality=body.quality,
        )
        .join(FileRevision, File.current_revision_id == FileRevision.id, isouter=True)
        .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True)
    )
    if projected is None:
        return query, None
    changed = projected.changed
    return query.outerjoin(changed, changed.c.file_id == File.id), projected.applied


@catalogue_router.post("/catalogue/selection")
def create_selection(
    body: SelectionRequest, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any]:
    """Freeze the current filter into an explicit list of file ids.

    CAT-09 and §10 both require this: a bulk operation must act on a snapshot
    with a known count, not on a filter re-evaluated later. Returning the ids
    makes what will be acted on inspectable before anything happens.
    """
    query, _applied = selection_query(session, body)

    ids = [str(row) for row in session.execute(query.limit(MAX_SELECTION + 1)).scalars()]
    truncated = len(ids) > MAX_SELECTION
    if truncated:
        ids = ids[:MAX_SELECTION]

    return {
        "view": body.view.value,
        "count": len(ids),
        "truncated": truncated,
        "file_ids": ids,
        # `view` appears here only when it is not the default.
        "filter": body.model_dump(mode="json", exclude_none=True, exclude_defaults=True),
    }


@catalogue_router.get("/catalogue/files/{file_id}")
def get_file(file_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """One file in full: current revision, tags, raw frames and artwork."""
    row = session.execute(_base_query().where(File.id == file_id)).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such file.")

    file, revision, tags = row
    detail = _row(file, revision, tags)
    detail["playable"] = playable(file, revision, resolve_library(session))
    detail["normalised_path"] = file.normalised_path
    detail["first_seen_at"] = file.first_seen_at.isoformat()
    detail["raw_frames"] = list(tags.raw_frames) if tags else []
    detail["tag_versions"] = list(tags.tag_versions) if tags else []
    detail["artwork"] = _artwork_for(session, revision)
    detail["revisions"] = _revision_history(session, file)
    detail["quality"] = (
        None if revision is None else states.quality_of(session, [revision.id]).get(revision.id)
    )
    return detail


_METRICS = (
    ("audio_files", "Audio files"),
    ("set_aside", "Set aside"),
    ("missing_artist", "Missing artist"),
    ("missing_title", "Missing title"),
    ("missing_album", "Missing album"),
    ("no_tags", "No tags at all"),
    ("no_artwork", "No embedded artwork"),
    ("missing_bpm_key", "Missing BPM or key"),
)


def _metric_predicate(key: str, columns: Columns) -> Any:
    """Exactly what the file list counts for the same view and filter."""
    if key == "set_aside":
        return columns.state == FileState.QUARANTINED.value
    predicate = IS_AUDIO if key == "audio_files" else _issue_filters(columns)[key]
    return and_(columns.state.in_(DEFAULT_STATES), predicate)


def projection_counts(session: Session, library_id: uuid.UUID) -> Row[Any]:
    """Every projection figure in one statement: each metric in each view, and the totals.

    Moves are counted only by the ``moves`` totals (ADR-0095).
    Call :func:`favour_hash_joins` first.
    """
    source = projection.judged(library_id, conflicted_ids(session, library_id))
    move = source.c.type == ActionType.MOVE_FILE.value
    every = and_(~move, projection.applies(source, View.ALL_PROPOSED))
    approved = and_(~move, projection.applies(source, View.APPROVED))
    applied = (
        select(
            source.c.action_id,
            source.c.type,
            source.c.target_file_id,
            source.c.changes,
            source.c.approved,
        )
        .where(every)
        .cte()
        .prefix_with("MATERIALIZED")
    )

    states = {View.OBSERVED: OBSERVED}
    overlays = []
    for view in (View.APPROVED, View.ALL_PROPOSED):
        changed = projection.overlay(applied, view)
        overlays.append(changed)
        states[view] = _projected(changed, normalised=False)
    counted = (
        select(
            *(
                func.count().filter(_metric_predicate(key, columns)).label(f"{key}__{view.value}")
                for key, _label in _METRICS
                for view, columns in states.items()
            )
        )
        .select_from(File)
        .join(FileRevision, File.current_revision_id == FileRevision.id, isouter=True)
        .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True)
    )
    for changed in overlays:
        counted = counted.outerjoin(changed, changed.c.file_id == File.id)
    metrics = counted.subquery()

    waits = projection.waiting_counts(session, library_id, source)
    stale = source.c.code.is_not(None)
    wanted = and_(~move, ~source.c.rejected)
    held_approval = and_(~move, source.c.approved)
    targets = func.count(func.distinct(source.c.target_file_id))
    totals = (
        select(
            func.count().filter(approved).label("approved_applied"),
            targets.filter(approved).label("approved_files"),
            func.count().filter(held_approval, stale).label("needs_revalidation"),
            func.count().filter(held_approval, ~stale, source.c.conflicting).label("contested"),
            func.count().filter(approved, waits.c.count.is_not(None)).label("waiting"),
            func.count().filter(every).label("all_applied"),
            targets.filter(every).label("all_files"),
            func.count().filter(wanted, stale).label("out_of_date"),
            func.count().filter(wanted, ~stale, source.c.conflicting).label("conflicting"),
            func.count().filter(~move, source.c.rejected).label("rejected"),
            func.count().filter(held_approval, source.c.conflicting).label("approved_conflicting"),
            *(
                func.count()
                .filter(~move, stage_of(source, waits) == stage.value)
                .label(stage.value)
                for stage in Stage
            ),
            func.count().filter(move).label("moves"),
            # Planning again would only end one whose file may be removed.
            func.count()
            .filter(move, ~source.c.rejected, source.c.code != Blocked.MAY_BE_REMOVED.value)
            .label("moves_out_of_date"),
            *(
                func.count()
                .filter(move, stage_of(source, waits) == stage.value)
                .label(f"moves_{stage.value}")
                for stage in Stage
            ),
        )
        .select_from(source)
        .outerjoin(waits, waits.c.action_id == source.c.action_id)
        .subquery()
    )
    return session.execute(select(metrics, totals).join_from(metrics, totals, true())).one()


@catalogue_router.get("/catalogue/projection")
def compare_states(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """The observed, approved and all-proposed states counted side by side."""
    library = resolve_library(session)
    if library is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No library is configured. Set one in Settings first.",
        )
    favour_hash_joins(session)
    last = session.scalar(
        select(SimulationRun)
        .where(
            SimulationRun.library_id == library.id,
            SimulationRun.status == SimulationStatus.COMPLETED.value,
        )
        .order_by(SimulationRun.started_at.desc())
        .limit(1)
    )
    row = projection_counts(session, library.id)
    found = row._mapping
    states = tuple(View)

    return {
        "simulated": last is not None,
        "last_run_finished_at": (
            last.finished_at.isoformat() if last and last.finished_at else None
        ),
        "metrics": [
            {
                "key": key,
                "label": label,
                **{view.value: found[f"{key}__{view.value}"] for view in states},
                "filter": key if key in ISSUE_FILTERS else None,
            }
            for key, label in _METRICS
        ],
        "approved": {
            "applied": row.approved_applied,
            "files_affected": row.approved_files,
            "needs_revalidation": row.needs_revalidation,
            "contested": row.contested,
            "waiting": row.waiting,
        },
        "all_proposed": {
            "applied": row.all_applied,
            "files_affected": row.all_files,
            "out_of_date": row.out_of_date,
            "conflicting": row.conflicting,
        },
        "rejected": row.rejected,
    }


@catalogue_router.get("/catalogue/files/{file_id}/projection")
def project_file(file_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """One file's tags, artwork and state in all three states, and what was left out."""
    row = session.execute(_base_query().where(File.id == file_id)).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such file.")
    file, revision, tags = row
    source = projection.judged_for_files(session, file.library_id, [file.id])
    waits = projection.waiting_counts(session, file.library_id, source)
    proposals = session.execute(
        select(source, Action.target_file_id, waits.c.count.label("waiting"))
        .join(Action, Action.id == source.c.action_id)
        .outerjoin(waits, waits.c.action_id == source.c.action_id)
        # The view compares what files hold, so moves are not part of it (ADR-0095).
        .where(source.c.target_file_id == file.id, source.c.type != ActionType.MOVE_FILE.value)
        .order_by(source.c.type, source.c.facet, source.c.action_id)
    ).all()

    observed: dict[str, Any] = {name: getattr(tags, name) if tags else None for name in TAG_FIELDS}
    observed["artwork"] = (
        _first_artwork(session, [revision.id]).get(revision.id) if revision else None
    )
    observed["state"] = file.state
    changes: dict[str, dict[str, tuple[str, str]]] = {"approved": {}, "proposed": {}}
    not_applied, held = [], []
    for proposal in proposals:
        if proposal.rejected:
            continue
        if proposal.code is not None or proposal.conflicting:
            reason = Blocked(proposal.code or Blocked.CONFLICTING.value)
            not_applied.append(
                {
                    "action_id": str(proposal.action_id),
                    "type": proposal.type,
                    "facet": proposal.facet,
                    "changes": proposal.changes,
                    "decision": "approved" if proposal.approved else None,
                    "reason": reason.value,
                    "message": BLOCKED_MEANING[reason],
                }
            )
            continue
        for change in proposal.changes:
            entry = (change["after"], str(proposal.action_id))
            changes["proposed"][change["field"]] = entry
            if proposal.approved:
                changes["approved"][change["field"]] = entry
        if proposal.approved and proposal.waiting:
            held.append({"action_id": str(proposal.action_id), "count": proposal.waiting})

    def in_states(name: str) -> dict[str, Any]:
        approved = changes["approved"].get(name, (observed[name], None))
        proposed = changes["proposed"].get(name, (observed[name], None))
        return {
            "observed": observed[name],
            "approved": approved[0],
            "all_proposed": proposed[0],
            "approved_action_id": approved[1],
            "proposed_action_id": proposed[1],
        }

    return {
        "file_id": str(file.id),
        "path": file.relative_path,
        "state": in_states("state"),
        "fields": [{"field": name, **in_states(name)} for name in (*TAG_FIELDS, "artwork")],
        "not_applied": not_applied,
        "waiting": held,
    }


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
            # Which native structure the image came from, because what a missing
            # picture type means depends on it: an MP4 cover atom never carries
            # one, so NULL there is the format's limit rather than a gap.
            "source": link.source,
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
            "parse_status": revision.parse_status,
            "container": revision.container,
            "audio_codec": revision.audio_codec,
            # Which reader produced it. A revision carrying an older version is
            # one the next incremental scan will redo.
            "reader_version": revision.observer_version,
            "is_current": revision.id == file.current_revision_id,
        }
        for revision in rows
    ]


def scan_history(session: Session) -> tuple[ScanRun | None, bool, bool]:
    """``(last scan, whether the library has been measured, whether a scan is running)``."""
    last_scan = session.execute(
        select(ScanRun).order_by(ScanRun.started_at.desc()).limit(1)
    ).scalar_one_or_none()

    running = last_scan is not None and last_scan.status == ScanStatus.RUNNING.value
    # A completed scan that read the whole of an empty library has measured it.
    # An interrupted one that saved nothing says nothing either way.
    scanned = not running and (
        session.scalar(
            select(ScanRun.id)
            .where(
                ScanRun.status != ScanStatus.RUNNING.value,
                or_(
                    ScanRun.files_seen > 0,
                    and_(
                        ScanRun.status == ScanStatus.COMPLETED.value,
                        ScanRun.coverage_complete,
                    ),
                ),
            )
            .limit(1)
        )
        is not None
    )
    return last_scan, scanned, running


@catalogue_router.get("/catalogue/overview")
def overview(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Issue-driven Overview. The default landing page after a scan (CAT-08).

    Every count is either measured or explicitly labelled as not measured.
    Nothing is reported as zero before it has been looked at.
    """
    library = resolve_library(session)
    last_scan, scanned, running = scan_history(session)

    metrics: list[MetricState] = []

    def measured(
        key: str, label: str, predicate: Any | None = None, detail: str | None = None
    ) -> None:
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
                detail=detail,
                filter=key if key in ISSUE_FILTERS else None,
            )
        )

    measured("total_files", "Files in the catalogue")
    # Stated separately so the issue counts below have a denominator the page
    # actually shows: audio + unsupported reconciles to the catalogue total.
    measured(
        "audio_files",
        "Audio files",
        IS_AUDIO,
        detail="The files the issue counts below are measured against.",
    )
    measured(
        "unsupported",
        "Not analysed",
        ISSUE_FILTERS["unsupported"],
        detail="Inventoried but not parsed. The three figures below break this down.",
    )
    # The breakdown of what "not analysed" is made of. Before 0.2.5 a WAV
    # master and a cover image were both simply "unsupported", so "you have 132
    # WAVs" was a fact the catalogue held and could not report. These four
    # partition the figure above exactly: every file counted there appears in
    # precisely one of them.
    measured(
        "awaiting_analysis",
        "Awaiting analysis",
        ISSUE_FILTERS["awaiting_analysis"],
        detail=(
            "A supported format inventoried before this release could read it. "
            "Run a scan for changes and this reaches zero."
        ),
    )
    measured(
        "unsupported_audio",
        "Unsupported audio",
        ISSUE_FILTERS["unsupported_audio"],
        detail="Audio this release inventories but does not parse, such as WAV and WMA.",
    )
    measured(
        "ancillary",
        "Ancillary files",
        ISSUE_FILTERS["ancillary"],
        detail="Artwork, playlists, logs and notes that live alongside the music.",
    )
    measured(
        "other_files",
        "Other files",
        ISSUE_FILTERS["other_files"],
        detail="Everything else: project files, partial downloads, strays.",
    )
    for key, label, detail in (
        ("missing_artist", "Missing artist", None),
        ("missing_title", "Missing title", None),
        ("missing_album", "Missing album", None),
        ("no_tags", "No tags at all", None),
        ("unreadable", "Unreadable or malformed", None),
        ("no_bitrate", "No bitrate recorded", None),
        (
            "low_bitrate",
            "MP3 below 192 kbps",
            # The label says MP3 because the threshold is an MP3 threshold.
            # See IS_MP3: applied to a lossless codec it would be meaningless,
            # and to ALAC it would be wrong.
            "MP3 only. A lossless or AAC bitrate does not compare with this.",
        ),
        (
            "no_artwork",
            "No embedded artwork",
            "Measured across MP3, FLAC and M4A.",
        ),
        (
            "missing_bpm_key",
            "Missing BPM or key",
            "Read from your tags. TrackLedger can measure them on the Metadata page.",
        ),
    ):
        measured(key, label, ISSUE_FILTERS[key], detail=detail)

    # Duplicate analysis (0.3). Reported from its own evidence rather than from
    # the scan, because the two are different questions: a library scanned an
    # hour ago and analysed last week is a normal state. Before any analysis has
    # run these read `not_analysed` with no count — never zero, which would
    # claim the library has no duplicates when nothing has looked.
    metrics.extend(_duplicate_metrics(session))

    return {
        "view": View.OBSERVED.value,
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
                "files_unsupported": last_scan.files_unsupported,
                "files_promoted": last_scan.files_promoted,
                "files_failed": last_scan.files_failed,
                "files_missing": last_scan.files_missing,
                "errors": last_scan.errors,
                "error": shown_error(session, last_scan.error),
                "inaccessible_paths": list(last_scan.inaccessible_paths),
                "started_at": last_scan.started_at.isoformat(),
                "finished_at": last_scan.finished_at.isoformat() if last_scan.finished_at else None,
            }
            if last_scan
            else None
        ),
        "metrics": [metric.model_dump() for metric in metrics],
    }


def _duplicate_metrics(session: Session) -> list[MetricState]:
    """Duplicate counts for the Overview, honest about what has been examined.

    Three states, and the distinction between the first two is the whole point:

    - **not_analysed** — no analysis run has completed. Reported with no count.
      Zero here would mean "I looked and found no duplicates", which is the most
      misleading thing this page could say (CAT-08).
    - **in_progress** — a run is going now, so any count is a partial one.
    - **ok** — measured, with the count.

    Groups and candidate pairs are reported separately and never summed. A
    proven equality group and an acoustic candidate are different claims, and a
    file can be in both at once — adding them would count it twice and imply
    two removable copies where there is one.
    """
    from trackledger.analysis.review import current_candidate_pair, waiting_for_decision
    from trackledger.persistence.analysis import (
        AnalysisRun,
        AnalysisStatus,
        DuplicateEdge,
        DuplicateGroup,
        EdgeClassification,
    )
    from trackledger.planning.conflicts import favour_hash_joins

    last_run = session.execute(
        select(AnalysisRun).order_by(AnalysisRun.started_at.desc()).limit(1)
    ).scalar_one_or_none()

    running = last_run is not None and last_run.status == AnalysisStatus.RUNNING.value
    measured = (
        session.scalar(
            select(AnalysisRun.id)
            .where(AnalysisRun.status == AnalysisStatus.COMPLETED.value)
            .limit(1)
        )
        is not None
    )
    # A first run that was cancelled or failed measured nothing.
    if last_run is None or not (measured or running):
        return [
            MetricState(
                key=key,
                label=label,
                state="not_analysed",
                detail=(
                    "No check for duplicates has run yet. Start one from the Duplicates "
                    "page — nothing is checked on deployment."
                    if last_run is None
                    else "No check for duplicates has finished yet. Start one from the "
                    "Duplicates page."
                ),
            )
            for key, label in (
                ("duplicate_groups", "Identical copies"),
                ("duplicate_candidates", "Possible duplicates"),
            )
        ]

    groups = int(
        session.execute(
            select(func.count())
            .select_from(DuplicateGroup)
            .where(DuplicateGroup.library_id == last_run.library_id)
        ).scalar_one()
    )
    favour_hash_joins(session)
    waiting = int(
        session.execute(
            select(func.count())
            .select_from(DuplicateGroup)
            .where(
                DuplicateGroup.library_id == last_run.library_id,
                waiting_for_decision(last_run.library_id),
            )
        ).scalar_one()
    )
    favour_hash_joins(session, on=False)
    decided = groups - waiting
    candidates = int(
        session.execute(
            select(func.count())
            .select_from(DuplicateEdge)
            .where(
                current_candidate_pair(last_run.library_id),
                DuplicateEdge.classification.in_(
                    [
                        EdgeClassification.PROBABLE_RECORDING.value,
                        EdgeClassification.RELATED_CANDIDATE.value,
                    ]
                ),
            )
        ).scalar_one()
    )

    # A run that hit a cap, could not compute a mechanism or failed analysed
    # less than the library. Said plainly beside the number rather than left
    # for the reader to infer from a status badge somewhere else.
    caveat = (
        ""
        if last_run.coverage_complete
        else (
            " Coverage was incomplete on the last run, so this is a partial picture — "
            "see the Duplicates page for what was missed."
        )
    )

    return [
        MetricState(
            key="duplicate_groups",
            label="Identical copies",
            state="in_progress" if running else "ok",
            count=groups,
            detail=(
                f"Groups of files proven identical by bytes, encoded audio or decoded "
                f"audio. {decided} of {groups} reviewed.{caveat}"
            ),
        ),
        MetricState(
            key="duplicate_candidates",
            label="Possible duplicates",
            state="in_progress" if running else "ok",
            count=candidates,
            detail=(
                "Acoustically similar pairs awaiting your judgement. Similarity is "
                "evidence, not proof, and these are never decided automatically." + caveat
            ),
        ),
    ]


@catalogue_router.get("/catalogue/browse")
def browse(
    session: SessionDep,
    _owner: OwnerDep,
    by: Annotated[str, Query(max_length=32)] = "artist",
    search: Annotated[str | None, Query(max_length=256)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
) -> dict[str, Any]:
    """Artist and album browsing with counts and drill-down (CAT-09).

    Deliberately *not* an album-first workflow — CAT-09 rules that out. This is
    one more way into the same catalogue, alongside search and the issue
    filters, and each row opens the ordinary file list filtered to it.

    Untagged files are grouped under a null value rather than dropped. On a
    library where 10,921 files have no artist, silently omitting them would be
    the most misleading thing this endpoint could do.
    """
    columns = BROWSABLE.get(by)
    if columns is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Cannot browse by '{by}'. Expected one of: {', '.join(sorted(BROWSABLE))}.",
        )
    key, display = columns

    grouped = (
        _apply_filters(
            select(
                key.label("value"),
                func.min(display).label("label"),
                func.count(func.distinct(File.id)).label("files"),
            )
            .select_from(File)
            .join(FileRevision, File.current_revision_id == FileRevision.id, isouter=True)
            .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True),
            search=search,
            state=None,
            issue=None,
        )
        .where(IS_AUDIO)
        .group_by(key)
    )

    total = session.execute(select(func.count()).select_from(grouped.subquery())).scalar_one()
    rows = session.execute(
        grouped.order_by(func.count(func.distinct(File.id)).desc(), key.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return {
        "view": View.OBSERVED.value,
        "by": by,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if total else 0,
        "groups": [
            {
                "value": row.value,
                "label": row.label or ("No " + by),
                "files": row.files,
            }
            for row in rows
        ],
    }


@catalogue_router.get("/catalogue/distribution")
def distribution(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Format, codec and bitrate distribution (CAT-06).

    **Formats count every file the traversal inventoried**, not only the audio.
    That is the useful answer: it is what tells an owner their library holds
    3,000 WAVs and 900 cover images this release does not analyse, which a count
    of supported formats alone never would. Each row says whether the extension
    is one this release reads, which is not the same as whether it has been
    read yet — a FLAC inventoried before 0.2.5 is supported and not yet analysed.

    **Codecs are counted separately from formats**, because an extension is not
    a codec. The M4A rows split into AAC and ALAC, which is the distinction that
    makes the format worth supporting: one is lossy, the other is not.

    **Bitrate bands are per codec, and never pooled.** There is no cross-codec
    bitrate distribution and no overall quality figure, because neither would
    mean anything: see `IS_MP3`. Lossless codecs are reported by count and bit
    depth instead, which are properties that do compare.
    """
    formats = session.execute(
        select(
            EXTENSION.label("extension"),
            func.count().label("files"),
            func.bool_or(IS_AUDIO).label("analysed"),
        )
        .select_from(File)
        .where(File.state.in_([FileState.PRESENT.value, FileState.UNSUPPORTED.value]))
        .group_by(EXTENSION)
        .order_by(func.count().desc())
        .limit(50)
    ).all()

    supported_extensions = {suffix.lstrip(".") for suffix in SUPPORTED_FORMATS}

    codecs = session.execute(
        _apply_filters(
            select(
                FileRevision.container.label("container"),
                FileRevision.audio_codec.label("codec"),
                FileRevision.lossless.label("lossless"),
                func.count().label("files"),
                func.min(FileRevision.bit_depth).label("min_bit_depth"),
                func.max(FileRevision.bit_depth).label("max_bit_depth"),
            )
            .select_from(File)
            .join(FileRevision, File.current_revision_id == FileRevision.id, isouter=True)
            .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True),
            search=None,
            state=None,
            issue=None,
        )
        .where(IS_AUDIO)
        .where(FileRevision.audio_codec.is_not(None))
        .group_by(FileRevision.container, FileRevision.audio_codec, FileRevision.lossless)
        .order_by(func.count().desc())
    ).all()

    # One distribution per lossy codec actually present. A codec with no files
    # is omitted rather than shown as a row of zeros.
    lossy = [row for row in codecs if row.lossless is False]
    bitrate_by_codec = [
        {
            "codec": row.codec,
            "label": f"{(row.container or '').upper()} / {(row.codec or '').upper()}",
            "files": row.files,
            "bands": _bands(session, FileRevision.audio_codec == row.codec),
        }
        for row in lossy
    ]

    return {
        "view": View.OBSERVED.value,
        "formats": [
            {
                "extension": row.extension or "(no extension)",
                "files": row.files,
                "analysed": bool(row.analysed),
                # Supported but not yet analysed is a real and temporary state
                # after upgrading, and distinguishing it from "this release
                # cannot read these" is the difference between "run a scan" and
                # "nothing to be done".
                "supported": (row.extension or "") in supported_extensions,
            }
            for row in formats
        ],
        "codecs": [
            {
                "container": row.container,
                "codec": row.codec,
                "lossless": row.lossless,
                "files": row.files,
                "bit_depth_range": (
                    [row.min_bit_depth, row.max_bit_depth]
                    if row.min_bit_depth is not None
                    else None
                ),
            }
            for row in codecs
        ],
        # Retained under its original key for the MP3 distribution the owner
        # found useful, now explicitly scoped rather than implicitly so.
        "bitrate_scope": "mp3",
        "bitrate": _bands(session, IS_MP3),
        "bitrate_by_codec": bitrate_by_codec,
    }


def _bands(session: Session, scope: Any) -> list[dict[str, Any]]:
    """Bitrate bands within one codec, plus the files that have no bitrate."""
    bands: list[dict[str, Any]] = []
    for label, low, high in BITRATE_BANDS:
        predicate: Any = and_(scope, FileRevision.bitrate_bps.is_not(None))
        if low is not None:
            predicate = and_(predicate, FileRevision.bitrate_bps >= low)
        if high is not None:
            predicate = and_(predicate, FileRevision.bitrate_bps < high)
        bands.append({"label": label, "files": _count_audio(session, predicate)})
    bands.append(
        {
            "label": "Not recorded",
            "files": _count_audio(session, and_(scope, FileRevision.bitrate_bps.is_(None))),
        }
    )
    return bands


def _count_audio(session: Session, predicate: Any) -> int:
    """Count audio files matching ``predicate``, with the standard exclusions."""
    query = _apply_filters(
        select(func.count())
        .select_from(File)
        .join(FileRevision, File.current_revision_id == FileRevision.id, isouter=True)
        .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True),
        search=None,
        state=None,
        issue=None,
    )
    return int(session.execute(query.where(IS_AUDIO).where(predicate)).scalar_one())


#: What is served as a picture; anything else is only downloaded.
_PICTURE_TYPES: Final = frozenset(
    {"image/jpeg", "image/png", "image/gif", "image/webp", "image/bmp"}
)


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
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Not a content hash."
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

    headers = {"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"}
    media_type = "image/webp"
    if not key.endswith(".webp"):
        # A file declares this itself, so it could claim to be HTML or SVG.
        declared = (asset.mime_type or "").strip().lower()
        media_type = "image/jpeg" if declared == "image/jpg" else declared
        if media_type not in _PICTURE_TYPES:
            media_type = "application/octet-stream"
            headers["Content-Disposition"] = "attachment"
    return Response(content=path.read_bytes(), media_type=media_type, headers=headers)


class ScanRequest(BaseModel):
    """Start a scan. Owner-initiated only; nothing scans on deployment."""

    mode: Annotated[str, Field(pattern="^(incremental|full)$")] = "incremental"


@catalogue_router.post("/catalogue/scans", status_code=status.HTTP_202_ACCEPTED)
def start_scan(body: ScanRequest, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Enqueue a library scan."""
    from trackledger.jobs import queue
    from trackledger.persistence.models import JobKind

    library = resolve_library(session)
    if library is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No library is configured. Set one in Settings first.",
        )

    refuse_if_busy(session, library.id, JobKind.LIBRARY_SCAN.value)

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
                "files_unsupported": run.files_unsupported,
                "files_promoted": run.files_promoted,
                "files_failed": run.files_failed,
                "files_missing": run.files_missing,
                "errors": run.errors,
                # `errors` is a count; `error` is what actually went wrong, and
                # `inaccessible_paths` says which parts of the tree could not
                # be read. Both were recorded but unreachable before 0.2.3.
                "error": shown_error(session, run.error),
                "inaccessible_paths": list(run.inaccessible_paths),
                "started_at": run.started_at.isoformat(),
                "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            }
            for run in runs
        ]
    }
