"""Simulations, proposals and rule sets (release 0.4).

Everything here reads, apart from enqueueing and cancelling the simulation job.
Only published proposals are ever returned: a draft belongs to a run that has not
finished (ADR-0032). No size or storage figure is computed or returned.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from trackledger.analysis import reservations
from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.jobs import queue
from trackledger.logging import get_logger
from trackledger.persistence.analysis import (
    AnalysisRun,
    InheritanceSuggestion,
    PairDecision,
    ReviewDecision,
)
from trackledger.persistence.catalogue import File, FileState, ScanRun
from trackledger.persistence.library import resolve_library
from trackledger.persistence.models import Job, JobKind, JobState
from trackledger.persistence.planning import (
    Action,
    ActionBasis,
    ActionDependency,
    ActionPolicy,
    ActionStatus,
    ActionType,
    EvidenceClass,
    Policy,
    PolicyKind,
    SimulationRun,
    SimulationStatus,
)
from trackledger.planning.conflicts import (
    CONFLICT_MEANING,
    ConflictKind,
    conflict_counts,
    conflict_members,
)
from trackledger.planning.policies import current_policies

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.orm import Session

    from trackledger.persistence.catalogue import Library

__all__ = ["planning_router"]

_logger = get_logger(__name__)

planning_router = APIRouter(tags=["planning"])

MAX_PAGE_SIZE = 100

_PATH_PROPOSALS = {
    "produced": False,
    "reason": ("This release keeps every file where it is, so no rename or move is ever proposed."),
}

#: Why something was held back, in the words shown beside its count.
HELD_MEANING: dict[str, str] = {
    "evidence_out_of_date": "A copy is missing or has changed since it was analysed.",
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


def _library(session: Session) -> Library:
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
        "error": error,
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
                "conflicts",
            )
        },
        "held": [
            {
                "reason": reason,
                "message": HELD_MEANING.get(reason, reason),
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
    library = _library(session)
    held = reservations.blocking_operation(session, library.id)
    if held is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"A {held.kind} is already running on this library. Wait for it to "
                "finish, or cancel it on the Jobs page."
            ),
        )
    pending = session.scalar(
        select(Job.id)
        .where(
            Job.kind == JobKind.POLICY_SIMULATION.value,
            Job.state.not_in([s.value for s in JobState.terminal()]),
        )
        .limit(1)
    )
    if pending is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A simulation is already queued or running.",
        )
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
    library = _library(session)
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
    if run is None or run.library_id != _library(session).id:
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


def _rows(
    session: Session, library_id: uuid.UUID, actions: Sequence[Action]
) -> list[dict[str, Any]]:
    """List rows for a page of proposals, with a fixed number of queries."""
    ids = [a.id for a in actions]
    if not ids:
        return []
    files = _file_refs(
        session, {f for a in actions for f in (a.target_file_id, a.counterpart_file_id)}
    )
    members = conflict_members(library_id)
    conflicts: dict[uuid.UUID, int] = dict(
        session.execute(
            select(members.c.action_id, func.count())
            .where(members.c.action_id.in_(ids))
            .group_by(members.c.action_id)
        ).all()
    )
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
            "reasons": a.reasons,
            "target": ref(a.target_file_id, a.target_revision_id),
            "counterpart": ref(a.counterpart_file_id, a.counterpart_revision_id),
            "policies": policies.get(a.id, []),
            "conflict_count": conflicts.get(a.id, 0),
            "dependency_count": dependencies.get(a.id, 0),
            "source_changed": changed(a.target_file_id, a.target_revision_id)
            or changed(a.counterpart_file_id, a.counterpart_revision_id),
            "created_at": _iso(a.created_at),
            "status_changed_at": _iso(a.status_changed_at),
        }
        for a in actions
    ]


@planning_router.get("/actions")
def list_actions(
    session: SessionDep,
    _owner: OwnerDep,
    state: Annotated[str, Query(alias="status", pattern="^(proposed|stale)$")] = "proposed",
    action_type: Annotated[ActionType | None, Query(alias="type")] = None,
    facet: Annotated[str | None, Query(max_length=32)] = None,
    basis: ActionBasis | None = None,
    evidence_class: EvidenceClass | None = None,
    file_id: uuid.UUID | None = None,
    policy_id: uuid.UUID | None = None,
    has_conflict: bool | None = None,
    page: _Page = 1,
    page_size: _PageSize = 50,
    sort: Annotated[str, Query(max_length=32)] = "path",
    direction: _Direction = "asc",
) -> dict[str, Any]:
    """Published proposals. ``file_id`` matches either side of a proposal."""
    library = _library(session)
    ordering = _ordering(_ACTION_SORTS, sort, direction)
    where = [Action.library_id == library.id, Action.status == state]
    for column, value in (
        (Action.type, action_type),
        (Action.facet, facet),
        (Action.basis, basis),
        (Action.evidence_class, evidence_class),
    ):
        if value is not None:
            where.append(column == str(value))
    if file_id is not None:
        where.append(or_(Action.target_file_id == file_id, Action.counterpart_file_id == file_id))
    if policy_id is not None:
        where.append(
            Action.id.in_(select(ActionPolicy.action_id).where(ActionPolicy.policy_id == policy_id))
        )
    if has_conflict is not None:
        conflicted = select(conflict_members(library.id).c.action_id)
        where.append(Action.id.in_(conflicted) if has_conflict else Action.id.not_in(conflicted))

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


def _inputs_changed(session: Session, library_id: uuid.UUID, run: SimulationRun) -> list[str]:
    """What has moved since ``run`` started, so its proposals may be behind."""
    since = run.started_at
    changed = []

    def any_row(*conditions: Any) -> bool:
        return bool(session.scalar(select(select(1).where(*conditions).exists())))

    if any_row(
        ScanRun.library_id == library_id,
        ScanRun.finished_at > since,
        ScanRun.files_added + ScanRun.files_updated + ScanRun.files_missing + ScanRun.files_promoted
        > 0,
    ):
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
    ):
        changed.append("decisions")
    used = {kind: entry["policy_id"] for kind, entry in run.policies.items()}
    now = {kind.value: str(p.id) for kind, p in current_policies(session, library_id).items()}
    if used != now:
        changed.append("policy")
    return changed


@planning_router.get("/actions/summary")
def action_summary(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = _library(session)
    proposed = ActionStatus.PROPOSED.value
    by_status = dict(
        session.execute(
            select(Action.status, func.count())
            .where(Action.library_id == library.id)
            .group_by(Action.status)
        ).all()
    )
    by_type = dict(
        session.execute(
            select(Action.type, func.count())
            .where(Action.library_id == library.id, Action.status == proposed)
            .group_by(Action.type)
        ).all()
    )
    members = conflict_members(library.id)
    last = session.scalar(
        select(SimulationRun)
        .where(
            SimulationRun.library_id == library.id,
            SimulationRun.status == SimulationStatus.COMPLETED.value,
        )
        .order_by(SimulationRun.started_at.desc())
        .limit(1)
    )
    return {
        "by_type": {t.value: by_type.get(t.value, 0) for t in ActionType},
        "by_status": {
            s.value: by_status.get(s.value, 0) for s in (ActionStatus.PROPOSED, ActionStatus.STALE)
        },
        "conflicts": conflict_counts(session, library.id),
        "conflicting_proposals": session.scalar(
            select(func.count(func.distinct(members.c.action_id)))
        )
        or 0,
        "files_affected": session.scalar(
            select(func.count(func.distinct(Action.target_file_id))).where(
                Action.library_id == library.id, Action.status == proposed
            )
        )
        or 0,
        "last_run": None if last is None else _run_summary(session, last),
        "inputs_changed": [] if last is None else _inputs_changed(session, library.id, last),
        "path_proposals": _PATH_PROPOSALS,
    }


def _related(
    session: Session, library_id: uuid.UUID, action_id: uuid.UUID
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(predecessors, successors)``, each with its current status."""
    found = []
    for mine, theirs in (
        (ActionDependency.successor_id, ActionDependency.predecessor_id),
        (ActionDependency.predecessor_id, ActionDependency.successor_id),
    ):
        other = aliased(Action)
        found.append(
            [
                {
                    "id": str(row.id),
                    "type": row.type,
                    "facet": row.facet,
                    "status": row.status,
                    "reason": row.reason,
                    "changes": row.changes,
                    "target_path": row.relative_path,
                }
                for row in session.execute(
                    select(
                        other.id,
                        other.type,
                        other.facet,
                        other.status,
                        other.changes,
                        ActionDependency.reason,
                        File.relative_path,
                    )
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
            ]
        )
    return found[0], found[1]


def _conflicts(
    session: Session, library_id: uuid.UUID, action_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Each conflict this proposal is in, naming every proposal that competes."""
    members = conflict_members(library_id)
    mine = select(members.c.key).where(members.c.action_id == action_id)
    rows = session.execute(
        select(members.c.kind, members.c.key, members.c.action_id)
        .where(members.c.key.in_(mine))
        .order_by(members.c.kind, members.c.key, members.c.action_id)
    ).all()
    if not rows:
        return []
    actions = {
        a.id: a
        for a in session.scalars(select(Action).where(Action.id.in_([r.action_id for r in rows])))
    }
    files = _file_refs(
        session,
        {f for a in actions.values() for f in (a.target_file_id, a.counterpart_file_id)},
    )
    conflicts: dict[str, dict[str, Any]] = {}
    for kind, key, member_id in rows:
        action = actions[member_id]
        conflict = conflicts.setdefault(
            key,
            {
                "kind": kind,
                "key": key,
                "message": CONFLICT_MEANING[ConflictKind(kind)],
                "competing": [],
            },
        )
        conflict["competing"].append(
            {
                "id": str(action.id),
                "is_this": action.id == action_id,
                "type": action.type,
                "facet": action.facet,
                "status": action.status,
                "changes": action.changes,
                "target_path": files[action.target_file_id].relative_path,
                "counterpart_path": files[action.counterpart_file_id].relative_path,
            }
        )
    return list(conflicts.values())


@planning_router.get("/actions/{action_id}")
def get_action(action_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = _library(session)
    action = session.get(Action, action_id)
    if (
        action is None
        or action.library_id != library.id
        or action.status == ActionStatus.DRAFT.value
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such proposal.")
    predecessors, successors = _related(session, library.id, action.id)
    return {
        **_rows(session, library.id, [action])[0],
        "parameters": action.parameters,
        "evidence": action.evidence,
        "predecessors": predecessors,
        "successors": successors,
        "conflicts": _conflicts(session, library.id, action.id),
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
    library = _library(session)
    return {"policies": [_policy_history(session, library.id, kind) for kind in PolicyKind]}


@planning_router.get("/policies/{kind}")
def get_policy(kind: str, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = _library(session)
    if kind not in {k.value for k in PolicyKind}:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such rule set.")
    return _policy_history(session, library.id, PolicyKind(kind))
