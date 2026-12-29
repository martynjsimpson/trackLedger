"""Stored results and the one definition of a file's lookup state (ADR-0058).

Every count, list, total and the detail read :func:`states`, so a count is the
total of its list (ADR-0046). The owner's answers come before what the last
lookup says (ADR-0059). Nothing here reads the projected catalogue: that
takes seconds.

:func:`album_states` is the same single definition for albums (ADR-0064).
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import (
    Uuid,
    and_,
    case,
    cast,
    delete,
    false,
    func,
    insert,
    literal,
    or_,
    select,
    true,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, JSONPATH, aggregate_order_by
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import aliased

from trackledger.enrichment.albums import (
    ALBUM_RULES_VERSION,
    PLACEHOLDERS,
    TRIMMED,
    VARIOUS_ARTISTS,
)
from trackledger.enrichment.matching import RULES_VERSION, candidate_version
from trackledger.persistence.catalogue import File, FileKind, FileState, FileTags
from trackledger.persistence.enrichment import (
    MetadataAlbum,
    MetadataCandidate,
    MetadataDecision,
    MetadataLookupItem,
    MetadataResult,
)
from trackledger.persistence.models import Job, JobKind
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionStatus,
    ActionType,
    EvidenceClass,
    Verdict,
)
from trackledger.planning.conflicts import is_one_of
from trackledger.planning.rules import RELEASE_FIELDS

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session
    from sqlalchemy.sql.selectable import CTE

    from trackledger.enrichment.matching import Candidate

__all__ = [
    "REPLACED",
    "AlbumState",
    "State",
    "album_counts",
    "album_states",
    "approvals",
    "counts",
    "drop_item",
    "needs_request",
    "replaced",
    "save",
    "save_album",
    "states",
]

#: A release list at or over these is taken to be cut short (ADR-0065).
SEARCH_LIMIT: Final = 100
LOOKUP_LIMIT: Final = 25

REPLACED = "A newer lookup replaced this one, so there is nothing left to retry."


class State(StrEnum):
    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    UNMATCHED = "unmatched"
    OUT_OF_DATE = "out_of_date"
    NOT_LOOKED_UP = "not_looked_up"
    ACCEPTED = "accepted"
    NONE_RIGHT = "none_right"
    NEEDS_ANOTHER_LOOK = "needs_another_look"


class AlbumState(StrEnum):
    NEEDS_ANOTHER_LOOK = "needs_another_look"
    CHOSEN = "chosen"
    LEFT_BLANK = "left_blank"
    HAS_ALBUM = "has_album"
    COPY_OFFERS = "copy_offers"
    TO_FIND = "to_find"
    OUT_OF_DATE = "out_of_date"
    CLEAR = "clear"
    REVIEW = "review"
    UNRESOLVED = "unresolved"


def replaced(session: Session, library_id: UUID, job_id: UUID) -> bool:
    """Whether a different lookup was started after the one ``job_id`` belongs to."""
    job = session.get_one(Job, job_id)
    return (
        session.scalar(
            select(Job.id)
            .where(
                Job.kind == JobKind.METADATA_LOOKUP.value,
                Job.payload["library_id"].as_string() == str(library_id),
                Job.payload["run_id"].as_string() != job.payload["run_id"],
                Job.created_at > _run_started(job.payload["run_id"]),
            )
            .limit(1)
        )
        is not None
    )


def _run_started(run_id: str) -> Any:
    """When a run's first job was queued; a Retry of it is a later job."""
    return (
        select(func.min(Job.created_at))
        .where(Job.payload["run_id"].as_string() == run_id)
        .scalar_subquery()
        .correlate(None)
    )


def _no_ids() -> Any:
    return literal([], ARRAY(Uuid))


