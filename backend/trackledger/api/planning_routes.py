"""Simulations, proposals and rule sets (release 0.4).

Everything here reads, apart from enqueueing and cancelling the simulation job.
Only published proposals are ever returned: a draft belongs to a run that has not
finished (ADR-0032). No size or storage figure is computed or returned.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated, Any, Final

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import and_, case, func, literal, or_, select, text
from sqlalchemy.orm import aliased

from trackledger.api.admission import pending_job, refuse_if_busy
from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.api.job_table import shown_error
from trackledger.enrichment.effective import effective_answers
from trackledger.jobs import queue
from trackledger.logging import get_logger
from trackledger.measurement.states import FIELDS
from trackledger.persistence.analysis import (
    AnalysisRun,
    DeclinedValue,
    InheritanceSuggestion,
    PairDecision,
    ReviewDecision,
)
from trackledger.persistence.catalogue import File, FileState, FileTags
from trackledger.persistence.enrichment import MetadataDecision, MetadataRule
from trackledger.persistence.library import resolve_library
from trackledger.persistence.measurement import AudioAnalysis
from trackledger.persistence.models import Job, JobKind, JobState
from trackledger.persistence.planning import (
    Action,
    ActionBasis,
    ActionDecision,
    ActionDependency,
    ActionPolicy,
    ActionStatus,
    ActionType,
    ArtistMapping,
    EvidenceClass,
    Policy,
    PolicyKind,
    SimulationRun,
    SimulationStatus,
    Verdict,
)
from trackledger.planning import portable, projection
from trackledger.planning.conflicts import (
    CONFLICT_MEANING,
    ConflictKind,
    conflict_counts,
    conflict_members,
    conflicted_ids,
    favour_hash_joins,
    is_one_of,
    opposing_pairs,
)
from trackledger.planning.decisions import (
    CONFIDENCE_LABEL,
    Confidence,
    approval_ended_ids,
    confidence_of,
    evidence_classes_for,
    filter_conditions,
    has_verdict,
)
from trackledger.planning.evaluate import EVALUATOR_VERSION
from trackledger.planning.policies import current_policies
from trackledger.planning.previews import scan_changes
from trackledger.planning.stages import Stage
from trackledger.planning.validity import BLOCKED_MEANING, PROPOSES, Blocked, validity

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from sqlalchemy.orm import Session

    from trackledger.persistence.catalogue import Library

__all__ = ["competing_entries", "current_library", "decision_body", "planning_router"]

_logger = get_logger(__name__)

planning_router = APIRouter(tags=["planning"])

MAX_PAGE_SIZE = 100

_PATH_PROPOSALS = {
    "produced": False,
    "reason": (
        "Simulations never propose renames or moves. Naming shows how files would be named."
    ),
}

#: Why something was held back, in the words shown beside its count.
HELD_MEANING: dict[str, str] = {
    "evidence_out_of_date": "A copy is missing or has changed since duplicates were checked for.",
    "stale_decision": "You decided about an earlier version of one of these files.",
    "marked_distinct": "You marked two of these files as different recordings.",
    "no_valid_file": "None of these copies is playable.",
    "quality_incomparable": "The rules cannot tell which copy has the better audio.",
    "keeper_not_playable": "The copy you chose to keep is not playable.",
    "no_surviving_copy": "Removing what you marked unwanted would leave no playable copy.",
    "contradictory_decisions": "A file is marked to keep in one place and unwanted in another.",
    "relation_not_eligible": "The duplicate rules do not allow removal on this evidence.",
    "rule_accepted_pair_needs_review": (
        "Your recording rules accepted this pair; confirm it before anything is removed."
    ),
    "too_many_competing_values": "The copies offer too many different values to choose from.",
    "value_may_be_truncated": "A value may have been cut off when it was read, so it was not used.",
    "accepted_suggestion_target_not_kept": (
        "You accepted a transfer into a file that is not the copy being kept."
    ),
    "accepted_suggestion_source_unavailable": (
        "You accepted a transfer from a copy that is no longer alongside the kept one."
    ),
    "accepted_suggestion_not_copies": (
        "You accepted a transfer between files that are no longer copies of each other."
    ),
    "accepted_suggestion_overruled": (
        "You accepted a transfer into a field you have since typed or locked."
    ),
    "accepted_answer_needs_another_look": (
        "You accepted or typed this for an earlier version of the file."
    ),
    "artist_name_shared": (
        "Another artist is written the same way, so an unmatched track was left alone."
    ),
    "artist_name_waits_for_release": (
        "An album artist name waits until a proposed release change has been carried out."
    ),
    "field_locked": "Something could change this, but you locked the field.",
    "credit_waits_for_copy": ("The credit is not tidied while a copy offers an artist or title."),
    "credit_typed_value_kept": "Tidying the credit would change a value you typed.",
    "does_not_fit_format": (
        "The file's format cannot hold a value, so it is not written, and a copy holding "
        "one that no other file has is not removed."
    ),
    "kept_by_rule": "A rule of yours keeps the value already in the file.",
    "credit_approved_change_kept": ("Tidying the credit would replace a change you have approved."),
    "typed_value_disagrees": ("You chose a release and typed a value that does not agree with it."),
    "match_on_copy_to_remove": (
        "You accepted a match for a copy that is itself proposed for removal."
    ),
}

_ACTION_SORTS = {
    "path": File.relative_path,
    "type": Action.type,
    "created_at": Action.created_at,
    "status_changed_at": Action.status_changed_at,
}
_RUN_SORTS = {
    "started_at": SimulationRun.started_at,
    "finished_at": SimulationRun.finished_at,
    "status": SimulationRun.status,
}

_Page = Annotated[int, Query(ge=1)]
_PageSize = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]
_Direction = Annotated[str, Query(pattern="^(asc|desc)$")]


def current_library(session: Session) -> Library:
    library = resolve_library(session)
    if library is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No library is configured. Set one in Settings first.",
        )
    return library


def _paged(page: int, page_size: int, total: int) -> dict[str, int]:
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if total else 0,
    }


def _ordering(allowed: dict[str, Any], sort: str, direction: str) -> Any:
    column = allowed.get(sort)
    if column is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Cannot sort by '{sort}'. Expected one of: {', '.join(sorted(allowed))}.",
        )
    return (column.desc() if direction == "desc" else column.asc()).nulls_last()


def _iso(value: Any) -> str | None:
    return value.isoformat() if value else None


# ---------------------------------------------------------------------------
# Simulations
# ---------------------------------------------------------------------------


def _held_message(reason: str, entry: dict[str, Any]) -> str:
    message = HELD_MEANING.get(reason, reason)
    values = entry.get("values")
    return f"{message} Held back for: {'; '.join(values)}." if values else message


def _run_summary(session: Session, run: SimulationRun) -> dict[str, Any]:
    state, error = run.status, run.error
    if state == SimulationStatus.RUNNING.value and run.job_id is not None:
        job_state = session.scalar(select(Job.state).where(Job.id == run.job_id))
        if job_state in {s.value for s in JobState.terminal()}:
            state = SimulationStatus.FAILED.value
            error = "worker stopped before finishing"
    return {
        "id": str(run.id),
        "job_id": str(run.job_id) if run.job_id else None,
        "status": state,
        "error": shown_error(session, error),
        "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at),
        "evaluator_version": run.evaluator_version,
        "policies": run.policies,
        "counters": {
            name: getattr(run, name)
            for name in (
                "sets_considered",
                "sets_held",
                "proposals_current",
                "proposals_created",
                "proposals_reused",
                "proposals_superseded",
                "proposals_withdrawn",
                "approvals_ended",
                "conflicts",
            )
        },
        "held": [
            {
                "reason": reason,
                "message": _held_message(reason, entry),
                "count": entry["count"],
                "examples": entry["examples"],
            }
            for reason, entry in sorted(run.held.items())
        ],
        "path_proposals": _PATH_PROPOSALS,
    }


@planning_router.post("/simulations", status_code=status.HTTP_202_ACCEPTED)
def start_simulation(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Enqueue a simulation of the current rule sets."""
    library = current_library(session)
    refuse_if_busy(session, library.id, JobKind.POLICY_SIMULATION.value)
    job = queue.enqueue(
        session,
        kind=JobKind.POLICY_SIMULATION.value,
        pool="analysis",
        payload={"library_id": str(library.id)},
        max_attempts=1,
    )
    job_id = job.id
    session.commit()
    _logger.info("simulation_enqueued", job_id=str(job_id))
    return {"job_id": str(job_id), "state": "queued"}


