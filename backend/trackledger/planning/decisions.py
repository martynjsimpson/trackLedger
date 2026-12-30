"""The owner's decisions about proposals, one at a time and in bulk.

A decision is a row beside the proposal and nothing here touches the proposal,
the library or a file (ADR-0033). Every write takes the review lock first, which
is what serialises it with publication (ADR-0034, ADR-0035). Callers own the
transaction.
"""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import and_, case, delete, exists, func, insert, literal, or_, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import aliased

from trackledger.analysis.review import lock_review
from trackledger.persistence.catalogue import File
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionDependency,
    ActionPolicy,
    ActionStatus,
    ActionType,
    DecisionPreview,
    DecisionPreviewItem,
    DecisionSource,
    DecisionVerb,
    EvidenceClass,
    RevokeReason,
    Verdict,
)
from trackledger.planning.conflicts import (
    conflict_members,
    conflicted_ids,
    favour_hash_joins,
    is_one_of,
    opposing_pairs,
)
from trackledger.planning.projection import folder_waits
from trackledger.planning.projection import waiting as waiting_on
from trackledger.planning.stages import Stage, stage_ids
from trackledger.planning.validity import BLOCKED_MEANING, Blocked, validity

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from uuid import UUID

    from sqlalchemy.orm import Session

__all__ = [
    "CONFIDENCE_LABEL",
    "EXCEPTION_MEANING",
    "PREVIEW_LIFETIME",
    "Confidence",
    "DecisionRefusedError",
    "approval_ended_ids",
    "confidence_of",
    "confirm_preview",
    "create_preview",
    "decide",
    "dependents_flagged",
    "evidence_classes_for",
    "filter_conditions",
    "has_verdict",
    "needs_revalidation_ids",
    "prune_previews",
    "revoke",
    "waiting_ids",
]

PREVIEW_LIFETIME: Final = timedelta(minutes=30)


class Confidence(StrEnum):
    """How sure we are two files hold the same recording; never whether a tag is right."""

    PROVEN = "proven"
    CONFIRMED = "confirmed"
    RULE_ACCEPTED = "rule_accepted"
    MEASURED = "measured"


CONFIDENCE_LABEL: Final[dict[Confidence, str]] = {
    Confidence.PROVEN: "Identical audio",
    Confidence.CONFIRMED: "Confirmed by you",
    Confidence.RULE_ACCEPTED: "Accepted by your rules",
    Confidence.MEASURED: "Measured from the audio",
}

_CONFIDENCE: Final[dict[EvidenceClass, Confidence]] = {
    EvidenceClass.BYTES: Confidence.PROVEN,
    EvidenceClass.PAYLOAD: Confidence.PROVEN,
    EvidenceClass.DECODED: Confidence.PROVEN,
    EvidenceClass.OWNER_CONFIRMED: Confidence.CONFIRMED,
    EvidenceClass.RULE_ACCEPTED: Confidence.RULE_ACCEPTED,
    EvidenceClass.METADATA_MATCH: Confidence.CONFIRMED,
    EvidenceClass.OWNER_TYPED: Confidence.CONFIRMED,
    EvidenceClass.CREDIT_FORMAT: Confidence.RULE_ACCEPTED,
    EvidenceClass.ARTIST_MAPPING: Confidence.CONFIRMED,
    EvidenceClass.PATH_TEMPLATE: Confidence.RULE_ACCEPTED,
    EvidenceClass.MEASURED: Confidence.MEASURED,
    EvidenceClass.MEASURED_CHECK: Confidence.MEASURED,
}


def confidence_of(evidence_class: str) -> Confidence:
    return _CONFIDENCE[EvidenceClass(evidence_class)]


def evidence_classes_for(confidence: Confidence) -> list[str]:
    return [e.value for e in EvidenceClass if confidence_of(e) is confidence]


EXCEPTION_MEANING: Final[dict[str, str]] = {
    "already_approved": "Already approved.",
    "already_rejected": "Already rejected.",
    "already_revoked": "That decision had already been withdrawn or replaced.",
    "measured_to_check": "A measured value to check. Approve it by itself.",
    **{code.value: message for code, message in BLOCKED_MEANING.items()},
}


