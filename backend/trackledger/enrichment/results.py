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
    exists,
    false,
    func,
    insert,
    literal,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, JSONPATH, aggregate_order_by
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import aliased

from trackledger.catalogue.text import clean
from trackledger.enrichment.albums import (
    ALBUM_RULES_VERSION,
    PLACEHOLDERS,
    TRIMMED,
    VARIOUS_ARTISTS,
)
from trackledger.enrichment.effective import effective_answers, strength_of
from trackledger.enrichment.matching import RULES_VERSION, candidate_version, compared, credit
from trackledger.persistence.catalogue import File, FileKind, FileState, FileTags
from trackledger.persistence.enrichment import (
    MetadataAlbum,
    MetadataCandidate,
    MetadataDecision,
    MetadataLookupItem,
    MetadataResult,
    MetadataRule,
    MetadataRuleAnswer,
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
from trackledger.planning.conflicts import favour_hash_joins, is_one_of
from trackledger.planning.rules import RELEASE_FIELDS

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session
    from sqlalchemy.sql.selectable import CTE

    from trackledger.enrichment.matching import Candidate

__all__ = [
    "REPLACED",
    "AlbumState",
    "Group",
    "State",
    "album_counts",
    "album_states",
    "approvals",
    "counts",
    "counts_and_to_ask",
    "drop_item",
    "holding",
    "needs_request",
    "replaced",
    "review",
    "save",
    "save_album",
    "states",
    "to_ask_by_sound",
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
                # A search by hand queues nothing that a lookup would have to retry.
                Job.payload["question"].as_string().is_distinct_from("manual"),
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
    decision = effective_answers(library_id).c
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
        .where(decision.kind.in_(("match", "field")))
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
            func.bool_or(and_(possible, candidate.source.not_in(("search", "sound")))).label(
                "conflicting"
            ),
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


def _out_of_date(approved: CTE) -> Any:
    """Whether a stored result no longer describes what would be asked (ADR-0058)."""
    result = MetadataResult
    return or_(
        result.revision_id.is_distinct_from(File.current_revision_id),
        result.rules_version != RULES_VERSION,
        result.observed_artist.is_distinct_from(FileTags.artist),
        result.observed_title.is_distinct_from(FileTags.title),
        result.approval_ids.is_distinct_from(func.coalesce(approved.c.ids, _no_ids())),
    )


def holding(library_id: UUID) -> CTE:
    """``(file_id, recording_id, current)`` for stored results with one match.

    The match is the one that holds up after the owner's rejections, for the file's
    present revision. ``current`` marks a result that is not out of date and whose
    file can still be looked up. Answers are not consulted.
    """
    approved = approvals(library_id)
    rejudged = _rejudged(library_id)
    result, candidate, decision = MetadataResult, MetadataCandidate, MetadataDecision
    rejected = exists().where(
        decision.file_id == candidate.file_id,
        decision.kind == "reject",
        decision.recording_id == candidate.recording_id,
        decision.revoked_at.is_(None),
    )
    current = and_(
        ~_out_of_date(approved),
        File.state == FileState.PRESENT.value,
        File.kind == FileKind.AUDIO_SUPPORTED.value,
        approved.c.removed.is_not(True),
    )
    return (
        select(
            File.id.label("file_id"),
            candidate.recording_id,
            func.coalesce(current, false()).label("current"),
        )
        .join(result, result.file_id == File.id)
        .join(candidate, and_(candidate.file_id == File.id, candidate.verdict == "holds_up"))
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .outerjoin(approved, approved.c.file_id == File.id)
        .outerjoin(rejudged, rejudged.c.file_id == File.id)
        .where(
            File.library_id == library_id,
            result.revision_id == File.current_revision_id,
            func.coalesce(rejudged.c.status, result.status) == "matched",
            ~rejected,
        )
        .cte("holding")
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
    out_of_date = _out_of_date(approved)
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


class Group(StrEnum):
    """Where a track is in review: the first that applies."""

    NEEDS_ANOTHER_LOOK = "needs_another_look"
    CHANGES_TO_APPROVE = "changes_to_approve"
    SETTLED = "settled"
    NONE_RIGHT = "none_right"
    STRONG = "strong"
    CHECK_ARTIST = "check_artist"
    AMBIGUOUS = "ambiguous"
    UNMATCHED = "unmatched"
    NOT_LOOKED_UP = "not_looked_up"


def review(library_id: UUID) -> CTE:
    """One row for each track of :func:`states`, with what review filters on.

    ``recording_id``, ``source``, ``strength`` and the comparisons are of the
    accepted match, or of the one match a lookup found.
    """
    state = states(library_id)
    answered = effective_answers(library_id)
    candidate, of_recording = MetadataCandidate, aliased(MetadataCandidate)
    decision = MetadataDecision
    held = (
        select(candidate.file_id, candidate.recording_id, candidate.source, candidate.comparison)
        .join(state, state.c.file_id == candidate.file_id)
        .where(
            state.c.state == State.MATCHED.value,
            candidate.verdict == "holds_up",
            ~exists().where(
                decision.file_id == candidate.file_id,
                decision.kind == "reject",
                decision.recording_id == candidate.recording_id,
                decision.revoked_at.is_(None),
            ),
        )
        .cte("held")
        .prefix_with("MATERIALIZED")
    )
    undecided = (
        select(Action.target_file_id.label("file_id"))
        .outerjoin(
            ActionDecision,
            and_(ActionDecision.action_id == Action.id, ActionDecision.revoked_at.is_(None)),
        )
        .where(
            Action.library_id == library_id,
            Action.status == ActionStatus.PROPOSED.value,
            Action.type == ActionType.SET_TAG_FIELDS.value,
            ActionDecision.id.is_(None),
        )
        .distinct()
        .cte("undecided")
        .prefix_with("MATERIALIZED")
    )
    is_accepted = state.c.state == State.ACCEPTED.value
    source = func.coalesce(answered.c.snapshot["source"].astext, held.c.source)
    artist = func.coalesce(
        answered.c.snapshot["comparison"]["artist"].astext, held.c.comparison["artist"].astext
    )
    strength = strength_of(source, artist)
    recording = func.coalesce(answered.c.recording_id, held.c.recording_id)
    matched = state.c.state == State.MATCHED.value
    group = case(
        (state.c.state == State.NEEDS_ANOTHER_LOOK.value, Group.NEEDS_ANOTHER_LOOK.value),
        (and_(is_accepted, undecided.c.file_id.is_not(None)), Group.CHANGES_TO_APPROVE.value),
        (is_accepted, Group.SETTLED.value),
        (state.c.state == State.NONE_RIGHT.value, Group.NONE_RIGHT.value),
        (and_(matched, strength == "partly"), Group.CHECK_ARTIST.value),
        (matched, Group.STRONG.value),
        (state.c.state == State.AMBIGUOUS.value, Group.AMBIGUOUS.value),
        (state.c.state == State.UNMATCHED.value, Group.UNMATCHED.value),
        else_=Group.NOT_LOOKED_UP.value,
    )
    return (
        select(
            state.c.file_id,
            state.c.state,
            state.c.reason,
            group.label("group"),
            strength.label("strength"),
            source.label("source"),
            recording.label("recording_id"),
            of_recording.compared["artist"].astext.label("compared_artist"),
            of_recording.compared["title"].astext.label("compared_title"),
            answered.c.rule_id,
        )
        .outerjoin(
            answered,
            and_(
                answered.c.file_id == state.c.file_id,
                answered.c.kind == "match",
                answered.c.recording_id.is_not(None),
                is_accepted,
            ),
        )
        .outerjoin(held, held.c.file_id == state.c.file_id)
        .outerjoin(
            of_recording,
            and_(of_recording.file_id == state.c.file_id, of_recording.recording_id == recording),
        )
        .outerjoin(undecided, undecided.c.file_id == state.c.file_id)
        .cte("review")
        .prefix_with("MATERIALIZED")
    )


def counts(session: Session, library_id: UUID) -> dict[str, int]:
    """Tracks in each state. Call ``favour_hash_joins`` first (ADR-0040)."""
    source = states(library_id)
    grouped = session.execute(select(source.c.state, func.count()).group_by(source.c.state))
    found: dict[str, int] = dict(grouped.all())
    return {state.value: found.get(state.value, 0) for state in State}


def to_ask_by_sound(state: Any) -> Any:
    """Whether a track at ``state`` has still to be asked about by sound.

    Join :class:`MetadataResult` to the file. No match by sound, or no fingerprint
    to send, is an answer; a refusal or an outage is not.
    """
    result = MetadataResult
    return and_(
        state.in_((State.UNMATCHED.value, State.AMBIGUOUS.value)),
        result.file_id.is_not(None),
        or_(result.sound.is_(None), result.sound.in_(("refused", "unavailable"))),
    )


def counts_and_to_ask(session: Session, library_id: UUID) -> tuple[dict[str, int], int]:
    """:func:`counts`, and how many of those tracks :func:`to_ask_by_sound` takes."""
    source = states(library_id)
    asking = func.count().filter(to_ask_by_sound(source.c.state))
    rows = session.execute(
        select(source.c.state, func.count(), asking)
        .outerjoin(MetadataResult, MetadataResult.file_id == source.c.file_id)
        .group_by(source.c.state)
    ).all()
    found = {row[0]: row[1] for row in rows}
    return {state.value: found.get(state.value, 0) for state in State}, sum(row[2] for row in rows)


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
    observed = {name: facts.get(f"observed_{name}") for name in ("artist", "title")}

    def against(candidate: Candidate) -> dict[str, str]:
        offered = {
            "artist": credit(candidate.recording.artist_credit),
            "title": candidate.recording.title,
        }
        return {name: compared(observed[name], clean(offered[name]) or "") for name in observed}

    held = [c.recording.recording_id for c, _at in candidates if c.verdict == "holds_up"]
    # A rule accepts only the one match, so its answer goes as soon as that is not it.
    _drop_rule_answer(
        session,
        file_id,
        "match",
        MetadataRuleAnswer.recording_id != held[0]
        if status == "matched" and len(held) == 1
        else true(),
    )
    if candidates:
        session.execute(
            insert(MetadataCandidate),
            [
                {
                    "file_id": file_id,
                    "position": position,
                    "provider": provider,
                    "recording_id": candidate.recording.recording_id,
                    "heard": candidate.heard,
                    "title": candidate.recording.title,
                    "version": candidate_version(candidate.recording),
                    "artist_credit": candidate.recording.artist_credit,
                    "length_ms": candidate.recording.length_ms,
                    "isrcs": candidate.recording.isrcs,
                    "releases": candidate.recording.releases,
                    "source": candidate.source,
                    "comparison": candidate.comparison,
                    "verdict": candidate.verdict,
                    "compared": against(candidate) if candidate.verdict == "holds_up" else None,
                    "fetched_at": fetched_at,
                }
                for position, (candidate, fetched_at) in enumerate(candidates)
            ],
        )
    drop_item(session, run_id, file_id)


def _drop_rule_answer(session: Session, file_id: UUID, kind: str, condition: Any) -> None:
    answer = MetadataRuleAnswer
    gone = session.scalar(
        delete(answer)
        .where(answer.file_id == file_id, answer.kind == kind, condition)
        .returning(answer.rule_id)
    )
    if gone is not None:
        session.execute(
            update(MetadataRule)
            .where(MetadataRule.id == gone)
            .values(last_changed_at=func.clock_timestamp())
        )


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
        func.lower(func.btrim(value, TRIMMED)).not_in(("", *PLACEHOLDERS)),
    )


def album_states(library_id: UUID, *, file_ids: list[UUID] | None = None) -> CTE:
    """``(file_id, state, reason, current, recording_id)`` for tracks with an accepted match.

    ``current`` marks a stored suggestion that still describes the file.
    """
    match = effective_answers(library_id)
    answer = effective_answers(library_id)
    typed = aliased(MetadataDecision)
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
        stored.recording_id == match.c.recording_id,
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
                        answer.c.file_id.is_not(None),
                        or_(
                            answer.c.revision_id != File.current_revision_id,
                            answer.c.recording_id != match.c.recording_id,
                        ),
                    ),
                    AlbumState.NEEDS_ANOTHER_LOOK.value,
                ),
                (answer.c.release_id.is_not(None), AlbumState.CHOSEN.value),
                (answer.c.file_id.is_not(None), AlbumState.LEFT_BLANK.value),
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
            match.c.recording_id.label("recording_id"),
        )
        .join(
            match,
            and_(
                match.c.file_id == File.id,
                match.c.kind == "match",
                match.c.recording_id.is_not(None),
                match.c.revision_id == File.current_revision_id,
            ),
        )
        .outerjoin(answer, and_(answer.c.file_id == File.id, answer.c.kind == "album"))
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
    """Tracks in each album state."""
    # Nested loops over the two sets of answers take seconds on a large library (ADR-0040).
    favour_hash_joins(session)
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
    by_words = or_(
        snapshot["source"].astext == "search",
        func.coalesce(snapshot["found_by"].astext, "") == "words",
    )
    limit = case((by_words, SEARCH_LIMIT), else_=LOOKUP_LIMIT)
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
    release = values["release"]
    _drop_rule_answer(
        session,
        file_id,
        "album",
        or_(
            MetadataRuleAnswer.recording_id != values["recording_id"],
            MetadataRuleAnswer.release_id != release["id"],
        )
        if values["status"] == "clear"
        else true(),
    )
    session.execute(
        pg_insert(MetadataAlbum)
        .values(file_id=file_id, **values)
        .on_conflict_do_update(index_elements=["file_id"], set_=values)
    )
    drop_item(session, run_id, file_id)