def approvals(library_id: UUID, file_ids: list[UUID] | None = None) -> CTE:
    """``(file_id, removed, ids)`` from the owner's approvals a lookup depends on.

    ``ids`` are the approved artist and title changes, sorted; ``removed`` marks a
    file approved for removal.
    """
    tag_change = Action.type == ActionType.SET_TAG_FIELDS.value
    removal = Action.type == ActionType.QUARANTINE_FILE.value
    statement = (
        select(
            Action.target_file_id.label("file_id"),
            func.bool_or(removal).label("removed"),
            func.coalesce(
                func.array_agg(aggregate_order_by(ActionDecision.id, ActionDecision.id)).filter(
                    tag_change
                ),
                _no_ids(),
            ).label("ids"),
        )
        .select_from(ActionDecision)
        .join(Action, Action.id == ActionDecision.action_id)
        .where(
            ActionDecision.library_id == library_id,
            ActionDecision.verdict == Verdict.APPROVED.value,
            ActionDecision.revoked_at.is_(None),
            Action.status == ActionStatus.PROPOSED.value,
            or_(removal, Action.facet.in_(("artist", "title"))),
        )
        .group_by(Action.target_file_id)
    )
    if file_ids is not None:
        statement = statement.where(is_one_of(Action.target_file_id, file_ids))
    return statement.cte("approvals").prefix_with("MATERIALIZED")


def _answers(library_id: UUID) -> CTE:
    """``(file_id, stale, matched, accepted)`` from the match and typed answers.

    ``stale`` marks one given for another revision; ``matched`` an answer about
    the match, and ``accepted`` one that names a recording.
    """
    decision = MetadataDecision
    match = decision.kind == "match"
    return (
        select(
            decision.file_id,
            func.bool_or(
                and_(
                    decision.revision_id.is_distinct_from(File.current_revision_id),
                    or_(match, decision.value.is_not(None)),
                )
            ).label("stale"),
            func.bool_or(match).label("matched"),
            func.bool_or(and_(match, decision.recording_id.is_not(None))).label("accepted"),
        )
        .join(File, File.id == decision.file_id)
        .where(
            decision.library_id == library_id,
            decision.revoked_at.is_(None),
            decision.kind.in_(("match", "field")),
        )
        .group_by(decision.file_id)
        .cte("answers")
        .prefix_with("MATERIALIZED")
    )


def _rejudged(library_id: UUID) -> CTE:
    """``(file_id, status, reason)`` without the candidates the owner rejected.

    Only for files with a stored candidate that is rejected.
    """
    decision, candidate = MetadataDecision, MetadataCandidate
    rejected = (
        select(decision.file_id, decision.recording_id)
        .where(
            decision.library_id == library_id,
            decision.kind == "reject",
            decision.revoked_at.is_(None),
        )
        .cte("rejections")
        .prefix_with("MATERIALIZED")
    )
    touched = (
        select(candidate.file_id)
        .join(
            rejected,
            and_(
                rejected.c.file_id == candidate.file_id,
                rejected.c.recording_id == candidate.recording_id,
            ),
        )
        .distinct()
        .subquery()
    )
    left = rejected.c.file_id.is_(None)
    possible = and_(left, candidate.verdict == "possible")
    found = (
        select(
            candidate.file_id,
            func.count().filter(left, candidate.verdict == "holds_up").label("holding"),
            func.bool_or(possible).label("possible"),
            func.bool_or(and_(possible, candidate.source != "search")).label("conflicting"),
        )
        .join(touched, touched.c.file_id == candidate.file_id)
        .outerjoin(
            rejected,
            and_(
                rejected.c.file_id == candidate.file_id,
                rejected.c.recording_id == candidate.recording_id,
            ),
        )
        .group_by(candidate.file_id)
        .subquery()
    )
    matched = and_(found.c.holding == 1, ~found.c.conflicting)
    unsure = or_(found.c.holding > 0, found.c.possible)
    return (
        select(
            found.c.file_id,
            case((matched, "matched"), (unsure, "ambiguous"), else_="unmatched").label("status"),
            case(
                (matched, "one_match"),
                (found.c.holding > 1, "several_matches"),
                (found.c.holding == 1, "identifier_conflict"),
                (unsure, "not_certain"),
                else_="all_rejected",
            ).label("reason"),
        )
        .cte("rejudged")
        .prefix_with("MATERIALIZED")
    )