@planning_router.get("/simulations")
def list_simulations(
    session: SessionDep,
    _owner: OwnerDep,
    page: _Page = 1,
    page_size: _PageSize = 20,
    sort: Annotated[str, Query(max_length=32)] = "started_at",
    direction: _Direction = "desc",
) -> dict[str, Any]:
    library = current_library(session)
    ordering = _ordering(_RUN_SORTS, sort, direction)
    where = SimulationRun.library_id == library.id
    total = session.scalar(select(func.count()).select_from(SimulationRun).where(where)) or 0
    runs = session.scalars(
        select(SimulationRun)
        .where(where)
        .order_by(ordering, SimulationRun.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {
        "simulations": [_run_summary(session, run) for run in runs],
        **_paged(page, page_size, total),
    }


def _run(session: Session, run_id: uuid.UUID) -> SimulationRun:
    run = session.get(SimulationRun, run_id)
    if run is None or run.library_id != current_library(session).id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such simulation.")
    return run


@planning_router.get("/simulations/{run_id}")
def get_simulation(run_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    return _run_summary(session, _run(session, run_id))


@planning_router.post("/simulations/{run_id}/cancel")
def cancel_simulation(run_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Cancel through the job queue; nothing from a cancelled run is published."""
    run = _run(session, run_id)
    if run.status != SimulationStatus.RUNNING.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"This simulation is already {run.status}."
        )
    if run.job_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This simulation has no job to cancel. It will be released when its lease expires.",
        )
    job_id = run.job_id
    state = queue.cancel(session, job_id)
    session.commit()
    return {"run_id": str(run_id), "job_id": str(job_id), "job_state": state}


# ---------------------------------------------------------------------------
# Proposals
# ---------------------------------------------------------------------------


def _file_refs(session: Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, Any]:
    if not ids:
        return {}
    return {
        row.id: row
        for row in session.execute(
            select(File.id, File.relative_path, File.current_revision_id, File.state).where(
                File.id.in_(ids)
            )
        )
    }


def decision_body(decision: ActionDecision) -> dict[str, Any]:
    return {
        "id": str(decision.id),
        "verdict": decision.verdict,
        "source": decision.source,
        "note": decision.note,
        "decided_at": _iso(decision.decided_at),
    }


def _active_decisions(
    session: Session, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, ActionDecision]:
    return {
        d.action_id: d
        for d in session.scalars(
            select(ActionDecision).where(
                ActionDecision.action_id.in_(ids), ActionDecision.revoked_at.is_(None)
            )
        )
    }


def _by_rule(
    session: Session, library_id: uuid.UUID, actions: Sequence[Action]
) -> dict[uuid.UUID, dict[str, Any]]:
    """The rule that accepts what each proposal rests on, where the owner has not.

    Looked up as shown: a proposal outlives the answer passing from rule to owner.
    """
    matched = [a for a in actions if "match" in a.evidence]
    if not matched:
        return {}
    answered = effective_answers(library_id).c
    rows = session.execute(
        select(
            answered.file_id,
            answered.kind,
            answered.recording_id,
            MetadataRule.rule_key,
            MetadataRule.name,
        )
        .join(MetadataRule, MetadataRule.id == answered.rule_id)
        .where(answered.file_id.in_([a.target_file_id for a in matched]))
    )
    rules = {(row.file_id, row.kind): row for row in rows}
    found = {}
    for action in matched:
        match = action.evidence["match"]
        kind = "album" if "release" in match else "match"
        rule = rules.get((action.target_file_id, kind))
        if rule is not None and str(rule.recording_id) == match["recording_id"]:
            what = "release" if kind == "album" else "match"
            found[action.id] = {
                "rule_key": str(rule.rule_key),
                "name": rule.name,
                "reason": {
                    "code": "accepted_by_rule",
                    "message": f"Your rule {rule.name} accepts this {what}.",
                },
            }
    return found


def _written_as(
    session: Session, actions: Sequence[Action], files: dict[uuid.UUID, File]
) -> dict[uuid.UUID, dict[str, str | None]]:
    """The tag each field of a tag proposal would be written as (ADR-0084)."""
    tagged = [a for a in actions if a.type == ActionType.SET_TAG_FIELDS.value]
    versions: dict[uuid.UUID, list[str]] = dict(
        session.execute(
            select(FileTags.revision_id, FileTags.tag_versions).where(
                FileTags.revision_id.in_([a.target_revision_id for a in tagged])
            )
        ).all()
    )
    return {
        a.id: {
            c["field"]: portable.tag_for(
                files[a.target_file_id].relative_path,
                c["field"],
                versions.get(a.target_revision_id, ()),
            )
            for c in a.changes
        }
        for a in tagged
    }


def _rows(
    session: Session,
    library_id: uuid.UUID,
    actions: Sequence[Action],
    folders: projection.FolderWaits | None = None,
) -> list[dict[str, Any]]:
    """List rows for a page of proposals, with a fixed number of queries."""
    ids = [a.id for a in actions]
    if not ids:
        return []
    favour_hash_joins(session)
    folders = folders or projection.folder_waits(session, library_id)
    predecessor_ids = set(projection.with_predecessors(session, library_id, ids, folders))
    members = conflict_members(library_id)
    conflicts: dict[uuid.UUID, int] = dict(
        session.execute(
            select(members.c.action_id, func.count())
            .where(members.c.action_id.in_([*ids, *predecessor_ids]))
            .group_by(members.c.action_id)
        ).all()
    )
    conflicted_predecessors = [i for i in predecessor_ids if i in conflicts]
    conflicts = {i: n for i, n in conflicts.items() if i in set(ids)}
    waiting: dict[uuid.UUID, int] = {}
    if predecessor_ids:
        # Scoped by a list: a subquery here plans as nested loops over everything.
        source = projection.judged(library_id, conflicted_predecessors, list(predecessor_ids))
        waits = projection.waiting_counts(session, library_id, source, ids, folders)
        waiting = dict(session.execute(select(waits.c.action_id, waits.c.count)).all())
    dependencies = dict(
        session.execute(
            select(ActionDependency.successor_id, func.count())
            .where(ActionDependency.successor_id.in_(ids))
            .group_by(ActionDependency.successor_id)
        ).all()
    )
    policies: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for action_id, policy_id, kind, version in session.execute(
        select(ActionPolicy.action_id, Policy.id, Policy.kind, Policy.version)
        .join(Policy, Policy.id == ActionPolicy.policy_id)
        .where(ActionPolicy.action_id.in_(ids))
        .order_by(Policy.kind)
    ):
        policies.setdefault(action_id, []).append(
            {"kind": kind, "policy_id": str(policy_id), "version": version}
        )

    decisions = _active_decisions(session, ids)
    verdicts = {action_id: d.verdict for action_id, d in decisions.items()}
    # A rejected proposal is in no conflict, yet approving it may still be refused.
    rejected = [i for i in ids if verdicts.get(i) == Verdict.REJECTED.value]
    opposed: set[uuid.UUID] = set(conflicts)
    if rejected:
        pairs = opposing_pairs(library_id, rejected, with_rejected=True).subquery()
        opposed.update(session.scalars(select(pairs.c.action_id)))
    checked = validity(library_id, ids)
    blocked: dict[uuid.UUID, str | None] = dict(
        session.execute(select(checked.c.action_id, checked.c.code)).all()
    )
    # Everything from here looks up this page's ids only.
    favour_hash_joins(session, on=False)
    files = _file_refs(
        session, {f for a in actions for f in (a.target_file_id, a.counterpart_file_id)}
    )
    by_rule = _by_rule(session, library_id, actions)
    written = _written_as(session, actions, files)
    stale_approvals = {
        a.id
        for a in actions
        if a.status == ActionStatus.PROPOSED.value
        and verdicts.get(a.id) == Verdict.APPROVED.value
        and blocked.get(a.id) is not None
    }
    for action_id in opposed:
        blocked[action_id] = blocked.get(action_id) or Blocked.CONFLICTING.value

    predecessor = aliased(Action)
    undecided: dict[uuid.UUID, int] = dict(
        session.execute(
            select(ActionDependency.successor_id, func.count())
            .join(predecessor, predecessor.id == ActionDependency.predecessor_id)
            .where(
                ActionDependency.successor_id.in_(ids),
                predecessor.status == ActionStatus.PROPOSED.value,
                ~select(ActionDecision.id)
                .where(
                    ActionDecision.action_id == predecessor.id,
                    ActionDecision.revoked_at.is_(None),
                )
                .exists(),
            )
            .group_by(ActionDependency.successor_id)
        ).all()
    )

    def why(code: str | None) -> str | None:
        return None if code is None else BLOCKED_MEANING[Blocked(code)]

    def ref(file_id: uuid.UUID, revision_id: uuid.UUID) -> dict[str, Any]:
        return {
            "file_id": str(file_id),
            "revision_id": str(revision_id),
            "path": files[file_id].relative_path,
        }

    def changed(file_id: uuid.UUID, revision_id: uuid.UUID) -> bool:
        file = files[file_id]
        return bool(
            file.current_revision_id != revision_id or file.state != FileState.PRESENT.value
        )

    return [
        {
            "id": str(a.id),
            "type": a.type,
            "facet": a.facet,
            "status": a.status,
            "stale_reason": a.stale_reason,
            "basis": a.basis,
            "evidence_class": a.evidence_class,
            "changes": a.changes,
            "reasons": a.reasons + ([by_rule[a.id]["reason"]] if a.id in by_rule else []),
            "written_as": written.get(a.id, {}),
            "rule": None
            if a.id not in by_rule
            else {name: by_rule[a.id][name] for name in ("rule_key", "name")},
            "target": ref(a.target_file_id, a.target_revision_id),
            "counterpart": ref(a.counterpart_file_id, a.counterpart_revision_id),
            "policies": policies.get(a.id, []),
            "conflict_count": conflicts.get(a.id, 0),
            "dependency_count": dependencies.get(a.id, 0),
            "undecided_dependency_count": undecided.get(a.id, 0),
            "needs_revalidation": a.id in stale_approvals,
            "waiting_count": (
                waiting.get(a.id, 0) if a.status == ActionStatus.PROPOSED.value else 0
            ),
            "decision": decision_body(decisions[a.id]) if a.id in decisions else None,
            "confidence": confidence_of(a.evidence_class).value,
            "blocked": blocked.get(a.id),
            "blocked_message": why(blocked.get(a.id)),
            "contested": verdicts.get(a.id) == Verdict.APPROVED.value and a.id in conflicts,
            "source_changed": changed(a.target_file_id, a.target_revision_id)
            or changed(a.counterpart_file_id, a.counterpart_revision_id),
            "created_at": _iso(a.created_at),
            "status_changed_at": _iso(a.status_changed_at),
        }
        for a in actions
    ]


_DecisionFilter = Annotated[str | None, Query(pattern="^(undecided|approved|rejected)$")]
_State = Annotated[str, Query(alias="status", pattern="^(proposed|stale)$")]


@planning_router.get("/actions")
def list_actions(
    session: SessionDep,
    _owner: OwnerDep,
    state: _State = "proposed",
    action_type: Annotated[ActionType | None, Query(alias="type")] = None,
    facet: Annotated[str | None, Query(max_length=32)] = None,
    basis: ActionBasis | None = None,
    evidence_class: EvidenceClass | None = None,
    file_id: uuid.UUID | None = None,
    policy_id: uuid.UUID | None = None,
    has_conflict: bool | None = None,
    needs_revalidation: bool | None = None,
    approval_ended: bool | None = None,
    waiting: bool | None = None,
    stage: Stage | None = None,
    decision: _DecisionFilter = None,
    confidence: Confidence | None = None,
    page: _Page = 1,
    page_size: _PageSize = 50,
    sort: Annotated[str, Query(max_length=32)] = "path",
    direction: _Direction = "asc",
) -> dict[str, Any]:
    """Published proposals. ``file_id`` matches either side of a proposal."""
    library = current_library(session)
    favour_hash_joins(session)
    ordering = _ordering(_ACTION_SORTS, sort, direction)
    where = [
        *filter_conditions(
            session,
            library.id,
            action_type=action_type,
            facet=facet,
            basis=basis,
            evidence_classes=None if evidence_class is None else [evidence_class.value],
            file_id=file_id,
            policy_id=policy_id,
            has_conflict=has_conflict,
            needs_revalidation=needs_revalidation,
            approval_ended=approval_ended,
            waiting=waiting,
            stage=stage,
        ),
        Action.status == state,
    ]
    if decision is not None:
        where.append(has_verdict(decision))
    if confidence is not None:
        where.append(Action.evidence_class.in_(evidence_classes_for(confidence)))

    total = session.scalar(select(func.count()).select_from(Action).where(*where)) or 0
    actions = session.scalars(
        select(Action)
        .join(File, File.id == Action.target_file_id)
        .where(*where)
        .order_by(ordering, File.relative_path, Action.facet, Action.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {"actions": _rows(session, library.id, actions), **_paged(page, page_size, total)}


_TYPE_LABEL = {
    ActionType.QUARANTINE_FILE.value: "Quarantine",
    ActionType.SET_TAG_FIELDS.value: "Change tags",
    ActionType.SET_ARTWORK.value: "Change artwork",
    ActionType.MOVE_FILE.value: "Move or rename",
}
_EVIDENCE_LABEL = {
    EvidenceClass.BYTES.value: "Identical bytes",
    EvidenceClass.PAYLOAD.value: "Identical encoded audio",
    EvidenceClass.DECODED.value: "Identical decoded audio",
    EvidenceClass.OWNER_CONFIRMED.value: "Confirmed by you",
    EvidenceClass.RULE_ACCEPTED.value: "Accepted by your rules",
    EvidenceClass.METADATA_MATCH.value: "Match you accepted",
    EvidenceClass.OWNER_TYPED.value: "Typed by you",
    EvidenceClass.CREDIT_FORMAT.value: "Tidied credit",
    EvidenceClass.ARTIST_MAPPING.value: "Artist name you chose",
    EvidenceClass.PATH_TEMPLATE.value: "Your naming template",
    EvidenceClass.MEASURED.value: "Measured from the audio",
    EvidenceClass.MEASURED_CHECK.value: "Measured, to check",
}
_STATUS_LABEL = {
    "undecided": "Undecided",
    "approved": "Approved",
    "rejected": "Rejected",
    "stale": "Out of date",
}
_GROUP_LABELS: dict[str, dict[str, str]] = {
    "type": _TYPE_LABEL,
    "evidence_class": _EVIDENCE_LABEL,
    "confidence": {c.value: label for c, label in CONFIDENCE_LABEL.items()},
    "status": _STATUS_LABEL,
    "facet": {
        "state": "File state",
        "artwork": "Artwork",
        "release": "Release details",
        "credit": "Tidied credit",
        "path": "Folder and file name",
    },
}


@planning_router.get("/actions/groups")
def group_actions(
    session: SessionDep,
    _owner: OwnerDep,
    group_by: Annotated[str, Query(pattern="^(type|evidence_class|confidence|status|facet)$")],
    state: _State = "proposed",
    action_type: Annotated[ActionType | None, Query(alias="type")] = None,
    facet: Annotated[str | None, Query(max_length=32)] = None,
    basis: ActionBasis | None = None,
    evidence_class: EvidenceClass | None = None,
    file_id: uuid.UUID | None = None,
    policy_id: uuid.UUID | None = None,
    has_conflict: bool | None = None,
    needs_revalidation: bool | None = None,
    approval_ended: bool | None = None,
    waiting: bool | None = None,
    stage: Stage | None = None,
    decision: _DecisionFilter = None,
    confidence: Confidence | None = None,
) -> dict[str, Any]:
    """Counts under the list's filters. Grouping by status ignores status and decision."""
    library = current_library(session)
    favour_hash_joins(session)
    where = filter_conditions(
        session,
        library.id,
        action_type=action_type,
        facet=facet,
        basis=basis,
        evidence_classes=None if evidence_class is None else [evidence_class.value],
        file_id=file_id,
        policy_id=policy_id,
        has_conflict=has_conflict,
        needs_revalidation=needs_revalidation,
        approval_ended=approval_ended,
        waiting=waiting,
        stage=stage,
    )
    if confidence is not None:
        where.append(Action.evidence_class.in_(evidence_classes_for(confidence)))
    if group_by == "status":
        where.append(Action.status.in_([ActionStatus.PROPOSED.value, ActionStatus.STALE.value]))
    else:
        where.append(Action.status == state)
        if decision is not None:
            where.append(has_verdict(decision))

    conflicted = is_one_of(Action.id, conflicted_ids(session, library.id))
    active = aliased(ActionDecision)
    key: Any
    if group_by == "status":
        key = case(
            (Action.status == ActionStatus.STALE.value, "stale"),
            else_=func.coalesce(active.verdict, "undecided"),
        )
    elif group_by == "confidence":
        key = case(
            *((Action.evidence_class.in_(evidence_classes_for(c)), c.value) for c in Confidence)
        )
    else:
        key = {
            "type": Action.type,
            "evidence_class": Action.evidence_class,
            "facet": Action.facet,
        }[group_by]
    keyed = (
        select(
            key.label("key"),
            Action.target_file_id.label("target"),
            case((conflicted, 1)).label("conflicting"),
        )
        .select_from(Action)
        .outerjoin(active, (active.action_id == Action.id) & active.revoked_at.is_(None))
        .where(*where)
        .subquery()
    )
    found = {
        row.key: row
        for row in session.execute(
            select(
                keyed.c.key,
                func.count().label("count"),
                func.count(func.distinct(keyed.c.target)).label("files"),
                func.count(keyed.c.conflicting).label("conflicting"),
            ).group_by(keyed.c.key)
        )
    }
    labels = _GROUP_LABELS[group_by]
    if group_by == "status":
        keys = list(labels)
    else:
        order = list(labels)
        keys = sorted(found, key=lambda k: (order.index(k) if k in order else len(order), k))
    groups = []
    for name in keys:
        row = found.get(name)
        groups.append(
            {
                "key": name,
                "label": labels.get(name, name.replace("_", " ").capitalize()),
                "count": row.count if row else 0,
                "files_affected": row.files if row else 0,
                "conflicting": row.conflicting if row else 0,
            }
        )
    return {"group_by": group_by, "groups": groups}


def _newly_measured(session: Session, library_id: uuid.UUID, since: datetime) -> bool:
    """Whether measuring has finished with something a simulation would now propose
    or withdraw.
    """
    if pending_job(session, library_id, JobKind.AUDIO_MEASUREMENT.value):
        return False
    blank = or_(
        *(
            and_(
                AudioAnalysis.measure == measure,
                func.coalesce(func.btrim(getattr(FileTags, name)), "") == "",
            )
            for measure, name in FIELDS.items()
        )
    )
    proposed = select(1).where(
        Action.library_id == library_id,
        Action.target_revision_id == AudioAnalysis.revision_id,
        Action.status == ActionStatus.PROPOSED.value,
        Action.evidence_class.in_(
            (EvidenceClass.MEASURED.value, EvidenceClass.MEASURED_CHECK.value)
        ),
    )
    query = (
        select(AudioAnalysis.revision_id)
        .join(File, File.current_revision_id == AudioAnalysis.revision_id)
        .outerjoin(FileTags, FileTags.revision_id == AudioAnalysis.revision_id)
        .where(
            AudioAnalysis.library_id == library_id,
            AudioAnalysis.measured_at > since,
            File.state == FileState.PRESENT.value,
            blank,
            or_(AudioAnalysis.status == "measured", proposed.exists()),
        )
    )
    return bool(session.scalar(select(query.exists())))


def inputs_changed(session: Session, library_id: uuid.UUID, run: SimulationRun) -> list[str]:
    """What has moved since ``run`` started, so its proposals may be behind."""
    since = run.started_at
    changed = []

    def any_row(*conditions: Any) -> bool:
        return bool(session.scalar(select(select(1).where(*conditions).exists())))

    if any_row(*scan_changes(library_id, since)):
        changed.append("scan")
    if any_row(AnalysisRun.library_id == library_id, AnalysisRun.finished_at > since):
        changed.append("analysis")
    if (
        any_row(
            ReviewDecision.library_id == library_id,
            or_(ReviewDecision.decided_at > since, ReviewDecision.revoked_at > since),
        )
        or any_row(
            PairDecision.library_id == library_id,
            or_(PairDecision.decided_at > since, PairDecision.revoked_at > since),
        )
        or any_row(
            InheritanceSuggestion.library_id == library_id,
            InheritanceSuggestion.decided_at > since,
        )
        or any_row(
            DeclinedValue.library_id == library_id,
            or_(DeclinedValue.decided_at > since, DeclinedValue.revoked_at > since),
        )
        or any_row(
            MetadataDecision.library_id == library_id,
            # An accepted match can change how a credit is tidied, chosen fields or not,
            # and a cover proposal rests on the chosen release.
            or_(
                PROPOSES,
                MetadataDecision.kind.in_(("album", "cover")),
                and_(MetadataDecision.kind == "match", MetadataDecision.recording_id.is_not(None)),
            ),
            or_(MetadataDecision.decided_at > since, MetadataDecision.revoked_at > since),
        )
        or any_row(
            ArtistMapping.library_id == library_id,
            or_(ArtistMapping.decided_at > since, ArtistMapping.revoked_at > since),
        )
        or any_row(
            MetadataRule.library_id == library_id,
            or_(
                MetadataRule.decided_at > since,
                MetadataRule.revoked_at > since,
                MetadataRule.last_changed_at > since,
            ),
        )
    ):
        changed.append("decisions")
    if _newly_measured(session, library_id, since):
        changed.append("measurements")
    if run.evaluator_version != EVALUATOR_VERSION:
        changed.append("evaluator")
    # No simulation reads the naming rules, so a new version of them changes nothing.
    unread = PolicyKind.PATH_NAMING
    used = {k: entry["policy_id"] for k, entry in run.policies.items() if k != unread.value}
    now = {
        kind.value: str(p.id)
        for kind, p in current_policies(session, library_id).items()
        if kind is not unread
    }
    if used != now:
        changed.append("policy")
    return changed


@planning_router.get("/actions/summary")
def action_summary(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = current_library(session)
    favour_hash_joins(session)
    proposed = ActionStatus.PROPOSED.value
    # Every figure leaves moves out but the ones under ``moves`` (ADR-0095).
    not_move = Action.type != ActionType.MOVE_FILE.value
    by_status = dict(
        session.execute(
            select(Action.status, func.count())
            .where(Action.library_id == library.id, not_move)
            .group_by(Action.status)
        ).all()
    )
    by_type = dict(
        session.execute(
            select(Action.type, func.count())
            .where(Action.library_id == library.id, Action.status == proposed, not_move)
            .group_by(Action.type)
        ).all()
    )
    last = session.scalar(
        select(SimulationRun)
        .where(
            SimulationRun.library_id == library.id,
            SimulationRun.status == SimulationStatus.COMPLETED.value,
        )
        .order_by(SimulationRun.started_at.desc())
        .limit(1)
    )
    verdict_counts = {
        (moves, verdict): count
        for moves, verdict, count in session.execute(
            select((~not_move).label("moves"), ActionDecision.verdict, func.count())
            .join(Action, Action.id == ActionDecision.action_id)
            .where(
                Action.library_id == library.id,
                Action.status == proposed,
                ActionDecision.revoked_at.is_(None),
            )
            .group_by(text("1"), ActionDecision.verdict)
        )
    }
    by_verdict = {v.value: verdict_counts.get((False, v.value), 0) for v in Verdict}
    move_verdicts = {v.value: verdict_counts.get((True, v.value), 0) for v in Verdict}
    moves_proposed = (
        session.scalar(
            select(func.count())
            .select_from(Action)
            .where(Action.library_id == library.id, Action.status == proposed, ~not_move)
        )
        or 0
    )
    conflicted = conflicted_ids(session, library.id)
    contested = session.scalar(
        select(func.count())
        .select_from(ActionDecision)
        .where(
            is_one_of(ActionDecision.action_id, conflicted),
            ActionDecision.revoked_at.is_(None),
            ActionDecision.verdict == Verdict.APPROVED.value,
        )
    )
    source = projection.judged(library.id, conflicted)
    waits = projection.waiting_counts(session, library.id, source)
    other = source.c.type != ActionType.MOVE_FILE.value
    lapsed = and_(source.c.approved, source.c.code.is_not(None))
    needs_revalidation, waiting, moves_lapsed = session.execute(
        select(
            func.count().filter(other, lapsed),
            func.count().filter(other, source.c.approved, waits.c.count.is_not(None)),
            func.count().filter(~other, lapsed),
        )
        .select_from(source)
        .outerjoin(waits, waits.c.action_id == source.c.action_id)
    ).one()
    ended = approval_ended_ids(session, library.id)
    moves_ended = (
        session.scalar(
            select(func.count()).select_from(Action).where(is_one_of(Action.id, ended), ~not_move)
        )
        or 0
    )
    return {
        "needs_revalidation": needs_revalidation,
        "approval_ended": len(ended) - moves_ended,
        "waiting": waiting,
        "by_decision": {
            "undecided": by_status.get(proposed, 0) - sum(by_verdict.values()),
            **by_verdict,
        },
        "moves": {
            "proposed": moves_proposed,
            "undecided": moves_proposed - sum(move_verdicts.values()),
            "approved": move_verdicts[Verdict.APPROVED.value],
            "rejected": move_verdicts[Verdict.REJECTED.value],
            "lapsed": moves_lapsed,
            "approval_ended": moves_ended,
        },
        "contested": contested or 0,
        "by_type": {t.value: by_type.get(t.value, 0) for t in ActionType},
        "by_status": {
            s.value: by_status.get(s.value, 0) for s in (ActionStatus.PROPOSED, ActionStatus.STALE)
        },
        "conflicts": conflict_counts(session, library.id),
        "conflicting_proposals": len(conflicted),
        "files_affected": session.scalar(
            select(func.count(func.distinct(Action.target_file_id))).where(
                Action.library_id == library.id, Action.status == proposed, not_move
            )
        )
        or 0,
        "last_run": None if last is None else _run_summary(session, last),
        "inputs_changed": [] if last is None else inputs_changed(session, library.id, last),
        "path_proposals": _PATH_PROPOSALS,
    }


#: The most moves a folder's respelling lists under one of them.
_FOLDER_WAITS_LISTED: Final = 50


def _related(
    session: Session,
    library_id: uuid.UUID,
    action_id: uuid.UUID,
    folders: projection.FolderWaits,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(predecessors, successors)``, each with its status, decision and whether it applies.

    ``applies`` is about the approved state, and is false for one that itself waits.
    """
    other = aliased(Action)
    described = (other.id, other.type, other.facet, other.status, other.changes)
    found = [
        list(
            session.execute(
                select(*described, ActionDependency.reason, File.relative_path)
                .select_from(ActionDependency)
                .join(other, other.id == theirs)
                .join(File, File.id == other.target_file_id)
                .where(
                    mine == action_id,
                    other.library_id == library_id,
                    other.status != ActionStatus.DRAFT.value,
                )
                .order_by(File.relative_path, other.facet, other.id)
            )
        )
        for mine, theirs in (
            (ActionDependency.successor_id, ActionDependency.predecessor_id),
            (ActionDependency.predecessor_id, ActionDependency.successor_id),
        )
    ]
    mates = {m for group in folders.needs.get(action_id, ()) for m in folders.members[group]}
    mates -= {action_id, *(row.id for row in found[0])}
    ids = [row.id for rows in found for row in rows]
    if not ids and not mates:
        return [], []

    every = [*ids, *mates]
    favour_hash_joins(session)
    closure = list({*every, *projection.with_predecessors(session, library_id, every, folders)})
    members = conflict_members(library_id)
    conflicted = set(
        session.scalars(select(members.c.action_id).where(is_one_of(members.c.action_id, closure)))
    )
    source = projection.judged(library_id, list(conflicted), closure)
    # Only whether each waits: counting for a whole folder is quadratic.
    waits = projection.waiting_counts(session, library_id, source, folders=folders)
    ready = set(
        session.scalars(
            select(source.c.action_id)
            .outerjoin(waits, waits.c.action_id == source.c.action_id)
            .where(projection.applies(source, projection.View.APPROVED), waits.c.count.is_(None))
        )
    )
    behind = list(mates - ready)
    if behind:
        found[0] += session.execute(
            select(
                *described,
                literal("same_folder_spelling").label("reason"),
                File.relative_path,
            )
            .join(File, File.id == other.target_file_id)
            .where(is_one_of(other.id, behind))
            .order_by(File.relative_path, other.id)
            .limit(_FOLDER_WAITS_LISTED)
        ).all()
    verdicts = {
        i: d.verdict
        for i, d in _active_decisions(session, [row.id for rows in found for row in rows]).items()
    }
    predecessors, successors = (
        [
            {
                "id": str(row.id),
                "type": row.type,
                "facet": row.facet,
                "status": row.status,
                "reason": row.reason,
                "changes": row.changes,
                "target_path": row.relative_path,
                "decision": verdicts.get(row.id),
                "applies": row.id in ready,
            }
            for row in rows
        ]
        for rows in found
    )
    return predecessors, successors


def competing_entries(
    session: Session, ids: Sequence[uuid.UUID], this: uuid.UUID, opposes: set[uuid.UUID]
) -> list[dict[str, Any]]:
    """The named proposals as they appear beside one they compete with."""
    actions = {a.id: a for a in session.scalars(select(Action).where(Action.id.in_(ids)))}
    files = _file_refs(
        session,
        {f for a in actions.values() for f in (a.target_file_id, a.counterpart_file_id)},
    )
    decisions = _active_decisions(session, list(ids))
    return [
        {
            "id": str(a.id),
            "is_this": a.id == this,
            "type": a.type,
            "facet": a.facet,
            "status": a.status,
            "changes": a.changes,
            "target_path": files[a.target_file_id].relative_path,
            "counterpart_path": files[a.counterpart_file_id].relative_path,
            "opposes": a.id in opposes,
            "decision": decision_body(decisions[a.id]) if a.id in decisions else None,
        }
        for a in (actions[i] for i in ids)
    ]


def _conflicts(
    session: Session, library_id: uuid.UUID, action_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Each conflict this proposal is in, naming every proposal that competes."""
    members = conflict_members(library_id)
    mine = select(members.c.key).where(members.c.action_id == action_id)
    rows = session.execute(
        select(members.c.kind, members.c.key, members.c.action_id, members.c.side)
        .where(members.c.key.in_(mine))
        .order_by(members.c.kind, members.c.key, members.c.action_id)
    ).all()
    found: dict[tuple[str, str], dict[uuid.UUID, str]] = {}
    for kind, key, member_id, side in rows:
        found.setdefault((kind, key), {})[member_id] = side
    return [
        {
            "kind": kind,
            "key": key,
            "message": CONFLICT_MEANING[ConflictKind(kind)],
            "competing": competing_entries(
                session,
                list(sides),
                action_id,
                {i for i, side in sides.items() if side != sides[action_id]},
            ),
        }
        for (kind, key), sides in found.items()
    ]


def _history(session: Session, action: Action) -> tuple[list[dict[str, Any]], list[Any]]:
    """This proposal's decisions, and the last few on others that asked the same thing."""

    def body(decision: ActionDecision) -> dict[str, Any]:
        return {
            **decision_body(decision),
            "revoked_at": _iso(decision.revoked_at),
            "revoke_reason": decision.revoke_reason,
        }

    newest = (ActionDecision.decided_at.desc(), ActionDecision.id)
    own = session.scalars(
        select(ActionDecision).where(ActionDecision.action_id == action.id).order_by(*newest)
    )
    previous = session.execute(
        select(ActionDecision, Action.changes, Action.status)
        .join(Action, Action.id == ActionDecision.action_id)
        .where(
            Action.library_id == action.library_id,
            Action.target_file_id == action.target_file_id,
            Action.type == action.type,
            Action.facet == action.facet,
            Action.id != action.id,
        )
        .order_by(*newest)
        .limit(5)
    )
    return [body(d) for d in own], [
        {**body(d), "action_id": str(d.action_id), "changes": changes, "status": state}
        for d, changes, state in previous
    ]


@planning_router.get("/actions/{action_id}")
def get_action(action_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = current_library(session)
    favour_hash_joins(session)
    action = session.get(Action, action_id)
    if (
        action is None
        or action.library_id != library.id
        or action.status == ActionStatus.DRAFT.value
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such proposal.")
    folders = projection.folder_waits(session, library.id)
    predecessors, successors = _related(session, library.id, action.id, folders)
    history, previous = _history(session, action)
    row = _rows(session, library.id, [action], folders)[0]
    # `_rows` leaves nested loops on, and the conflict listing reads every proposal.
    favour_hash_joins(session)
    return {
        **row,
        "parameters": action.parameters,
        "evidence": action.evidence | ({} if row["rule"] is None else {"rule": row["rule"]}),
        "predecessors": predecessors,
        "successors": successors,
        "conflicts": _conflicts(session, library.id, action.id),
        "decision_history": history,
        "previous_decisions": previous,
    }


# ---------------------------------------------------------------------------
# Rule sets
# ---------------------------------------------------------------------------


def _policy_history(session: Session, library_id: uuid.UUID, kind: PolicyKind) -> dict[str, Any]:
    versions = [
        {
            "id": str(row.id),
            "version": row.version,
            "rules": row.rules,
            "rules_hash": row.rules_hash,
            "source": row.source,
            "created_at": _iso(row.created_at),
        }
        for row in session.scalars(
            select(Policy)
            .where(Policy.library_id == library_id, Policy.kind == kind.value)
            .order_by(Policy.version.desc())
        )
    ]
    return {"kind": kind.value, "current": versions[0] if versions else None, "history": versions}


@planning_router.get("/policies")
def list_policies(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = current_library(session)
    return {"policies": [_policy_history(session, library.id, kind) for kind in PolicyKind]}


@planning_router.get("/policies/{kind}")
def get_policy(kind: str, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = current_library(session)
    if kind not in {k.value for k in PolicyKind}:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such rule set.")
    return _policy_history(session, library.id, PolicyKind(kind))