class DecisionRefusedError(Exception):
    """Nothing was written. ``competing`` names the proposals that stand in the way."""

    def __init__(self, code: str, message: str, competing: Sequence[UUID] = ()) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.competing = list(competing)


def _active(action_id: Any, *verdicts: Verdict) -> Any:
    """Whether ``action_id`` has an active decision, optionally of these verdicts."""
    conditions = [ActionDecision.action_id == action_id, ActionDecision.revoked_at.is_(None)]
    if verdicts:
        conditions.append(ActionDecision.verdict.in_([v.value for v in verdicts]))
    return exists().where(*conditions)


def has_verdict(decision: str) -> Any:
    """A condition on ``Action`` for ``undecided``, ``approved`` or ``rejected``."""
    if decision == "undecided":
        return ~_active(Action.id)
    return _active(Action.id, Verdict(decision))


def needs_revalidation_ids(session: Session, library_id: UUID) -> list[UUID]:
    """Current approvals that no longer hold (ADR-0038)."""
    approved = select(ActionDecision.action_id).where(
        ActionDecision.library_id == library_id,
        ActionDecision.revoked_at.is_(None),
        ActionDecision.verdict == Verdict.APPROVED.value,
    )
    checked = validity(library_id, approved)
    return list(
        session.scalars(
            select(Action.id)
            .join(checked, checked.c.action_id == Action.id)
            .where(Action.status == ActionStatus.PROPOSED.value, checked.c.code.is_not(None))
        )
    )


def approval_ended_ids(session: Session, library_id: UUID) -> list[UUID]:
    """Undecided proposals whose question last had an approval ended by a simulation.

    The question is the target file, type and facet.
    """
    latest = (
        select(
            Action.target_file_id,
            Action.type,
            Action.facet,
            ActionDecision.verdict,
            ActionDecision.revoke_reason,
        )
        .join(Action, Action.id == ActionDecision.action_id)
        .where(Action.library_id == library_id)
        .ext(distinct_on(Action.target_file_id, Action.type, Action.facet))
        .order_by(
            Action.target_file_id,
            Action.type,
            Action.facet,
            ActionDecision.decided_at.desc(),
            ActionDecision.id,
        )
        .subquery()
    )
    ended = (RevokeReason.SUPERSEDED.value, RevokeReason.NO_LONGER_PROPOSED.value)
    return list(
        session.scalars(
            select(Action.id)
            .join(
                latest,
                and_(
                    latest.c.target_file_id == Action.target_file_id,
                    latest.c.type == Action.type,
                    latest.c.facet == Action.facet,
                ),
            )
            .where(
                Action.library_id == library_id,
                Action.status == ActionStatus.PROPOSED.value,
                ~_active(Action.id),
                latest.c.verdict == Verdict.APPROVED.value,
                latest.c.revoke_reason.in_(ended),
            )
        )
    )


def waiting_ids(session: Session, library_id: UUID) -> list[UUID]:
    """Current approvals that wait on another decision."""
    waits = waiting_on(session, library_id, conflicted_ids(session, library_id))
    return list(
        session.scalars(
            select(Action.id)
            .join(waits, waits.c.action_id == Action.id)
            .where(
                Action.status == ActionStatus.PROPOSED.value,
                _active(Action.id, Verdict.APPROVED),
            )
        )
    )


def dependents_flagged(session: Session, library_id: UUID, predecessors: Any) -> list[UUID]:
    """Current approvals now waiting on a proposal in ``predecessors``."""
    successor, predecessor = aliased(Action), aliased(Action)
    through_folders: list[UUID] = []
    folders = folder_waits(session, library_id)
    if folders.members:
        named = set(session.scalars(select(Action.id).where(Action.id.in_(predecessors))))
        behind = {group for group, ids in folders.members.items() if named.intersection(ids)}
        waiting = [m for m, needed in folders.needs.items() if behind.intersection(needed)]
        through_folders = list(
            session.scalars(
                select(Action.id).where(
                    is_one_of(Action.id, list(set(waiting) - named)),
                    _active(Action.id, Verdict.APPROVED),
                )
            )
        )
    found = set(
        session.scalars(
            select(successor.id)
            .join(ActionDependency, ActionDependency.successor_id == successor.id)
            .join(predecessor, predecessor.id == ActionDependency.predecessor_id)
            .where(
                predecessor.id.in_(predecessors),
                predecessor.status == ActionStatus.PROPOSED.value,
                successor.library_id == library_id,
                successor.status == ActionStatus.PROPOSED.value,
                _active(successor.id, Verdict.APPROVED),
                ~_active(predecessor.id, Verdict.REJECTED),
            )
        )
    )
    return sorted(found.union(through_folders))