def states(library_id: UUID, *, file_id: UUID | None = None) -> CTE:
    """``(file_id, state, reason)`` for every track a lookup can be run on.

    With ``file_id``, that file's row whether or not it can be.
    """
    approved = approvals(library_id)
    answers = _answers(library_id)
    rejudged = _rejudged(library_id)
    result = MetadataResult
    out_of_date = or_(
        result.revision_id.is_distinct_from(File.current_revision_id),
        result.rules_version != RULES_VERSION,
        result.observed_artist.is_distinct_from(FileTags.artist),
        result.observed_title.is_distinct_from(FileTags.title),
        result.approval_ids.is_distinct_from(func.coalesce(approved.c.ids, _no_ids())),
    )
    statement = (
        select(
            File.id.label("file_id"),
            case(
                (answers.c.stale, State.NEEDS_ANOTHER_LOOK.value),
                (answers.c.accepted, State.ACCEPTED.value),
                (answers.c.matched, State.NONE_RIGHT.value),
                (result.file_id.is_(None), State.NOT_LOOKED_UP.value),
                (out_of_date, State.OUT_OF_DATE.value),
                else_=func.coalesce(rejudged.c.status, result.status),
            ).label("state"),
            func.coalesce(rejudged.c.reason, result.reason).label("reason"),
        )
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .outerjoin(result, result.file_id == File.id)
        .outerjoin(approved, approved.c.file_id == File.id)
        .outerjoin(answers, answers.c.file_id == File.id)
        .outerjoin(rejudged, rejudged.c.file_id == File.id)
        .where(File.library_id == library_id)
    )
    if file_id is None:
        statement = statement.where(
            File.state == FileState.PRESENT.value,
            File.kind == FileKind.AUDIO_SUPPORTED.value,
            approved.c.removed.is_not(True),
        )
    else:
        statement = statement.where(File.id == file_id)
    return statement.cte("lookup_state")


def counts(session: Session, library_id: UUID) -> dict[str, int]:
    """Tracks in each state. Call ``favour_hash_joins`` first (ADR-0040)."""
    source = states(library_id)
    grouped = session.execute(select(source.c.state, func.count()).group_by(source.c.state))
    found: dict[str, int] = dict(grouped.all())
    return {state.value: found.get(state.value, 0) for state in State}


def save(
    session: Session,
    *,
    run_id: UUID,
    library_id: UUID,
    file_id: UUID,
    provider: str,
    status: str,
    reason: str,
    facts: dict[str, Any],
    candidates: list[tuple[Candidate, Any]],
) -> None:
    """Replace a file's result and candidates and take it off the run's queue.

    ``facts`` are the result columns describing what the lookup used;
    ``candidates`` are best first, each with when its answer was fetched.
    """
    values = {
        "library_id": library_id,
        "status": status,
        "reason": reason,
        "rules_version": RULES_VERSION,
        "looked_up_at": func.now(),
        **facts,
    }
    session.execute(
        pg_insert(MetadataResult)
        .values(file_id=file_id, **values)
        .on_conflict_do_update(index_elements=["file_id"], set_=values)
    )
    session.execute(delete(MetadataCandidate).where(MetadataCandidate.file_id == file_id))
    if candidates:
        session.execute(
            insert(MetadataCandidate),
            [
                {
                    "file_id": file_id,
                    "position": position,
                    "provider": provider,
                    "recording_id": candidate.recording.recording_id,
                    "title": candidate.recording.title,
                    "version": candidate_version(candidate.recording),
                    "artist_credit": candidate.recording.artist_credit,
                    "length_ms": candidate.recording.length_ms,
                    "isrcs": candidate.recording.isrcs,
                    "releases": candidate.recording.releases,
                    "source": candidate.source,
                    "comparison": candidate.comparison,
                    "verdict": candidate.verdict,
                    "fetched_at": fetched_at,
                }
                for position, (candidate, fetched_at) in enumerate(candidates)
            ],
        )
    drop_item(session, run_id, file_id)


