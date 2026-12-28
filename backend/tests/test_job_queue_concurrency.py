"""The queue under contention, loss and shutdown.

The queue's correctness claims are concurrency claims (TECHNICAL_ARCHITECTURE §5),
and concurrency bugs do not show up in single-threaded tests. Lease fencing in
particular fails *silently*: a stale worker committing a result corrupts job
history rather than raising. ``test_jobs_integration`` proves the mechanism one
step at a time; this file proves the properties that only exist between two
parties:

* two workers never take the same job, under real contention and in a
  deterministic hold-the-lock arrangement;
* a worker that dies is replaced, the replacement finishes, and the dead worker
  cannot overwrite the replacement if it comes back;
* a job that is making progress is not reaped, and one that is not, is;
* a retry waits out its backoff;
* the history of a retry cycle is complete and in order;
* the claim query uses the index built for it;
* cancellation and SIGTERM stop a running job at an item boundary, not in the
  middle of one.

All against the disposable PostgreSQL: ``SKIP LOCKED`` and partial indexes have no
stand-in.
"""

from __future__ import annotations

import signal
import threading
import time
from collections import Counter
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session, sessionmaker

from trackledger.analysis import reservations
from trackledger.jobs import queue
from trackledger.jobs.worker import Worker
from trackledger.persistence.analysis import AnalysisRun, OperationKind
from trackledger.persistence.catalogue import Library, ScanRun
from trackledger.persistence.models import Job, JobEvent, JobState, WorkerHeartbeat
from trackledger.persistence.planning import SimulationRun

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

pytestmark = pytest.mark.integration

POOL = "analysis"


@pytest.fixture
def factory(migrated_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=migrated_engine, expire_on_commit=False)


def _enqueue(factory: sessionmaker[Session], count: int = 1, **kwargs: Any) -> list[UUID]:
    with factory() as session, session.begin():
        return [
            queue.enqueue(session, kind="synthetic_noop", pool=POOL, **kwargs).id
            for _ in range(count)
        ]


def _claim(
    factory: sessionmaker[Session], worker_id: UUID | None = None
) -> queue.ClaimedJob | None:
    with factory() as session, session.begin():
        return queue.claim(session, pool=POOL, worker_id=worker_id or uuid4(), lease_seconds=60)


def _expire_lease(factory: sessionmaker[Session], job_id: UUID) -> None:
    with factory() as session, session.begin():
        session.execute(
            text("UPDATE job SET lease_expires_at = now() - interval '1 minute' WHERE id = :id"),
            {"id": job_id},
        )


def _make_claimable_now(factory: sessionmaker[Session], job_id: UUID) -> None:
    """Skip a retry's backoff, which would otherwise be seconds of real waiting."""
    with factory() as session, session.begin():
        session.execute(
            text("UPDATE job SET not_before = now() - interval '1 second' WHERE id = :id"),
            {"id": job_id},
        )


def _row(factory: sessionmaker[Session], job_id: UUID) -> Job:
    with factory() as session:
        return session.execute(select(Job).where(Job.id == job_id)).scalar_one()


def _events(factory: sessionmaker[Session], job_id: UUID) -> list[JobEvent]:
    with factory() as session:
        return list(
            session.execute(
                select(JobEvent).where(JobEvent.job_id == job_id).order_by(JobEvent.id)
            ).scalars()
        )


# ---------------------------------------------------------------------------
# Two workers, one job
# ---------------------------------------------------------------------------


