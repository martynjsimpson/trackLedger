"""Admission of a library operation at request time: Start and Retry ask here first."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select

from trackledger.analysis import reservations
from trackledger.persistence.analysis import OperationKind
from trackledger.persistence.models import Job, JobKind, JobState

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session

__all__ = [
    "LIBRARY_OPERATIONS",
    "admission_lock",
    "busy_operations",
    "pending_job",
    "refuse_if_busy",
]

#: Job kinds that reserve a library when they run, and what the owner calls them.
LIBRARY_OPERATIONS: dict[str, str] = {
    JobKind.LIBRARY_SCAN.value: "A scan",
    JobKind.DUPLICATE_ANALYSIS.value: "A check for duplicates",
    JobKind.POLICY_SIMULATION.value: "A simulation",
    JobKind.MOVE_PLANNING.value: "Move planning",
}


_OPERATION_OF: dict[str, str] = {
    JobKind.LIBRARY_SCAN.value: OperationKind.SCAN.value,
    JobKind.DUPLICATE_ANALYSIS.value: OperationKind.ANALYSIS.value,
    JobKind.POLICY_SIMULATION.value: OperationKind.SIMULATION.value,
}


def pending_job(session: Session, library_id: UUID, kind: str, *conditions: Any) -> Job | None:
    """The job of ``kind`` that is queued or running with a worker still alive.

    A measuring job counts whatever its lease: it holds no reservation to tell a
    second one apart, and maintenance requeues or ends an expired one.
    """
    # A queued job holds no reservation yet. An expired lease does not count:
    # its worker is gone, and maintenance will release the job.
    if kind != JobKind.AUDIO_MEASUREMENT.value:
        alive = or_(Job.lease_expires_at.is_(None), Job.lease_expires_at >= func.now())
        conditions = (alive, *conditions)
    return session.scalar(
        select(Job)
        .where(
            Job.kind == kind,
            Job.payload["library_id"].as_string() == str(library_id),
            Job.state.not_in([state.value for state in JobState.terminal()]),
            *conditions,
        )
        .limit(1)
    )


def busy_operations(session: Session, library_id: UUID) -> frozenset[str]:
    """``scan``, ``analysis`` and ``simulation``: those queued or running now. Read-only."""
    busy = {name for kind, name in _OPERATION_OF.items() if pending_job(session, library_id, kind)}
    held = reservations.blocking_operation(session, library_id)
    if held is not None:
        busy.add(held.kind)
    return frozenset(busy)


def admission_lock(session: Session, library_id: UUID) -> None:
    """Serialise requests that queue work on a library, until the transaction ends."""
    # Advisory because the API role may not lock the library row. Its own key,
    # so queuing never waits on the keeper writes `lock_review` serialises.
    session.execute(
        select(
            func.pg_advisory_xact_lock(func.hashtextextended(f"library-operation:{library_id}", 0))
        )
    )


def refuse_if_busy(session: Session, library_id: UUID, kind: str) -> None:
    """Raise 409 unless a job of ``kind`` may be queued for ``library_id`` now.

    Takes a lock that lasts until the caller's transaction ends, so enqueue and
    commit in that same transaction: that is what stops two requests both seeing
    an idle library. Read-only on the reservation, which the API may not write
    (ADR-0019).
    """
    admission_lock(session, library_id)

    held = reservations.blocking_operation(session, library_id)
    if held is not None:
        name = "check for duplicates" if held.kind == "analysis" else held.kind
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"A {name} is already running on this library. Wait for it to "
                "finish, or cancel it on the Jobs page."
            ),
        )

    if pending_job(session, library_id, kind):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{LIBRARY_OPERATIONS[kind]} is already queued or running. Wait for it to "
                "finish, or cancel it on the Jobs page."
            ),
        )