def drop_item(session: Session, run_id: UUID, *file_ids: UUID) -> None:
    session.execute(
        delete(MetadataLookupItem).where(
            MetadataLookupItem.run_id == run_id,
            is_one_of(MetadataLookupItem.file_id, list(file_ids)),
        )
    )


def _names_album(value: Any) -> Any:
    """:func:`~trackledger.enrichment.albums.valid_album`, never null."""
    return and_(
        value.is_not(None),
        value.op("!~")("^[[:punct:][:space:]]*$"),
        func.lower(func.btrim(value, TRIMMED)).not_in(PLACEHOLDERS),
    )


def album_states(library_id: UUID, *, file_ids: list[UUID] | None = None) -> CTE:
    """``(file_id, state, reason, current, recording_id)`` for tracks with an accepted match.

    ``current`` marks a stored suggestion that still describes the file.
    """
    decision = MetadataDecision
    match = aliased(decision)
    answer = aliased(decision)
    typed = aliased(decision)
    removal = Action.type == ActionType.QUARANTINE_FILE.value
    proposals = (
        select(
            Action.target_file_id.label("file_id"),
            func.bool_or(removal).label("removed"),
            func.bool_or(~removal).label("offered"),
        )
        .outerjoin(
            ActionDecision,
            and_(ActionDecision.action_id == Action.id, ActionDecision.revoked_at.is_(None)),
        )
        .where(
            Action.library_id == library_id,
            Action.status == ActionStatus.PROPOSED.value,
            ActionDecision.verdict.is_distinct_from(Verdict.REJECTED.value),
            # From a copy: an album the owner chose is an answer, not an offer.
            or_(
                removal,
                and_(
                    Action.facet == "release",
                    Action.evidence_class != EvidenceClass.METADATA_MATCH.value,
                    Action.changes.contains([{"field": "album"}]),
                ),
            ),
        )
        .group_by(Action.target_file_id)
    )
    if file_ids is not None:
        proposals = proposals.where(is_one_of(Action.target_file_id, file_ids))
    other = proposals.cte("album_proposals").prefix_with("MATERIALIZED")

    stored = MetadataAlbum
    observed = func.jsonb_build_array(*(getattr(FileTags, name) for name in RELEASE_FIELDS))
    current = and_(
        stored.file_id.is_not(None),
        stored.recording_id == match.recording_id,
        stored.revision_id == File.current_revision_id,
        stored.rules_version == ALBUM_RULES_VERSION,
        stored.observed == observed,
    )
    # A track that had an album when it was looked up was named by the owner.
    named = and_(current, _names_album(stored.observed[0].astext))
    statement = (
        select(
            File.id.label("file_id"),
            case(
                (
                    and_(
                        answer.id.is_not(None),
                        or_(
                            answer.revision_id != File.current_revision_id,
                            answer.recording_id != match.recording_id,
                        ),
                    ),
                    AlbumState.NEEDS_ANOTHER_LOOK.value,
                ),
                (answer.release_id.is_not(None), AlbumState.CHOSEN.value),
                (answer.id.is_not(None), AlbumState.LEFT_BLANK.value),
                (
                    and_(
                        or_(_names_album(FileTags.album), _names_album(typed.value)),
                        ~func.coalesce(named, false()),
                    ),
                    AlbumState.HAS_ALBUM.value,
                ),
                (other.c.offered, AlbumState.COPY_OFFERS.value),
                (stored.file_id.is_(None), AlbumState.TO_FIND.value),
                (~current, AlbumState.OUT_OF_DATE.value),
                else_=stored.status,
            ).label("state"),
            stored.reason.label("reason"),
            func.coalesce(current, false()).label("current"),
            match.recording_id.label("recording_id"),
        )
        .join(
            match,
            and_(
                match.file_id == File.id,
                match.kind == "match",
                match.revoked_at.is_(None),
                match.recording_id.is_not(None),
                match.revision_id == File.current_revision_id,
            ),
        )
        .outerjoin(
            answer,
            and_(answer.file_id == File.id, answer.kind == "album", answer.revoked_at.is_(None)),
        )
        .outerjoin(
            typed,
            and_(
                typed.file_id == File.id,
                typed.kind == "field",
                typed.subject == "album",
                typed.revoked_at.is_(None),
                typed.revision_id == File.current_revision_id,
            ),
        )
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .outerjoin(stored, stored.file_id == File.id)
        .outerjoin(other, other.c.file_id == File.id)
        .where(
            File.library_id == library_id,
            File.state == FileState.PRESENT.value,
            File.kind == FileKind.AUDIO_SUPPORTED.value,
            other.c.removed.is_not(True),
        )
    )
    if file_ids is not None:
        statement = statement.where(is_one_of(File.id, file_ids))
    return statement.cte("album_state")