class TestNoDoubleClaim:
    def test_a_locked_job_is_skipped_not_waited_for(self, factory: sessionmaker[Session]) -> None:
        """Worker A holds the row mid-claim; worker B must get nothing, immediately.

        Without ``SKIP LOCKED`` B would block until A finished and then, when A
        committed, find the job already running: slower, and one missed
        interleaving away from handing both workers the same job.
        """
        (job_id,) = _enqueue(factory)

        holder = factory()
        holder.begin()
        first = queue.claim(holder, pool=POOL, worker_id=uuid4(), lease_seconds=60)
        assert first is not None
        assert first.job_id == job_id
        try:
            started = time.monotonic()
            assert _claim(factory) is None
            assert time.monotonic() - started < 5.0, "the second claim waited on the first"
        finally:
            holder.rollback()
            holder.close()

        # A rolled back, so the job is claimable again, and by exactly one worker.
        assert _row(factory, job_id).state == JobState.QUEUED.value
        assert _claim(factory) is not None
        assert _claim(factory) is None

    def test_two_open_claims_take_different_jobs(self, factory: sessionmaker[Session]) -> None:
        first_id, second_id = _enqueue(factory, 2)

        a, b = factory(), factory()
        a.begin()
        b.begin()
        try:
            claimed_a = queue.claim(a, pool=POOL, worker_id=uuid4(), lease_seconds=60)
            claimed_b = queue.claim(b, pool=POOL, worker_id=uuid4(), lease_seconds=60)
            assert claimed_a is not None
            assert claimed_b is not None
            assert {claimed_a.job_id, claimed_b.job_id} == {first_id, second_id}
            a.commit()
            b.commit()
        finally:
            a.close()
            b.close()

    def test_racing_workers_claim_every_job_exactly_once(
        self, factory: sessionmaker[Session]
    ) -> None:
        job_ids = set(_enqueue(factory, 60))
        claims: list[tuple[int, UUID]] = []
        guard = threading.Lock()
        start = threading.Barrier(5)
        errors: list[BaseException] = []

        def worker(index: int) -> None:
            try:
                start.wait(timeout=10)
                worker_id = uuid4()
                while True:
                    claimed = _claim(factory, worker_id)
                    if claimed is None:
                        return
                    with guard:
                        claims.append((index, claimed.job_id))
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert not errors, errors

        claimed_ids = [job_id for _worker, job_id in claims]
        duplicates = [job for job, count in Counter(claimed_ids).items() if count > 1]
        assert not duplicates, f"claimed more than once: {duplicates}"
        assert set(claimed_ids) == job_ids
        # It was a race, not one worker doing everything while the rest watched.
        assert len({worker for worker, _job in claims}) > 1

        with factory() as session:
            attempts = {row.id: row.attempts for row in session.execute(select(Job)).scalars()}
            claimed_events = Counter(
                row.job_id
                for row in session.execute(
                    select(JobEvent).where(JobEvent.event == "claimed")
                ).scalars()
            )
        assert set(attempts.values()) == {1}
        assert set(claimed_events.values()) == {1}


# ---------------------------------------------------------------------------
# A worker that dies, and one that comes back
# ---------------------------------------------------------------------------


class TestLostWorker:
    def test_a_killed_workers_job_is_retried_and_completes_elsewhere(
        self, factory: sessionmaker[Session]
    ) -> None:
        (job_id,) = _enqueue(factory)
        dead, survivor = uuid4(), uuid4()

        # The first worker claims it and is then killed: it never reports again.
        assert _claim(factory, dead) is not None
        _expire_lease(factory, job_id)

        with factory() as session, session.begin():
            assert queue.reap_expired_leases(session) == 1
        requeued = _row(factory, job_id)
        assert requeued.state == JobState.QUEUED.value
        assert requeued.lease_token is None
        assert requeued.claimed_by is None

        # Backoff first: not claimable the instant it is reaped.
        assert _claim(factory, survivor) is None
        _make_claimable_now(factory, job_id)

        retry = _claim(factory, survivor)
        assert retry is not None
        assert retry.job_id == job_id
        assert retry.attempts == 2

        with factory() as session, session.begin():
            assert queue.complete(session, retry, worker_id=survivor) is True

        final = _row(factory, job_id)
        assert final.state == JobState.SUCCEEDED.value
        assert final.lease_token is None

    def test_a_worker_that_lost_its_lease_cannot_overwrite_the_retry(
        self, factory: sessionmaker[Session]
    ) -> None:
        """The failure that corrupts history silently: the old worker wakes up."""
        (job_id,) = _enqueue(factory)
        old_worker, new_worker = uuid4(), uuid4()

        stale = _claim(factory, old_worker)
        assert stale is not None
        _expire_lease(factory, job_id)
        with factory() as session, session.begin():
            queue.reap_expired_leases(session)
        _make_claimable_now(factory, job_id)
        current = _claim(factory, new_worker)
        assert current is not None
        assert current.lease_token != stale.lease_token

        # The old worker resumes and tries everything it might try.
        with factory() as session, session.begin():
            assert queue.checkpoint(session, stale, current=99, total=100, stage="stale") is False
        with factory() as session, session.begin():
            assert queue.renew_lease(session, stale, lease_seconds=3600) is False
        with factory() as session, session.begin():
            assert queue.complete(session, stale, worker_id=old_worker, result={"x": 1}) is False
        with factory() as session, session.begin():
            assert queue.fail(session, stale, worker_id=old_worker, error="stale") is False

        mid = _row(factory, job_id)
        assert mid.state == JobState.RUNNING.value
        assert mid.lease_token == current.lease_token
        assert mid.claimed_by == new_worker
        assert mid.progress_current != 99
        assert mid.error is None

        # The replacement is unaffected and finishes normally.
        with factory() as session, session.begin():
            assert queue.complete(session, current, worker_id=new_worker) is True

        history = _events(factory, job_id)
        succeeded = [event for event in history if event.event == "succeeded"]
        assert [event.worker_id for event in succeeded] == [new_worker]
        assert "failed" not in [event.event for event in history]

    def test_a_stale_completion_after_the_job_finished_is_still_rejected(
        self, factory: sessionmaker[Session]
    ) -> None:
        (job_id,) = _enqueue(factory)
        stale = _claim(factory)
        assert stale is not None
        _expire_lease(factory, job_id)
        with factory() as session, session.begin():
            queue.reap_expired_leases(session)
        _make_claimable_now(factory, job_id)
        current = _claim(factory)
        assert current is not None
        with factory() as session, session.begin():
            assert queue.complete(session, current, worker_id=uuid4()) is True

        with factory() as session, session.begin():
            assert queue.complete(session, stale, worker_id=uuid4(), result={"late": True}) is False
        assert [e.event for e in _events(factory, job_id)].count("succeeded") == 1