def filter_conditions(
    session: Session,
    library_id: UUID,
    *,
    action_type: str | None = None,
    facet: str | None = None,
    basis: str | None = None,
    evidence_classes: Collection[str] | None = None,
    file_id: UUID | None = None,
    policy_id: UUID | None = None,
    has_conflict: bool | None = None,
    needs_revalidation: bool | None = None,
    approval_ended: bool | None = None,
    waiting: bool | None = None,
    stage: Stage | None = None,
) -> list[Any]:
    """The filters the list, the groups and a bulk preview share."""
    where: list[Any] = [Action.library_id == library_id]
    # Moves are listed apart, unless one file's proposals are asked for (ADR-0095).
    if action_type is None and file_id is None:
        where.append(Action.type != ActionType.MOVE_FILE.value)
    if action_type is not None:
        where.append(Action.type == action_type)
    if facet is not None:
        where.append(Action.facet == facet)
    if basis is not None:
        where.append(Action.basis == basis)
    if evidence_classes is not None:
        where.append(Action.evidence_class.in_(sorted(evidence_classes)))
    if file_id is not None:
        where.append(or_(Action.target_file_id == file_id, Action.counterpart_file_id == file_id))
    if policy_id is not None:
        where.append(
            Action.id.in_(select(ActionPolicy.action_id).where(ActionPolicy.policy_id == policy_id))
        )
    if has_conflict is not None:
        conflicted = select(conflict_members(library_id).c.action_id)
        where.append(Action.id.in_(conflicted) if has_conflict else Action.id.not_in(conflicted))
    for wanted, find in (
        (needs_revalidation, needs_revalidation_ids),
        (approval_ended, approval_ended_ids),
        (waiting, waiting_ids),
    ):
        if wanted is not None:
            matched = is_one_of(Action.id, find(session, library_id))
            where.append(matched if wanted else ~matched)
    if stage is not None:
        where.append(is_one_of(Action.id, stage_ids(session, library_id, stage)))
    return where


# ---------------------------------------------------------------------------
# One at a time
# ---------------------------------------------------------------------------


