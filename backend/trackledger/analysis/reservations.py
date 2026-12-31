"""One operation per library, through an explicit reservation.

Before 0.3 the only thing preventing two scans was a count in the API:

    SELECT count(*) FROM scan_run WHERE status = 'running'

That is a check-then-act race — two requests can both read zero — and it says
nothing at all about analysis, which is the pairing that actually matters. A
scan replacing revisions underneath a running analysis is how evidence ends up
attributed to bytes that are no longer there.

So a reservation is a row, and a partial unique index on "unreleased rows for
this library" makes at most one of them exist. Two workers racing to start both
insert; one gets a unique-violation and knows it lost. The database decides,
which is the only participant that can.

**The job's lease is the fence.** A reservation does not expire on its own: a
worker that has been killed cannot release its own row. Instead the row carries
the owning job's lease expiry, and any later attempt reclaims a row whose lease
has passed or whose job has reached a terminal state. That reuses the fencing
the queue already provides rather than inventing a second, differently-wrong
liveness mechanism.
See [ADR-0019](../../../docs/adr/0019-one-library-operation-at-a-time.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from trackledger.logging import get_logger
from trackledger.persistence.analysis import (
    AnalysisRun,
    AnalysisStatus,
    LibraryOperation,
    OperationKind,
)
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import ScanRun, ScanStatus
from trackledger.persistence.models import Job, JobState
from trackledger.persistence.planning import SimulationRun, SimulationStatus

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session

__all__ = [
    "INTERRUPTED",
    "LibraryBusyError",
    "ReservationHeld",
    "acquire",
    "active_operation",
    "blocking_operation",
    "close_interrupted_runs",
    "close_job_runs",
    "reclaim_stale",
    "release",
    "renew",
]

_logger = get_logger(__name__)

INTERRUPTED = "Interrupted: the worker stopped before this finished."


class LibraryBusyError(Exception):
    """Another operation already holds this library.

    Carries the holder so the message an operator sees names what to wait for
    or cancel, rather than "the library is busy".
    """

    def __init__(self, kind: str, job_id: UUID | None) -> None:
        self.kind = kind
        self.job_id = job_id
        detail = f" (job {job_id})" if job_id else ""
        name = "check for duplicates" if kind == "analysis" else kind
        super().__init__(
            f"a {name} is already running on this library{detail}. "
            "Wait for it to finish, or cancel it first."
        )


@dataclass(frozen=True, slots=True)
class ReservationHeld:
    """A reservation this process holds."""

    id: UUID
    library_id: UUID
    kind: OperationKind


def reclaim_stale(session: Session) -> int:
    """Release reservations whose owner is demonstrably gone.

    Two independent signals, because each catches a case the other misses:

    - **The job reached a terminal state.** The usual path: a job that
      succeeded, failed or was cancelled without releasing its row, because the
      container was killed between the two.
    - **The lease expired.** For a worker that vanished while its job still
      reads as running. This is the same expiry the queue uses to decide a job
      is abandoned, so the two cannot disagree about who is alive.
    - **Neither a job nor a lease.** A leftover that nothing can vouch for.

    A row with **no job but a live lease** is deliberately *not* stale: that is
    an operation running outside the queue — the engine driven directly, as
    tests and one-off maintenance do — and it is renewing its lease, which is
    the only evidence of liveness a jobless holder can offer. An earlier
    version treated every jobless row as stale, which meant two direct runs
    could reclaim each other's reservation and proceed over the same library at
    the same time.

    Called before every acquisition rather than on a timer. A stale reservation
    only matters when somebody wants the library, and at that moment the cost
    of checking is one statement.
    """
    terminal = select(Job.id).where(Job.state.in_([state.value for state in JobState.terminal()]))
    result = session.execute(
        update(LibraryOperation)
        .where(
            LibraryOperation.released_at.is_(None),
            or_(
                LibraryOperation.job_id.in_(terminal),
                LibraryOperation.lease_expires_at < func.now(),
                and_(
                    LibraryOperation.job_id.is_(None),
                    LibraryOperation.lease_expires_at.is_(None),
                ),
            ),
        )
        .values(released_at=func.now(), release_reason="reclaimed_stale")
    )
    reclaimed = int(getattr(result, "rowcount", 0) or 0)
    if reclaimed:
        _logger.info(
            "library_reservations_reclaimed",
            count=reclaimed,
            detail="their owning jobs are finished or their leases expired",
        )
    return reclaimed


def close_interrupted_runs(session: Session, *, library_id: UUID | None = None) -> int:
    """Mark as failed the run records that no worker is left to finish.

    With ``library_id``, the caller must have just taken that library's
    reservation: every other run still ``running`` there is then dead. Without
    it, only runs whose job has stopped being worked on are closed, so reap
    expired leases first. A jobless run is left for the first form, because
    nothing here can tell whether it is alive.
    """
    held = select(Job.id).where(
        Job.state.in_([JobState.RUNNING.value, JobState.CANCEL_REQUESTED.value])
    )
    closed = 0
    for model, running, failed in (
        (ScanRun, ScanStatus.RUNNING, ScanStatus.FAILED),
        (AnalysisRun, AnalysisStatus.RUNNING, AnalysisStatus.FAILED),
        (SimulationRun, SimulationStatus.RUNNING, SimulationStatus.FAILED),
    ):
        abandoned = (
            and_(model.job_id.is_not(None), model.job_id.not_in(held))
            if library_id is None
            else model.library_id == library_id
        )
        result = session.execute(
            update(model)
            .where(model.status == running.value, abandoned)
            .values(status=failed.value, error=INTERRUPTED, finished_at=func.now())
        )
        closed += int(getattr(result, "rowcount", 0) or 0)
    if closed:
        _logger.warning("interrupted_runs_closed", count=closed)
    return closed


def close_job_runs(session: Session, job_id: UUID) -> None:
    """Mark as interrupted the runs of a job that a worker shutdown stopped.

    The handler has by then recorded them as cancelled, or left them running.
    """
    for model, unfinished, failed in (
        (ScanRun, (ScanStatus.RUNNING, ScanStatus.CANCELLED), ScanStatus.FAILED),
        (AnalysisRun, (AnalysisStatus.RUNNING, AnalysisStatus.CANCELLED), AnalysisStatus.FAILED),
        (
            SimulationRun,
            (SimulationStatus.RUNNING, SimulationStatus.CANCELLED),
            SimulationStatus.FAILED,
        ),
    ):
        session.execute(
            update(model)
            .where(model.job_id == job_id, model.status.in_([s.value for s in unfinished]))
            .values(status=failed.value, error=INTERRUPTED, finished_at=func.now())
        )


def active_operation(session: Session, library_id: UUID) -> LibraryOperation | None:
    """The reservation currently held on ``library_id``, if any.

    Does **not** reclaim first. Callers that are about to act call
    :func:`acquire`, which does; callers that are only reporting want to know
    what the row says now.
    """
    return session.execute(
        select(LibraryOperation).where(
            LibraryOperation.library_id == library_id,
            LibraryOperation.released_at.is_(None),
        )
    ).scalar_one_or_none()


def blocking_operation(session: Session, library_id: UUID) -> LibraryOperation | None:
    """The reservation that would genuinely block a new operation, **read-only**.

    Separate from :func:`acquire`'s reclaim-then-insert because the API cannot
    write here. The API role may read every table and write only the owner's
    own decisions and the job queue; `library_operation` is operational state a
    worker owns, and an endpoint that could release it could release a live one.

    So the API evaluates staleness instead of repairing it: a reservation whose
    lease has expired, or whose job has finished, is reported as not blocking,
    and the worker reclaims the row for real when it next acquires. The owner
    gets an accurate answer and the API stays read-only on this table.
    """
    operation = active_operation(session, library_id)
    if operation is None:
        return None

    if operation.job_id is None and operation.lease_expires_at is None:
        return None
    if operation.lease_expires_at is not None:
        expired = session.execute(select(operation.lease_expires_at < func.now())).scalar_one()
        if expired:
            return None

    if operation.job_id is None:
        # No job, but a lease that has not expired: an operation running
        # outside the queue and renewing it. Blocking, and it has to be — a
        # jobless row has no job state to look up, so falling through to the
        # query below would read "no such job" as "nothing is running".
        return operation

    state = session.execute(
        select(Job.state).where(Job.id == operation.job_id)
    ).scalar_one_or_none()
    if state is None or state in {member.value for member in JobState.terminal()}:
        return None
    return operation


def acquire(
    session: Session,
    library_id: UUID,
    kind: OperationKind,
    *,
    job_id: UUID | None = None,
    holder: str | None = None,
    lease_seconds: float | None = None,
) -> ReservationHeld:
    """Take the reservation on ``library_id``, or raise :class:`LibraryBusyError`.

    Reclaims stale reservations first, then inserts. The insert is what makes
    this safe: the partial unique index rejects a second unreleased row, so a
    loser finds out from the database rather than from a check it made a moment
    earlier.
    """
    reclaim_stale(session)

    existing = active_operation(session, library_id)
    if existing is not None:
        raise LibraryBusyError(existing.kind, existing.job_id)

    operation = LibraryOperation(
        library_id=library_id,
        kind=kind.value,
        job_id=job_id,
        holder=holder,
    )
    if lease_seconds is not None:
        operation.lease_expires_at = utc_now() + timedelta(seconds=lease_seconds)

    try:
        # A savepoint, so a rejected insert rolls back only itself. Callers run
        # this inside a transaction they own (``session.begin()``); a plain
        # ``session.rollback()`` would end that transaction and leave the
        # follow-up query below unable to run. The ``add`` is inside the
        # savepoint on purpose: ``begin_nested()`` flushes whatever is already
        # pending before it opens, so adding first would send the insert
        # outside the savepoint and fail there.
        with session.begin_nested():
            session.add(operation)
            session.flush()
    except IntegrityError as exc:
        # Lost the race: the partial unique index rejected the insert. The
        # savepoint has rolled back, so the caller's transaction is still usable.
        # The other party's row is what the database now holds, so report that
        # rather than this attempt.
        # The savepoint rollback returns ``operation`` to transient (verified),
        # so it is no longer in the session and cannot be re-flushed later.
        holder_row = active_operation(session, library_id)
        if holder_row is not None:
            raise LibraryBusyError(holder_row.kind, holder_row.job_id) from exc
        # The winner released between the violation and the query.
        raise LibraryBusyError(kind.value, job_id) from exc

    # A retried job makes a new run record, so its predecessor's would otherwise
    # read as running beside it. Callers add their own record after this.
    close_interrupted_runs(session, library_id=library_id)

    _logger.info(
        "library_reserved",
        library_id=str(library_id),
        kind=kind.value,
        job_id=str(job_id) if job_id else None,
    )
    return ReservationHeld(id=operation.id, library_id=library_id, kind=kind)


def renew(session: Session, reservation: ReservationHeld, *, lease_seconds: float) -> bool:
    """Push the reservation's lease forward.

    Called from the job's checkpoint, alongside the job lease it mirrors, so a
    long analysis run does not have its reservation reclaimed out from under it.
    Returns whether the row was still held — ``False`` means it was reclaimed
    and this process should stop.
    """
    result = session.execute(
        update(LibraryOperation)
        .where(LibraryOperation.id == reservation.id, LibraryOperation.released_at.is_(None))
        .values(lease_expires_at=utc_now() + timedelta(seconds=lease_seconds))
    )
    return int(getattr(result, "rowcount", 0) or 0) == 1


def release(session: Session, reservation: ReservationHeld, *, reason: str = "released") -> bool:
    """Give the reservation up. Idempotent."""
    result = session.execute(
        update(LibraryOperation)
        .where(LibraryOperation.id == reservation.id, LibraryOperation.released_at.is_(None))
        .values(released_at=func.now(), release_reason=reason)
    )
    released = int(getattr(result, "rowcount", 0) or 0) == 1
    if released:
        _logger.info(
            "library_released",
            library_id=str(reservation.library_id),
            kind=reservation.kind.value,
            reason=reason,
        )
    return released