class TestLeaseRenewal:
    def test_a_renewed_lease_keeps_a_long_job_from_being_reaped(
        self, factory: sessionmaker[Session]
    ) -> None:
        (renewed_id, neglected_id) = _enqueue(factory, 2)
        renewed = _claim(factory)
        neglected = _claim(factory)
        assert renewed is not None
        assert neglected is not None
        assert {renewed.job_id, neglected.job_id} == {renewed_id, neglected_id}

        with factory() as session, session.begin():
            # Both are about to run out.
            session.execute(
                text("UPDATE job SET lease_expires_at = now() + interval '200 milliseconds'")
            )
        with factory() as session, session.begin():
            assert queue.renew_lease(session, renewed, lease_seconds=60) is True
        time.sleep(0.4)

        with factory() as session, session.begin():
            assert queue.reap_expired_leases(session) == 1
        assert _row(factory, renewed.job_id).state == JobState.RUNNING.value
        assert _row(factory, neglected.job_id).state == JobState.QUEUED.value

    def test_a_checkpoint_renews_the_lease_as_well(self, factory: sessionmaker[Session]) -> None:
        """Progress and liveness must not be able to drift apart."""
        (job_id,) = _enqueue(factory)
        claimed = _claim(factory)
        assert claimed is not None
        with factory() as session, session.begin():
            session.execute(
                text("UPDATE job SET lease_expires_at = now() + interval '200 milliseconds'")
            )
        with factory() as session, session.begin():
            assert queue.checkpoint(session, claimed, current=1, total=2, lease_seconds=60) is True
        time.sleep(0.4)
        with factory() as session, session.begin():
            assert queue.reap_expired_leases(session) == 0
        assert _row(factory, job_id).state == JobState.RUNNING.value


# ---------------------------------------------------------------------------
# Backoff, and the history it leaves
# ---------------------------------------------------------------------------