def album_counts(session: Session, library_id: UUID) -> dict[str, int]:
    """Tracks in each album state. Call ``favour_hash_joins`` first (ADR-0040)."""
    source = album_states(library_id)
    grouped = session.execute(select(source.c.state, func.count()).group_by(source.c.state))
    found: dict[str, int] = dict(grouped.all())
    return {state.value: found.get(state.value, 0) for state in AlbumState}


def needs_request(snapshot: Any) -> Any:
    """Whether an accepted match's releases do not settle its album, in SQL.

    The same rule as ``lookup.held_releases`` and ``albums.settles``, so that a
    preview does not read every release list into Python.
    """
    releases = snapshot["releases"]
    count = func.jsonb_array_length(releases)
    limit = case((snapshot["source"].astext == "search", SEARCH_LIMIT), else_=LOOKUP_LIMIT)
    artists = func.jsonb_build_object(
        "by",
        func.jsonb_path_query_array(
            snapshot, cast(literal("$.artist_credit[*].artist_id"), JSONPATH)
        ),
        "various",
        VARIOUS_ARTISTS,
    )
    could_win = (
        '@.status == "Official" && @.title != null && @.group_id != null'
        " && @.artist_ids[*] == $by[*] && !(@.artist_ids[*] == $various)"
    )
    album = f'{could_win} && @.primary_type == "Album" && @.secondary_types.size() == 0'
    single = (
        f'{could_win} && (@.primary_type == "Single" || @.primary_type == "EP")'
        ' && !exists(@.secondary_types[*] ? (@ != "Remix"))'
    )
    undated = '(@.date == null || @.date == "")'

    def some(condition: str, given: Any = artists) -> Any:
        path = cast(literal(f"$[*] ? ({condition})"), JSONPATH)
        return func.jsonb_path_exists(releases, path, given)

    unsettled = or_(
        some(f"{album} && {undated}"),
        and_(~some(album), some(f"{single} && {undated}")),
    )
    # Most lists have nothing missing, which one cheap look shows.
    gaps = some(f"!exists(@.artist_ids) || {undated}", literal({}, JSONB))
    return case(
        (count >= limit, true()),
        (~gaps, false()),
        else_=or_(some("!exists(@.artist_ids)", literal({}, JSONB)), unsettled),
    )


def save_album(
    session: Session,
    *,
    run_id: UUID,
    file_id: UUID,
    values: dict[str, Any],
) -> None:
    """Replace a file's album suggestion and take it off the run's queue."""
    values = {**values, "rules_version": ALBUM_RULES_VERSION, "judged_at": func.now()}
    session.execute(
        pg_insert(MetadataAlbum)
        .values(file_id=file_id, **values)
        .on_conflict_do_update(index_elements=["file_id"], set_=values)
    )
    drop_item(session, run_id, file_id)
