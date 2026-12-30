"""Durable job queue.

Implements ``TECHNICAL_ARCHITECTURE.md`` §5: a PostgreSQL queue using short
transactions with ``SELECT ... FOR UPDATE SKIP LOCKED``, atomic claims that
assign a lease token and expiry, and completion that requires a matching token so
"stale workers cannot commit results".

**Lease fencing is the thing to understand here.** A worker can lose its lease
without knowing: the container is paused, the NAS is busy, the network stalls.
Meanwhile the lease expires, another worker retries the job and finishes it. If
the first worker then committed its own result, it would overwrite the retry's
and the job's history would be a lie. So every write a worker makes — checkpoint,
renewal, completion, failure — carries its lease token and is conditional on that
token still being the current one. A worker that lost its lease simply finds its
updates affect no rows, and stops.

Every mutation here keeps its transaction short and never spans the job's actual
work, which §5 forbids: "Never hold transaction locks during external requests or
audio analysis."
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from trackledger.logging import get_logger
from trackledger.persistence.models import (
    Job,
    JobEvent,
    JobEventKind,
    JobState,
    WorkerHeartbeat,
)

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

__all__ = [
    "ClaimedJob",
    "cancel",
    "checkpoint",
    "claim",
    "complete",
    "enqueue",
    "fail",
    "give_way",
    "interrupt",
    "others_waiting",
    "prune_heartbeats",
    "reap_expired_leases",
    "record_heartbeat",
    "retry_backoff_seconds",
]

_logger = get_logger(__name__)

#: Backoff ceiling between attempts. Bounded so a transient failure does not
#: push a retry hours into the future on a machine that is only briefly busy.
_MAX_BACKOFF_SECONDS = 300.0

#: Jitter spread, as a fraction of the computed delay. Prevents several workers
#: retrying in lockstep after a shared outage.
_JITTER_FRACTION = 0.25


def _interval(seconds: float) -> Any:
    """A PostgreSQL interval as a bound parameter, for adding to ``now()``.

    ``make_interval(secs => ?)`` rather than interpolating into an interval
    literal: these values come from configuration rather than user input, but
    building SQL by string formatting is a habit worth not having.
    """
    return text("make_interval(secs => :interval_seconds)").bindparams(
        interval_seconds=float(seconds)
    )


class ClaimedJob:
    """A job claimed by a worker, with the lease token that fences its writes.

    Deliberately a plain object rather than the ORM ``Job``: it is read outside
    the transaction that claimed it, and a detached ORM instance invites
    accidental lazy loads against a closed session.
    """

    __slots__ = ("attempts", "job_id", "kind", "lease_token", "max_attempts", "payload", "pool")

    def __init__(
        self,
        *,
        job_id: UUID,
        kind: str,
        pool: str,
        payload: dict[str, Any],
        lease_token: UUID,
        attempts: int,
        max_attempts: int,
    ) -> None:
        self.job_id = job_id
        self.kind = kind
        self.pool = pool
        self.payload = payload
        self.lease_token = lease_token
        self.attempts = attempts
        self.max_attempts = max_attempts

    def __repr__(self) -> str:
        return f"<ClaimedJob {self.job_id} kind={self.kind} attempt={self.attempts}>"


def retry_backoff_seconds(attempts: int) -> float:
    """Return the delay before the next attempt: exponential, with jitter.

    §5 asks for "exponential backoff with jitter". The jitter matters when a
    shared dependency fails and several jobs would otherwise all retry at the
    same instant.
    """
    base = min(2.0**attempts, _MAX_BACKOFF_SECONDS)
    return base * (1.0 + random.uniform(-_JITTER_FRACTION, _JITTER_FRACTION))  # noqa: S311


def _record_event(
    session: Session,
    job_id: UUID,
    event: JobEventKind,
    *,
    worker_id: UUID | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """Append a lifecycle event. Append-only: never updated or deleted."""
    session.add(JobEvent(job_id=job_id, event=event.value, worker_id=worker_id, detail=detail))


def enqueue(
    session: Session,
    *,
    kind: str,
    pool: str,
    payload: dict[str, Any] | None = None,
    priority: int = 0,
    max_attempts: int = 3,
    idempotency_key: str | None = None,
    not_before: datetime | None = None,
) -> Job:
    """Enqueue a job, or return the existing one with the same idempotency key.

    Returning the existing job rather than raising is what makes the key useful:
    a caller that retries a request gets the same job back instead of an error it
    has to interpret.
    """
    if idempotency_key is not None:
        existing = session.execute(
            select(Job).where(Job.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            _logger.debug(
                "job_enqueue_deduplicated",
                job_id=str(existing.id),
                idempotency_key=idempotency_key,
            )
            return existing

    job = Job(
        kind=kind,
        pool=pool,
        state=JobState.QUEUED.value,
        payload=payload if payload is not None else {},
        priority=priority,
        max_attempts=max_attempts,
        idempotency_key=idempotency_key,
    )
    if not_before is not None:
        job.not_before = not_before

    session.add(job)
    session.flush()
    _record_event(session, job.id, JobEventKind.ENQUEUED, detail={"kind": kind, "pool": pool})

    _logger.info("job_enqueued", job_id=str(job.id), kind=kind, pool=pool, priority=priority)
    return job


def claim(
    session: Session, *, pool: str, worker_id: UUID, lease_seconds: float
) -> ClaimedJob | None:
    """Atomically claim the next eligible job in ``pool``, or return ``None``.

    ``FOR UPDATE SKIP LOCKED`` is what makes several workers safe to run against
    one queue: each skips rows another has locked rather than blocking on them.

    Ordering is priority first, then ``not_before``, so a backed-off retry does
    not jump ahead of fresh work and a high-priority job is not stuck behind a
    long backlog.
    """
    row = session.execute(
        select(Job)
        .where(
            Job.pool == pool,
            Job.state == JobState.QUEUED.value,
            Job.not_before <= func.now(),
        )
        .order_by(Job.priority.desc(), Job.not_before, Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).scalar_one_or_none()

    if row is None:
        return None

    lease_token = uuid4()
    session.execute(
        update(Job)
        .where(Job.id == row.id)
        .values(
            state=JobState.RUNNING.value,
            lease_token=lease_token,
            lease_expires_at=func.now() + _interval(lease_seconds),
            claimed_by=worker_id,
            attempts=Job.attempts + 1,
            started_at=func.coalesce(Job.started_at, func.now()),
            updated_at=func.now(),
        )
    )
    session.flush()
    session.refresh(row)

    _record_event(
        session,
        row.id,
        JobEventKind.CLAIMED,
        worker_id=worker_id,
        detail={"attempt": row.attempts},
    )
    _logger.info(
        "job_claimed",
        job_id=str(row.id),
        kind=row.kind,
        pool=pool,
        attempt=row.attempts,
        worker_id=str(worker_id),
    )

    return ClaimedJob(
        job_id=row.id,
        kind=row.kind,
        pool=row.pool,
        payload=dict(row.payload),
        lease_token=lease_token,
        attempts=row.attempts,
        max_attempts=row.max_attempts,
    )


def _rowcount(result: Any) -> int:
    """Rows affected by a DML statement.

    ``Session.execute`` is typed as returning ``Result``, but a DML statement
    yields a ``CursorResult``, which is what carries ``rowcount``.
    """
    return int(result.rowcount or 0)


def _fenced_update(
    session: Session,
    job_id: UUID,
    token: UUID,
    values: dict[str, Any],
    *,
    states: tuple[JobState, ...] = (JobState.RUNNING,),
) -> bool:
    """Apply an update only while the caller still holds the current lease.

    The lease-token and ``state == running`` conditions together are the fence. A
    worker that lost its lease affects no rows and learns so from the return
    value, rather than overwriting whatever replaced it.

    ``values`` is an explicit mapping rather than keyword arguments, because a
    caller clearing ``lease_token`` would otherwise collide with this function's
    own parameter of that name — which it silently did until mypy caught it.
    """
    result = session.execute(
        update(Job)
        .where(
            Job.id == job_id,
            Job.lease_token == token,
            Job.state.in_([state.value for state in states]),
        )
        .values(updated_at=func.now(), **values)
    )
    return _rowcount(result) == 1


def renew_lease(session: Session, job: ClaimedJob, *, lease_seconds: float) -> bool:
    """Extend the lease on a running job. Returns whether the lease still held."""
    renewed = _fenced_update(
        session,
        job.job_id,
        job.lease_token,
        {"lease_expires_at": func.now() + _interval(lease_seconds)},
    )
    if not renewed:
        _logger.warning("job_lease_lost_on_renew", job_id=str(job.job_id))
    return renewed


#: Declared length of ``job.progress_stage``, read from the model rather than
#: repeated, so widening the column cannot leave a stale constant here.
_STAGE_LIMIT: Final = (
    Job.__table__.columns["progress_stage"].type.length  # type: ignore[attr-defined]
)


def _fit_stage(stage: str) -> str:
    """Truncate a progress line to what the column can hold.

    **A progress line must never be able to fail a job.** Release 0.3 found this
    the hard way: the analysis handler's line reads
    ``"fingerprint evidence · 45 of 45 · 89 computed · 43 not applicable"``,
    which is 62 characters on a 50-file fixture library and comfortably over 64
    once the counts reach six digits. The checkpoint raised ``DataError``,
    which is not an ``OSError``, so it escaped the handler and failed an
    analysis run that had done all its work correctly.

    Truncated here rather than in each handler, so no future handler can
    reintroduce it — the same reasoning ADR-0012 applies to tag text, and the
    same failure: a value that fits in development and overflows in production.
    """
    if _STAGE_LIMIT is None or len(stage) <= _STAGE_LIMIT:  # pragma: no cover - column is sized
        return stage
    # An ellipsis rather than a hard cut, so a reader can tell the line was
    # shortened instead of wondering why it stops mid-word.
    return stage[: _STAGE_LIMIT - 1].rstrip() + "…"


def checkpoint(
    session: Session,
    job: ClaimedJob,
    *,
    current: int | None = None,
    total: int | None = None,
    stage: str | None = None,
    lease_seconds: float | None = None,
) -> bool:
    """Record progress, renewing the lease at the same time.

    Combining the two is deliberate: a worker that is making progress is alive,
    so progress reporting and liveness should not be able to drift apart.
    Returns whether the lease still held.
    """
    values: dict[str, Any] = {}
    if current is not None:
        values["progress_current"] = current
    if total is not None:
        values["progress_total"] = total
    if stage is not None:
        values["progress_stage"] = _fit_stage(stage)
    if lease_seconds is not None:
        values["lease_expires_at"] = func.now() + _interval(lease_seconds)

    if not values:
        return True
    # A cancellation request does not take the lease away. Refusing the write
    # would reach the handler as a lost lease and record the job as failed.
    return _fenced_update(
        session,
        job.job_id,
        job.lease_token,
        values,
        states=(JobState.RUNNING, JobState.CANCEL_REQUESTED),
    )


def complete(
    session: Session, job: ClaimedJob, *, worker_id: UUID, result: dict[str, Any] | None = None
) -> bool:
    """Mark a job succeeded. Returns whether the lease still held.

    A ``False`` return means another worker already took this job over; the
    result must be discarded rather than committed.
    """
    succeeded = _fenced_update(
        session,
        job.job_id,
        job.lease_token,
        {
            "state": JobState.SUCCEEDED.value,
            "lease_token": None,
            "lease_expires_at": None,
            "finished_at": func.now(),
            "error": None,
        },
    )
    if succeeded:
        _record_event(
            session, job.job_id, JobEventKind.SUCCEEDED, worker_id=worker_id, detail=result
        )
        _logger.info("job_succeeded", job_id=str(job.job_id), kind=job.kind)
    else:
        _logger.warning(
            "job_completion_rejected_stale_lease",
            job_id=str(job.job_id),
            detail="lease expired and the job was taken over; result discarded",
        )
    return succeeded


def fail(
    session: Session, job: ClaimedJob, *, worker_id: UUID, error: str, retryable: bool = True
) -> bool:
    """Mark a job failed, scheduling a retry when attempts remain.

    ``error`` is stored as given, so callers must pass a sanitised summary —
    never a raw exception that might embed a connection string.
    """
    exhausted = job.attempts >= job.max_attempts
    if exhausted or not retryable:
        applied = _fenced_update(
            session,
            job.job_id,
            job.lease_token,
            {
                "state": JobState.FAILED.value,
                "lease_token": None,
                "lease_expires_at": None,
                "finished_at": func.now(),
                "error": error,
            },
        )
        if applied:
            _record_event(
                session,
                job.job_id,
                JobEventKind.FAILED,
                worker_id=worker_id,
                detail={"attempts": job.attempts, "retryable": retryable},
            )
            _logger.warning(
                "job_failed",
                job_id=str(job.job_id),
                kind=job.kind,
                attempts=job.attempts,
                error=error,
            )
        return applied

    delay = retry_backoff_seconds(job.attempts)
    applied = _fenced_update(
        session,
        job.job_id,
        job.lease_token,
        {
            "state": JobState.QUEUED.value,
            "lease_token": None,
            "lease_expires_at": None,
            "not_before": func.now() + _interval(delay),
            "error": error,
        },
    )
    if applied:
        _record_event(
            session,
            job.job_id,
            JobEventKind.RETRY_SCHEDULED,
            worker_id=worker_id,
            detail={"attempts": job.attempts, "delay_seconds": round(delay, 2)},
        )
        _logger.info(
            "job_retry_scheduled",
            job_id=str(job.job_id),
            attempts=job.attempts,
            delay_seconds=round(delay, 2),
        )
    return applied


def interrupt(session: Session, job: ClaimedJob, *, worker_id: UUID, error: str) -> bool:
    """Record that a worker shutdown stopped this job. Returns whether the lease held.

    A job allowed more than one attempt is safe to run again, so it goes back to
    the queue without spending one: any number of upgrades may interrupt it. A
    single-attempt job fails.
    """
    requeue = job.max_attempts > 1
    values: dict[str, Any] = {"lease_token": None, "lease_expires_at": None, "error": error}
    if requeue:
        values |= {
            "state": JobState.QUEUED.value,
            "claimed_by": None,
            "attempts": Job.attempts - 1,
            "not_before": func.now(),
        }
    else:
        values |= {"state": JobState.FAILED.value, "finished_at": func.now()}
    applied = _fenced_update(session, job.job_id, job.lease_token, values)
    if applied:
        _record_event(
            session,
            job.job_id,
            JobEventKind.RETRY_SCHEDULED if requeue else JobEventKind.FAILED,
            worker_id=worker_id,
            detail={"reason": "interrupted"},
        )
        _logger.info("job_interrupted", job_id=str(job.job_id), kind=job.kind, requeued=requeue)
    return applied


def others_waiting(session: Session, job: ClaimedJob) -> bool:
    """Whether a job of another kind is due in this job's pool.

    Not of its own kind: two such jobs would hand over to each other for ever.
    """
    return bool(
        session.scalar(
            select(
                select(Job.id)
                .where(
                    Job.pool == job.pool,
                    Job.kind != job.kind,
                    Job.state == JobState.QUEUED.value,
                    Job.not_before <= func.now(),
                )
                .exists()
            )
        )
    )


def give_way(session: Session, job: ClaimedJob, *, worker_id: UUID) -> bool:
    """Put a running job back in the queue so that waiting work runs first.

    No attempt is spent. Refused, returning ``False``, if the lease was lost or
    cancellation has been requested.
    """
    applied = _fenced_update(
        session,
        job.job_id,
        job.lease_token,
        {
            "state": JobState.QUEUED.value,
            "lease_token": None,
            "lease_expires_at": None,
            "claimed_by": None,
            "attempts": Job.attempts - 1,
            "not_before": func.now(),
            "progress_stage": "Waiting for other work",
        },
    )
    if applied:
        _record_event(
            session,
            job.job_id,
            JobEventKind.RETRY_SCHEDULED,
            worker_id=worker_id,
            detail={"reason": "gave_way"},
        )
        _logger.info("job_gave_way", job_id=str(job.job_id), kind=job.kind)
    return applied


def cancel(session: Session, job_id: UUID) -> str | None:
    """Request cancellation. Returns the resulting state, or ``None`` if absent.

    A queued job is cancelled outright — no worker is involved, so there is
    nothing to co-operate with. A running job moves to ``cancel_requested`` and
    its worker stops at the next safe boundary, per §5: execution is never
    interrupted mid-step.
    """
    job = session.execute(select(Job).where(Job.id == job_id)).scalar_one_or_none()
    if job is None:
        return None

    if job.state == JobState.QUEUED.value:
        session.execute(
            update(Job)
            .where(Job.id == job_id, Job.state == JobState.QUEUED.value)
            .values(
                state=JobState.CANCELLED.value,
                finished_at=func.now(),
                updated_at=func.now(),
                lease_token=None,
                lease_expires_at=None,
            )
        )
        _record_event(session, job_id, JobEventKind.CANCELLED)
        _logger.info("job_cancelled", job_id=str(job_id), was="queued")
        return JobState.CANCELLED.value

    if job.state == JobState.RUNNING.value:
        session.execute(
            update(Job)
            .where(Job.id == job_id, Job.state == JobState.RUNNING.value)
            .values(state=JobState.CANCEL_REQUESTED.value, updated_at=func.now())
        )
        _record_event(session, job_id, JobEventKind.CANCEL_REQUESTED)
        _logger.info("job_cancel_requested", job_id=str(job_id))
        return JobState.CANCEL_REQUESTED.value

    # Already terminal, or already cancel_requested. Nothing to do.
    return job.state


def is_cancel_requested(session: Session, job: ClaimedJob) -> bool:
    """Whether cancellation has been requested for a running job."""
    state = session.execute(select(Job.state).where(Job.id == job.job_id)).scalar_one_or_none()
    return state == JobState.CANCEL_REQUESTED.value


def mark_cancelled(session: Session, job: ClaimedJob, *, worker_id: UUID) -> bool:
    """Finalise a cancellation the worker has honoured at a safe boundary."""
    result = session.execute(
        update(Job)
        .where(
            Job.id == job.job_id,
            Job.lease_token == job.lease_token,
            Job.state == JobState.CANCEL_REQUESTED.value,
        )
        .values(
            state=JobState.CANCELLED.value,
            lease_token=None,
            lease_expires_at=None,
            finished_at=func.now(),
            updated_at=func.now(),
        )
    )
    applied = _rowcount(result) == 1
    if applied:
        _record_event(session, job.job_id, JobEventKind.CANCELLED, worker_id=worker_id)
        _logger.info("job_cancelled", job_id=str(job.job_id), was="running")
    return applied


def reap_expired_leases(session: Session) -> int:
    """Release jobs whose lease expired, returning how many were handled.

    A running job is requeued, or failed once its attempts are spent. One whose
    cancellation was requested is cancelled: the owner no longer wants it run.

    §5: "Expired analysis jobs are eligible for bounded retry." An expired lease
    means the worker died, stalled, or was paused long enough to be presumed
    dead. Its own writes are already fenced off by the token, so requeuing here
    cannot race with it committing a result.
    """
    expired = (
        session.execute(
            select(Job)
            .where(
                Job.state.in_([JobState.RUNNING.value, JobState.CANCEL_REQUESTED.value]),
                Job.lease_expires_at.is_not(None),
                Job.lease_expires_at < func.now(),
            )
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )

    for job in expired:
        _record_event(
            session,
            job.id,
            JobEventKind.LEASE_EXPIRED,
            detail={"attempts": job.attempts, "claimed_by": str(job.claimed_by)},
        )
        if job.state == JobState.CANCEL_REQUESTED.value:
            session.execute(
                update(Job)
                .where(Job.id == job.id)
                .values(
                    state=JobState.CANCELLED.value,
                    lease_token=None,
                    lease_expires_at=None,
                    finished_at=func.now(),
                    updated_at=func.now(),
                )
            )
            _record_event(
                session, job.id, JobEventKind.CANCELLED, detail={"reason": "lease_expired"}
            )
            _logger.info("job_cancelled_lease_expired", job_id=str(job.id))
            continue

        if job.attempts >= job.max_attempts:
            session.execute(
                update(Job)
                .where(Job.id == job.id)
                .values(
                    state=JobState.FAILED.value,
                    lease_token=None,
                    lease_expires_at=None,
                    finished_at=func.now(),
                    updated_at=func.now(),
                    error="Lease expired and no attempts remain.",
                )
            )
            _record_event(session, job.id, JobEventKind.FAILED, detail={"reason": "lease_expired"})
            _logger.warning("job_failed_lease_expired", job_id=str(job.id), attempts=job.attempts)
            continue

        delay = retry_backoff_seconds(job.attempts)
        session.execute(
            update(Job)
            .where(Job.id == job.id)
            .values(
                state=JobState.QUEUED.value,
                lease_token=None,
                lease_expires_at=None,
                claimed_by=None,
                not_before=func.now() + _interval(delay),
                updated_at=func.now(),
            )
        )
        _record_event(
            session,
            job.id,
            JobEventKind.RETRY_SCHEDULED,
            detail={"reason": "lease_expired", "delay_seconds": round(delay, 2)},
        )
        _logger.info("job_requeued_lease_expired", job_id=str(job.id), attempts=job.attempts)

    return len(expired)


def record_heartbeat(
    session: Session,
    *,
    worker_id: UUID,
    pool: str,
    hostname: str,
    pid: int,
    version: str,
    probes: dict[str, Any] | None = None,
) -> None:
    """Upsert this worker's heartbeat, stamped by the database clock.

    The database clock, not the worker's: comparing freshness across containers
    is meaningless if their clocks differ.
    """
    statement = pg_insert(WorkerHeartbeat).values(
        worker_id=worker_id,
        pool=pool,
        hostname=hostname,
        pid=pid,
        version=version,
        probes=probes,
    )
    session.execute(
        statement.on_conflict_do_update(
            index_elements=["worker_id"],
            set_={"last_seen_at": func.now(), "probes": statement.excluded.probes},
        )
    )


def prune_heartbeats(session: Session, *, older_than_seconds: float) -> int:
    """Delete heartbeat rows older than the given age, returning how many.

    Workers generate a fresh identifier per process, so a restarted container
    leaves its predecessor's row behind. Without pruning, the status page would
    accumulate dead workers indefinitely.
    """
    result = session.execute(
        delete(WorkerHeartbeat).where(
            WorkerHeartbeat.last_seen_at < func.now() - _interval(older_than_seconds)
        )
    )
    return _rowcount(result)