class TestRetryScheduling:
    def test_a_retry_is_not_claimable_until_its_backoff_has_passed(
        self, factory: sessionmaker[Session]
    ) -> None:
        (job_id,) = _enqueue(factory)
        claimed = _claim(factory)
        assert claimed is not None
        with factory() as session, session.begin():
            assert queue.fail(session, claimed, worker_id=uuid4(), error="transient") is True

        scheduled = _row(factory, job_id)
        assert scheduled.state == JobState.QUEUED.value
        assert scheduled.not_before > _now(factory)
        assert _claim(factory) is None

        _make_claimable_now(factory, job_id)
        assert _claim(factory) is not None

    def test_a_job_enqueued_for_later_waits(self, factory: sessionmaker[Session]) -> None:
        with factory() as session, session.begin():
            future = session.execute(text("SELECT now() + interval '1 hour'")).scalar_one()
        (job_id,) = _enqueue(factory, not_before=future)
        assert _claim(factory) is None
        _make_claimable_now(factory, job_id)
        assert _claim(factory) is not None

    def test_a_backed_off_retry_does_not_jump_ahead_of_fresh_work(
        self, factory: sessionmaker[Session]
    ) -> None:
        (old_id,) = _enqueue(factory)
        claimed = _claim(factory)
        assert claimed is not None
        with factory() as session, session.begin():
            queue.fail(session, claimed, worker_id=uuid4(), error="transient")
        (fresh_id,) = _enqueue(factory)
        # The retry's backoff has passed, but it is still later than the fresh job.
        with factory() as session, session.begin():
            session.execute(
                text("UPDATE job SET not_before = now() + interval '1 millisecond' WHERE id = :id"),
                {"id": old_id},
            )
        time.sleep(0.05)

        first = _claim(factory)
        second = _claim(factory)
        assert first is not None
        assert second is not None
        assert (first.job_id, second.job_id) == (fresh_id, old_id)

    def test_the_history_of_a_retry_cycle_is_complete_and_ordered(
        self, factory: sessionmaker[Session]
    ) -> None:
        (job_id,) = _enqueue(factory, max_attempts=3)
        worker = uuid4()

        for _attempt in range(2):
            claimed = _claim(factory, worker)
            assert claimed is not None
            with factory() as session, session.begin():
                queue.fail(session, claimed, worker_id=worker, error="transient")
            _make_claimable_now(factory, job_id)
        last = _claim(factory, worker)
        assert last is not None
        with factory() as session, session.begin():
            queue.complete(session, last, worker_id=worker)

        history = _events(factory, job_id)
        assert [e.event for e in history] == [
            "enqueued",
            "claimed",
            "retry_scheduled",
            "claimed",
            "retry_scheduled",
            "claimed",
            "succeeded",
        ]
        assert [(e.detail or {})["attempt"] for e in history if e.event == "claimed"] == [1, 2, 3]
        stamps = [e.created_at for e in history]
        assert stamps == sorted(stamps)
        assert [e.id for e in history] == sorted(e.id for e in history)

    def test_the_history_of_an_exhausted_job_ends_in_failure(
        self, factory: sessionmaker[Session]
    ) -> None:
        (job_id,) = _enqueue(factory, max_attempts=2)
        worker = uuid4()
        for _attempt in range(2):
            claimed = _claim(factory, worker)
            assert claimed is not None
            with factory() as session, session.begin():
                queue.fail(session, claimed, worker_id=worker, error="always")
            _make_claimable_now(factory, job_id)

        assert [e.event for e in _events(factory, job_id)] == [
            "enqueued",
            "claimed",
            "retry_scheduled",
            "claimed",
            "failed",
        ]
        final = _row(factory, job_id)
        assert final.state == JobState.FAILED.value
        assert final.error == "always"
        assert _claim(factory) is None

    def test_a_lease_expiry_appears_in_the_history_before_its_retry(
        self, factory: sessionmaker[Session]
    ) -> None:
        (job_id,) = _enqueue(factory)
        assert _claim(factory) is not None
        _expire_lease(factory, job_id)
        with factory() as session, session.begin():
            queue.reap_expired_leases(session)
        assert [e.event for e in _events(factory, job_id)] == [
            "enqueued",
            "claimed",
            "lease_expired",
            "retry_scheduled",
        ]


def _now(factory: sessionmaker[Session]) -> Any:
    with factory() as session:
        return session.execute(text("SELECT now()")).scalar_one()


# ---------------------------------------------------------------------------
# The claim query uses its index
# ---------------------------------------------------------------------------


class TestClaimQueryPlan:
    def test_the_claim_query_is_served_by_the_claimable_index(
        self, migrated_engine: Engine, factory: sessionmaker[Session]
    ) -> None:
        """The hot path. A table scan here is invisible at fifty jobs and not at fifty thousand.

        The statement is captured from a real ``claim`` call rather than rewritten
        here, so editing the query's shape is what this notices. History is bulky
        and almost all of it finished, which is what makes the partial index worth
        having and the planner willing to use it.
        """
        with factory() as session, session.begin():
            session.execute(
                text(
                    """
                    INSERT INTO job (id, kind, pool, state, payload, priority, attempts,
                                     max_attempts, not_before)
                    SELECT gen_random_uuid(), 'synthetic_noop',
                           (ARRAY['analysis','metadata','media'])[1 + (g % 3)],
                           CASE WHEN g % 200 = 0 THEN 'queued' ELSE 'succeeded' END,
                           '{}'::jsonb, g % 5, 0, 3, now() - interval '1 minute'
                    FROM generate_series(1, 6000) AS g
                    """
                )
            )
        with migrated_engine.begin() as connection:
            connection.execute(text("ANALYZE job"))

        captured: list[tuple[str, Any]] = []

        def capture(_conn: Any, _cursor: Any, statement: str, parameters: Any, *_rest: Any) -> None:
            if "FOR UPDATE SKIP LOCKED" in statement:
                captured.append((statement, parameters))

        event.listen(migrated_engine, "before_cursor_execute", capture)
        try:
            assert _claim(factory) is not None
        finally:
            event.remove(migrated_engine, "before_cursor_execute", capture)
        assert captured, "the claim query was not seen"
        statement, parameters = captured[0]

        with migrated_engine.connect() as connection:
            plan = "\n".join(
                row[0]
                for row in connection.exec_driver_sql(
                    "EXPLAIN " + statement.replace(" FOR UPDATE SKIP LOCKED", ""), parameters
                )
            )
        assert "ix_job_claimable" in plan, plan
        assert "Seq Scan on job" not in plan, plan