def _locked(
    session: Session, library_id: UUID, action_id: UUID
) -> tuple[Action, ActionDecision | None]:
    lock_review(session, library_id)
    action = session.scalar(
        select(Action)
        .where(
            Action.id == action_id,
            Action.library_id == library_id,
            Action.status != ActionStatus.DRAFT.value,
        )
        .execution_options(populate_existing=True)
    )
    if action is None:
        raise LookupError("No such proposal.")
    active = session.scalar(
        select(ActionDecision)
        .where(ActionDecision.action_id == action_id, ActionDecision.revoked_at.is_(None))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return action, active


def _end(decision: ActionDecision, reason: RevokeReason) -> None:
    decision.revoked_at = func.clock_timestamp()
    decision.revoke_reason = reason.value


def _record(
    session: Session,
    library_id: UUID,
    action_id: UUID,
    verdict: Verdict,
    source: DecisionSource,
    note: str | None,
    active: ActionDecision | None,
) -> ActionDecision:
    if active is not None:
        _end(active, RevokeReason.REPLACED)
        # Before the insert: only one active decision per proposal is allowed.
        session.flush()
    decision = ActionDecision(
        library_id=library_id,
        action_id=action_id,
        verdict=verdict.value,
        source=source.value,
        note=note,
        # After the lock, unlike now(): a preview compares against it.
        decided_at=func.clock_timestamp(),
    )
    session.add(decision)
    session.flush()
    session.refresh(decision)
    return decision


def decide(
    session: Session,
    library_id: UUID,
    action_id: UUID,
    verdict: Verdict,
    *,
    note: str | None = None,
    reject_competing: Collection[UUID] | None = None,
) -> tuple[ActionDecision, list[UUID]]:
    """Approve or reject one proposal; returns the decision and what was rejected with it.

    Raises:
        LookupError: No such published proposal.
        DecisionRefusedError: It cannot be decided that way now.
    """
    action, active = _locked(session, library_id, action_id)
    if active is not None and active.verdict == verdict.value:
        return active, []
    if action.status != ActionStatus.PROPOSED.value:
        code = Blocked.NO_LONGER_CURRENT
        raise DecisionRefusedError(code.value, BLOCKED_MEANING[code])

    rejected: list[UUID] = []
    if verdict is Verdict.APPROVED:
        favour_hash_joins(session)
        checked = validity(library_id, [action_id])
        blocked = session.scalar(select(checked.c.code))
        if blocked is not None:
            raise DecisionRefusedError(blocked, BLOCKED_MEANING[Blocked(blocked)])
        favour_hash_joins(session)
        pairs = opposing_pairs(library_id, [action_id], with_rejected=True).subquery()
        opposing = sorted(session.scalars(select(pairs.c.other_id)))
        approved = sorted(
            session.scalars(
                select(ActionDecision.action_id).where(
                    ActionDecision.action_id.in_(opposing),
                    ActionDecision.revoked_at.is_(None),
                    ActionDecision.verdict == Verdict.APPROVED.value,
                )
            )
        )
        if approved:
            raise DecisionRefusedError(
                "approved_competitor",
                "A proposal it contradicts is approved. Withdraw that approval first.",
                approved,
            )
        if set(reject_competing or ()) != set(opposing):
            if reject_competing is None:
                raise DecisionRefusedError(
                    Blocked.CONFLICTING.value, BLOCKED_MEANING[Blocked.CONFLICTING], opposing
                )
            raise DecisionRefusedError(
                "competing_changed",
                "The competing proposals are not the ones you named. Look again and choose.",
                opposing,
            )
        for other in opposing:
            _record(
                session,
                library_id,
                other,
                Verdict.REJECTED,
                DecisionSource.CONFLICT_CHOICE,
                None,
                None,
            )
        rejected = opposing

    decision = _record(session, library_id, action_id, verdict, DecisionSource.OWNER, note, active)
    return decision, rejected


def revoke(session: Session, library_id: UUID, action_id: UUID) -> ActionDecision:
    """Withdraw the active approval or rejection, keeping the record of it.

    Raises:
        LookupError: No such published proposal.
        DecisionRefusedError: There is no active decision.
    """
    _action, active = _locked(session, library_id, action_id)
    if active is None:
        raise DecisionRefusedError("not_decided", "There is no decision to withdraw.")
    _end(active, RevokeReason.OWNER_REVOKED)
    session.flush()
    session.refresh(active)
    return active


# ---------------------------------------------------------------------------
# Bulk
# ---------------------------------------------------------------------------


def _items(preview_id: UUID, *where: Any) -> Any:
    return select(DecisionPreviewItem.action_id).where(
        DecisionPreviewItem.preview_id == preview_id, *where
    )


def _codes(session: Session, preview: DecisionPreview, ids: Any, *, confirming: bool) -> Any:
    """``(action_id, code)`` for the items that do not qualify, first match winning."""
    action = aliased(Action)
    active = aliased(ActionDecision)
    held = and_(active.action_id == action.id, active.revoked_at.is_(None))
    verb = DecisionVerb(preview.verb)

    if verb is DecisionVerb.REVOKE:
        # The decision must be the one that was there when the preview was taken.
        code: Any = case(
            (
                or_(active.id.is_(None), active.decided_at > preview.created_at),
                literal("already_revoked"),
            ),
            (active.verdict != preview.filters["decision"], literal("already_revoked")),
        )
        statement = (
            select(action.id.label("action_id"), code.label("code"))
            .outerjoin(active, held)
            .where(action.id.in_(ids), code.is_not(None) if confirming else literal(False))
        )
        return statement.subquery()

    decided = [
        (active.verdict == Verdict.APPROVED.value, literal("already_approved")),
        (active.verdict == Verdict.REJECTED.value, literal("already_rejected")),
    ]
    if verb is DecisionVerb.REJECT:
        code = case(
            *reversed(decided),
            (
                action.status != ActionStatus.PROPOSED.value,
                literal(Blocked.NO_LONGER_CURRENT.value),
            ),
        )
        statement = select(action.id.label("action_id"), code.label("code")).outerjoin(active, held)
    else:
        checked = validity(preview.library_id, ids)
        conflicted = is_one_of(action.id, conflicted_ids(session, preview.library_id))
        code = func.coalesce(
            case(*decided),
            checked.c.code,
            case((conflicted, literal(Blocked.CONFLICTING.value))),
            # Never approved in bulk, whatever filter chose it (ADR-0106).
            case(
                (
                    action.evidence_class == EvidenceClass.MEASURED_CHECK.value,
                    literal("measured_to_check"),
                )
            ),
        )
        statement = (
            select(action.id.label("action_id"), code.label("code"))
            .join(checked, checked.c.action_id == action.id)
            .outerjoin(active, held)
        )
    return statement.where(action.id.in_(ids), code.is_not(None)).subquery()


def _mark(session: Session, preview_id: UUID, codes: Any, column: str) -> int:
    result = session.execute(
        update(DecisionPreviewItem)
        .where(
            DecisionPreviewItem.preview_id == preview_id,
            DecisionPreviewItem.action_id == codes.c.action_id,
        )
        .values({column: codes.c.code})
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)


def create_preview(
    session: Session,
    library_id: UUID,
    *,
    verb: DecisionVerb,
    action_type: str,
    evidence_classes: Collection[str],
    decision: Verdict | None = None,
    facet: str | None = None,
    basis: str | None = None,
    file_id: UUID | None = None,
    policy_id: UUID | None = None,
    has_conflict: bool | None = None,
    needs_revalidation: bool | None = None,
    approval_ended: bool | None = None,
    waiting: bool | None = None,
    stage: Stage | None = None,
) -> DecisionPreview:
    """Store every proposal the filter matches now, eligible or not (ADR-0034)."""
    if not evidence_classes:
        raise ValueError("Name at least one evidence class.")
    if (verb is DecisionVerb.REVOKE) != (decision is not None):
        raise ValueError("A decision is named to revoke, and only then.")
    favour_hash_joins(session)
    lock_review(session, library_id)

    requested = {
        "decision": decision.value if decision else None,
        "facet": facet,
        "basis": basis,
        "file_id": str(file_id) if file_id else None,
        "policy_id": str(policy_id) if policy_id else None,
        "has_conflict": has_conflict,
        "needs_revalidation": needs_revalidation,
        "approval_ended": approval_ended,
        "waiting": waiting,
        "stage": stage.value if stage else None,
    }
    created = session.execute(select(func.clock_timestamp())).scalar_one()
    preview = DecisionPreview(
        library_id=library_id,
        verb=verb.value,
        action_type=action_type,
        evidence_classes=sorted(set(evidence_classes)),
        filters={k: v for k, v in requested.items() if v is not None},
        matched=0,
        eligible=0,
        created_at=created,
        expires_at=created + PREVIEW_LIFETIME,
    )
    session.add(preview)
    session.flush()

    where = filter_conditions(
        session,
        library_id,
        action_type=action_type,
        facet=facet,
        basis=basis,
        evidence_classes=set(evidence_classes),
        file_id=file_id,
        policy_id=policy_id,
        has_conflict=has_conflict,
        needs_revalidation=needs_revalidation,
        approval_ended=approval_ended,
        waiting=waiting,
        stage=stage,
    )
    if decision is not None:
        where += [
            Action.status.in_([ActionStatus.PROPOSED.value, ActionStatus.STALE.value]),
            has_verdict(decision.value),
        ]
    else:
        where.append(Action.status == ActionStatus.PROPOSED.value)

    matched = session.execute(
        insert(DecisionPreviewItem).from_select(
            ["preview_id", "action_id", "position"],
            select(
                literal(preview.id),
                Action.id,
                func.row_number().over(order_by=(File.relative_path, Action.facet, Action.id)),
            )
            .join(File, File.id == Action.target_file_id)
            .where(*where),
        ),
        execution_options={"preserve_rowcount": True},
    )
    preview.matched = int(getattr(matched, "rowcount", 0) or 0)
    excepted = 0
    if verb is not DecisionVerb.REVOKE:
        codes = _codes(session, preview, _items(preview.id), confirming=False)
        excepted = _mark(session, preview.id, codes, "exception_code")
    preview.eligible = preview.matched - excepted
    session.flush()
    return preview


def confirm_preview(
    session: Session, library_id: UUID, preview_id: UUID, expected_count: int
) -> DecisionPreview:
    """Apply a preview to what it stored, skipping what no longer qualifies.

    A preview already confirmed is returned as it was recorded.

    Raises:
        LookupError: No such preview.
        DecisionRefusedError: The count differs, it has expired or nothing is eligible.
    """
    favour_hash_joins(session)
    lock_review(session, library_id)
    preview = session.scalar(
        select(DecisionPreview)
        .where(DecisionPreview.id == preview_id, DecisionPreview.library_id == library_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if preview is None:
        raise LookupError("No such preview.")
    if preview.confirmed_at is not None:
        return preview
    now = session.execute(select(func.clock_timestamp())).scalar_one()
    if preview.expires_at <= now:
        raise DecisionRefusedError("preview_expired", "This preview has expired. Take a new one.")
    if expected_count != preview.eligible:
        raise DecisionRefusedError(
            "expected_count_mismatch",
            f"This preview would act on {preview.eligible}, not {expected_count}.",
        )
    if not preview.eligible:
        raise DecisionRefusedError("nothing_eligible", "Nothing in this preview can be acted on.")

    eligible = DecisionPreviewItem.exception_code.is_(None)
    skipped = _mark(
        session,
        preview.id,
        _codes(session, preview, _items(preview.id, eligible), confirming=True),
        "skip_reason",
    )
    chosen = _items(preview.id, eligible, DecisionPreviewItem.skip_reason.is_(None))
    verb = DecisionVerb(preview.verb)
    if verb is DecisionVerb.REVOKE:
        result = session.execute(
            update(ActionDecision)
            .where(
                ActionDecision.action_id.in_(chosen),
                ActionDecision.revoked_at.is_(None),
                ActionDecision.verdict == preview.filters["decision"],
            )
            .values(
                revoked_at=now,
                revoke_reason=RevokeReason.OWNER_REVOKED.value,
                revoked_preview_id=preview.id,
            )
            .execution_options(synchronize_session=False)
        )
    else:
        verdict = Verdict.APPROVED if verb is DecisionVerb.APPROVE else Verdict.REJECTED
        rows = chosen.subquery()
        result = session.execute(
            insert(ActionDecision).from_select(
                ["id", "library_id", "action_id", "verdict", "source", "preview_id", "decided_at"],
                select(
                    func.gen_random_uuid(),
                    literal(library_id),
                    rows.c.action_id,
                    literal(verdict.value),
                    literal(DecisionSource.BULK.value),
                    literal(preview.id),
                    literal(now),
                ),
                include_defaults=False,
            ),
            execution_options={"preserve_rowcount": True},
        )
    applied = int(getattr(result, "rowcount", 0) or 0)
    if applied + skipped != preview.eligible:
        raise RuntimeError("A bulk decision did not account for every item; nothing was written.")
    preview.confirmed_at = now
    preview.applied = applied
    preview.skipped = skipped
    session.flush()
    return preview


def prune_previews(session: Session) -> int:
    """Delete previews that expired unconfirmed. The API role cannot."""
    result = session.execute(
        delete(DecisionPreview)
        .where(DecisionPreview.confirmed_at.is_(None), DecisionPreview.expires_at < func.now())
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)