# ---------------------------------------------------------------------------
# Running workers: cancellation and SIGTERM stop at a boundary
# ---------------------------------------------------------------------------


def _library(factory: sessionmaker[Session]) -> UUID:
    with factory() as session, session.begin():
        library = Library(name="Runs", root_path="/nowhere")
        session.add(library)
        session.flush()
        return library.id


def _add_runs(factory: sessionmaker[Session], library_id: UUID, job_id: UUID) -> list[Any]:
    """One record of each kind, left ``running`` for ``job_id``."""
    runs = [
        ScanRun(library_id=library_id, job_id=job_id, mode="full"),
        AnalysisRun(library_id=library_id, job_id=job_id, mode="full"),
        SimulationRun(library_id=library_id, job_id=job_id, evaluator_version="1"),
    ]
    with factory() as session, session.begin():
        session.add_all(runs)
    return runs


def _statuses(factory: sessionmaker[Session], runs: list[Any]) -> list[str]:
    with factory() as session:
        return [session.get_one(type(run), run.id).status for run in runs]


class TestInterruptedRuns:
    def test_maintenance_closes_a_dead_workers_runs_and_no_live_ones(
        self,
        factory: sessionmaker[Session],
        integration_settings: Settings,
        migrated_engine: Engine,
    ) -> None:
        library_id = _library(factory)
        dead_id, live_id, cancelling_id = _enqueue(factory, 3)
        for _ in range(3):
            assert _claim(factory) is not None
        with factory() as session, session.begin():
            queue.cancel(session, cancelling_id)
        dead = _add_runs(factory, library_id, dead_id)
        alive = _add_runs(factory, library_id, live_id) + _add_runs(
            factory, library_id, cancelling_id
        )
        _expire_lease(factory, dead_id)

        Worker(integration_settings, POOL, engine=migrated_engine)._maintain()

        assert _statuses(factory, dead) == ["failed"] * 3
        assert _statuses(factory, alive) == ["running"] * 6
        with factory() as session:
            assert "Interrupted" in (session.get_one(ScanRun, dead[0].id).error or "")

    def test_taking_the_library_closes_the_run_a_retried_job_left_behind(
        self, factory: sessionmaker[Session]
    ) -> None:
        """The job reads as running again, so only the reservation shows the run is dead."""
        library_id = _library(factory)
        (job_id,) = _enqueue(factory)
        assert _claim(factory) is not None
        earlier = _add_runs(factory, library_id, job_id)

        with factory() as session, session.begin():
            reservations.acquire(session, library_id, OperationKind.SCAN, lease_seconds=60)

        assert _statuses(factory, earlier) == ["failed"] * 3


@pytest.fixture
def worker_settings(integration_settings: Settings, tmp_path: Path) -> Settings:
    (tmp_path / "assets").mkdir()
    (tmp_path / "music").mkdir()
    return integration_settings.model_copy(
        update={
            "assets_dir": tmp_path / "assets",
            "music_dir": tmp_path / "music",
            "job_poll_interval_seconds": 0.1,
        }
    )


def _run_in_thread(worker: Worker) -> tuple[threading.Thread, list[int]]:
    exit_codes: list[int] = []
    thread = threading.Thread(target=lambda: exit_codes.append(worker.run()), daemon=True)
    thread.start()
    return thread, exit_codes


def _wait_for(predicate: Any, *, timeout: float = 30.0, what: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    pytest.fail(f"timed out waiting for {what}")


class TestStoppingARunningJob:
    def test_cancellation_takes_effect_at_a_step_boundary(
        self,
        migrated_engine: Engine,
        factory: sessionmaker[Session],
        worker_settings: Settings,
    ) -> None:
        (job_id,) = _enqueue(factory, payload={"steps": 20, "step_seconds": 0.3})
        worker = Worker(worker_settings, POOL, engine=migrated_engine)
        thread, _codes = _run_in_thread(worker)
        try:
            _wait_for(
                lambda: (_row(factory, job_id).progress_current or 0) >= 2,
                what="the job to make progress",
            )
            at_request = _row(factory, job_id).progress_current or 0
            with factory() as session, session.begin():
                assert queue.cancel(session, job_id) == JobState.CANCEL_REQUESTED.value
            _wait_for(
                lambda: _row(factory, job_id).state == JobState.CANCELLED.value,
                what="the worker to honour the cancellation",
            )
        finally:
            worker.request_shutdown()
            thread.join(timeout=15)

        final = _row(factory, job_id)
        # Stopped part-way, on a whole step: what was done is recorded, nothing
        # beyond it was started, and the lease is released.
        assert at_request <= (final.progress_current or 0) < 20
        assert final.progress_stage is not None
        assert final.lease_token is None
        assert final.finished_at is not None
        history = [e.event for e in _events(factory, job_id)]
        assert history.index("cancel_requested") < history.index("cancelled")
        cancelled = [e for e in _events(factory, job_id) if e.event == "cancelled"]
        assert cancelled[0].worker_id == worker.worker_id

    def test_a_queued_job_is_cancelled_without_any_worker(
        self, factory: sessionmaker[Session]
    ) -> None:
        (job_id,) = _enqueue(factory)
        with factory() as session, session.begin():
            assert queue.cancel(session, job_id) == JobState.CANCELLED.value
        assert _row(factory, job_id).state == JobState.CANCELLED.value
        assert _claim(factory) is None
        assert [e.event for e in _events(factory, job_id)] == ["enqueued", "cancelled"]

    def test_sigterm_finishes_the_current_step_and_leaves_cleanly(
        self,
        migrated_engine: Engine,
        factory: sessionmaker[Session],
        worker_settings: Settings,
    ) -> None:
        """What a redeployment does to a worker: ``docker stop`` sends SIGTERM."""
        (job_id,) = _enqueue(factory, payload={"steps": 20, "step_seconds": 0.3})
        worker = Worker(worker_settings, POOL, engine=migrated_engine)
        previous = {
            signal.SIGTERM: signal.getsignal(signal.SIGTERM),
            signal.SIGINT: signal.getsignal(signal.SIGINT),
        }
        worker.install_signal_handlers()
        thread, exit_codes = _run_in_thread(worker)
        try:
            _wait_for(
                lambda: (_row(factory, job_id).progress_current or 0) >= 2,
                what="the job to make progress",
            )
            signal.raise_signal(signal.SIGTERM)
            thread.join(timeout=20)
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)
            worker.request_shutdown()
            thread.join(timeout=15)

        assert not thread.is_alive(), "the worker did not stop after SIGTERM"
        assert worker.shutting_down is True
        assert exit_codes == [0]

        # It stopped on a step boundary rather than finishing twenty steps...
        stopped = _row(factory, job_id)
        assert 2 <= (stopped.progress_current or 0) < 20
        # ...and said it was gone, rather than leaving a stale heartbeat behind.
        with factory() as session:
            assert session.execute(select(WorkerHeartbeat)).scalars().all() == []

        # The job it abandoned is not lost: its lease runs out and it is retried.
        _expire_lease(factory, job_id)
        with factory() as session, session.begin():
            assert queue.reap_expired_leases(session) == 1
        assert _row(factory, job_id).state == JobState.QUEUED.value


class TestHeartbeatPruning:
    def test_pruning_removes_only_what_is_old_enough(self, factory: sessionmaker[Session]) -> None:
        with factory() as session, session.begin():
            live, dead = uuid4(), uuid4()
            for worker_id in (live, dead):
                queue.record_heartbeat(
                    session,
                    worker_id=worker_id,
                    pool=POOL,
                    hostname="h",
                    pid=1,
                    version="v",
                )
            session.flush()
            session.execute(
                text(
                    "UPDATE worker_heartbeat SET last_seen_at = now() - interval '1 hour' "
                    "WHERE worker_id = :id"
                ),
                {"id": dead},
            )
            assert queue.prune_heartbeats(session, older_than_seconds=600) == 1
            remaining = session.execute(select(WorkerHeartbeat.worker_id)).scalars().all()
            assert list(remaining) == [live]
