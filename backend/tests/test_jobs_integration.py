"""Integration tests for the job queue and worker.

Deliberately a focused, single-threaded set, not full coverage. Concurrency
claims (two workers racing for one job, a killed worker's job being retried,
lease renewal) are not asserted here; they live in
``test_job_queue_concurrency.py``.

What is covered here is the end-to-end path the release gate depends on (enqueue,
claim, progress, complete, with a correct event history) plus lease fencing,
which is the one correctness property whose failure would silently corrupt job
state rather than produce a visible error.
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from trackledger.jobs import queue
from trackledger.jobs.probes import LibraryAccessMode, probe_assets_writable, probe_music_mount
from trackledger.jobs.worker import Worker
from trackledger.persistence.models import Job, JobEvent, JobState

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

pytestmark = pytest.mark.integration


def _job(session: Session, job_id: object) -> Job:
    return session.execute(select(Job).where(Job.id == job_id)).scalar_one()


def _events(session: Session, job_id: object) -> list[str]:
    rows = (
        session.execute(select(JobEvent).where(JobEvent.job_id == job_id).order_by(JobEvent.id))
        .scalars()
        .all()
    )
    return [row.event for row in rows]


class TestEnqueue:
    def test_enqueues_a_queued_job_and_records_the_event(self, db_session: Session) -> None:
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis")
        db_session.flush()

        assert job.state == JobState.QUEUED.value
        assert job.attempts == 0
        assert _events(db_session, job.id) == ["enqueued"]

    def test_deduplicates_on_idempotency_key(self, db_session: Session) -> None:
        """Returns the existing job rather than raising, so a retried request
        gets the same job back instead of an error it has to interpret."""
        first = queue.enqueue(
            db_session, kind="synthetic_noop", pool="analysis", idempotency_key="k1"
        )
        db_session.flush()
        second = queue.enqueue(
            db_session, kind="synthetic_noop", pool="analysis", idempotency_key="k1"
        )

        assert second.id == first.id
        assert db_session.execute(select(Job)).scalars().all() == [first]


class TestClaim:
    def test_claims_a_queued_job(self, db_session: Session) -> None:
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis")
        db_session.flush()

        claimed = queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=60)

        assert claimed is not None
        assert claimed.job_id == job.id
        assert claimed.attempts == 1
        row = _job(db_session, job.id)
        assert row.state == JobState.RUNNING.value
        assert row.lease_token == claimed.lease_token
        assert row.lease_expires_at is not None

    def test_returns_none_when_the_pool_is_empty(self, db_session: Session) -> None:
        assert queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=60) is None

    def test_does_not_claim_another_pools_work(self, db_session: Session) -> None:
        queue.enqueue(db_session, kind="synthetic_noop", pool="metadata")
        db_session.flush()

        assert queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=60) is None

    def test_respects_priority(self, db_session: Session) -> None:
        queue.enqueue(db_session, kind="synthetic_noop", pool="analysis", priority=0)
        urgent = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis", priority=10)
        db_session.flush()

        claimed = queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=60)
        assert claimed is not None
        assert claimed.job_id == urgent.id


class TestLeaseFencing:
    """The property whose failure would silently corrupt job state.

    §5: "Completion requires matching lease token; stale workers cannot commit
    results." A worker can lose its lease without knowing — the container is
    paused, the NAS is busy — and another worker then retries and finishes the
    job. If the first worker's result were accepted, it would overwrite the
    retry's and the job's history would be a lie.
    """

    def test_completion_with_a_stale_lease_token_is_rejected(self, db_session: Session) -> None:
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis")
        db_session.flush()
        claimed = queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=60)
        assert claimed is not None

        # Simulate the job having been taken over: the token moves on.
        stale = queue.ClaimedJob(
            job_id=claimed.job_id,
            kind=claimed.kind,
            pool=claimed.pool,
            payload=claimed.payload,
            lease_token=uuid4(),
            attempts=claimed.attempts,
            max_attempts=claimed.max_attempts,
        )

        assert queue.complete(db_session, stale, worker_id=uuid4()) is False
        assert _job(db_session, job.id).state == JobState.RUNNING.value

    def test_checkpoint_with_a_stale_lease_token_is_rejected(self, db_session: Session) -> None:
        queue.enqueue(db_session, kind="synthetic_noop", pool="analysis")
        db_session.flush()
        claimed = queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=60)
        assert claimed is not None
        stale = queue.ClaimedJob(
            job_id=claimed.job_id,
            kind=claimed.kind,
            pool=claimed.pool,
            payload=claimed.payload,
            lease_token=uuid4(),
            attempts=claimed.attempts,
            max_attempts=claimed.max_attempts,
        )

        assert queue.checkpoint(db_session, stale, current=1, total=5) is False

    def test_the_real_lease_holder_can_complete(self, db_session: Session) -> None:
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis")
        db_session.flush()
        claimed = queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=60)
        assert claimed is not None

        assert queue.complete(db_session, claimed, worker_id=uuid4()) is True
        row = _job(db_session, job.id)
        assert row.state == JobState.SUCCEEDED.value
        assert row.lease_token is None
        assert row.finished_at is not None


class TestFailureAndRetry:
    def test_schedules_a_retry_while_attempts_remain(self, db_session: Session) -> None:
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis", max_attempts=3)
        db_session.flush()
        claimed = queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=60)
        assert claimed is not None

        assert queue.fail(db_session, claimed, worker_id=uuid4(), error="boom") is True
        row = _job(db_session, job.id)
        assert row.state == JobState.QUEUED.value
        assert row.lease_token is None
        assert row.error == "boom"
        assert "retry_scheduled" in _events(db_session, job.id)

    def test_fails_permanently_once_attempts_are_exhausted(self, db_session: Session) -> None:
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis", max_attempts=1)
        db_session.flush()
        claimed = queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=60)
        assert claimed is not None

        queue.fail(db_session, claimed, worker_id=uuid4(), error="boom")
        row = _job(db_session, job.id)
        assert row.state == JobState.FAILED.value
        assert row.finished_at is not None
        assert "failed" in _events(db_session, job.id)

    def test_non_retryable_failure_skips_retries(self, db_session: Session) -> None:
        """An unknown job kind cannot succeed on a retry, so it must not get one."""
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis", max_attempts=5)
        db_session.flush()
        claimed = queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=60)
        assert claimed is not None

        queue.fail(db_session, claimed, worker_id=uuid4(), error="no handler", retryable=False)
        assert _job(db_session, job.id).state == JobState.FAILED.value

    def test_backoff_grows_with_attempts(self) -> None:
        early = [queue.retry_backoff_seconds(1) for _ in range(20)]
        later = [queue.retry_backoff_seconds(5) for _ in range(20)]
        assert max(early) < min(later)

    def test_backoff_is_jittered(self) -> None:
        """Otherwise every job retries in lockstep after a shared outage."""
        samples = {queue.retry_backoff_seconds(4) for _ in range(20)}
        assert len(samples) > 1


class TestLeaseReaping:
    def test_requeues_a_job_whose_lease_expired(self, db_session: Session) -> None:
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis", max_attempts=3)
        db_session.flush()
        claimed = queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=-1)
        assert claimed is not None

        assert queue.reap_expired_leases(db_session) == 1
        row = _job(db_session, job.id)
        assert row.state == JobState.QUEUED.value
        assert row.lease_token is None
        assert row.claimed_by is None
        events = _events(db_session, job.id)
        assert "lease_expired" in events
        assert "retry_scheduled" in events

    def test_fails_an_expired_job_with_no_attempts_left(self, db_session: Session) -> None:
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis", max_attempts=1)
        db_session.flush()
        queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=-1)

        queue.reap_expired_leases(db_session)
        assert _job(db_session, job.id).state == JobState.FAILED.value

    def test_cancels_an_expired_job_whose_cancellation_was_never_honoured(
        self, db_session: Session
    ) -> None:
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis")
        db_session.flush()
        queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=-1)
        queue.cancel(db_session, job.id)

        assert queue.reap_expired_leases(db_session) == 1
        row = _job(db_session, job.id)
        assert row.state == JobState.CANCELLED.value
        assert row.finished_at is not None

    def test_leaves_live_leases_alone(self, db_session: Session) -> None:
        queue.enqueue(db_session, kind="synthetic_noop", pool="analysis")
        db_session.flush()
        queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=600)

        assert queue.reap_expired_leases(db_session) == 0


class TestCancellation:
    def test_cancels_a_queued_job_outright(self, db_session: Session) -> None:
        """No worker is involved, so there is nothing to co-operate with."""
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis")
        db_session.flush()

        assert queue.cancel(db_session, job.id) == JobState.CANCELLED.value
        assert _job(db_session, job.id).state == JobState.CANCELLED.value

    def test_requests_cancellation_of_a_running_job(self, db_session: Session) -> None:
        """§5: cancel co-operatively at safe boundaries, never mid-step."""
        job = queue.enqueue(db_session, kind="synthetic_noop", pool="analysis")
        db_session.flush()
        claimed = queue.claim(db_session, pool="analysis", worker_id=uuid4(), lease_seconds=60)
        assert claimed is not None

        assert queue.cancel(db_session, job.id) == JobState.CANCEL_REQUESTED.value
        assert queue.is_cancel_requested(db_session, claimed) is True

    def test_returns_none_for_an_unknown_job(self, db_session: Session) -> None:
        assert queue.cancel(db_session, uuid4()) is None


class TestHeartbeat:
    def test_upserts_and_refreshes(self, db_session: Session) -> None:
        from trackledger.persistence.models import WorkerHeartbeat

        worker_id = uuid4()
        for _ in range(2):
            queue.record_heartbeat(
                db_session,
                worker_id=worker_id,
                pool="analysis",
                hostname="h",
                pid=1,
                version="0.1.0",
                probes={"ok": True},
            )
        db_session.flush()

        rows = db_session.execute(select(WorkerHeartbeat)).scalars().all()
        assert len(rows) == 1
        assert rows[0].probes == {"ok": True}

    def test_prunes_only_stale_rows(self, db_session: Session) -> None:
        from trackledger.persistence.models import WorkerHeartbeat

        queue.record_heartbeat(
            db_session,
            worker_id=uuid4(),
            pool="analysis",
            hostname="h",
            pid=1,
            version="0.1.0",
        )
        db_session.flush()

        assert queue.prune_heartbeats(db_session, older_than_seconds=600) == 0
        assert len(db_session.execute(select(WorkerHeartbeat)).scalars().all()) == 1


class TestProbes:
    """Filesystem probes. The music probe must never write."""

    def test_assets_probe_reports_writable(self, tmp_path: Path) -> None:
        result = probe_assets_writable(tmp_path)
        assert result.writable is True
        assert result.error is None

    def test_assets_probe_leaves_nothing_behind(self, tmp_path: Path) -> None:
        probe_assets_writable(tmp_path)
        leftovers = list((tmp_path / ".trackledger").glob("write-probe-*"))
        assert leftovers == []

    def test_assets_probe_reports_a_missing_mount(self, tmp_path: Path) -> None:
        result = probe_assets_writable(tmp_path / "absent")
        assert result.exists is False
        assert result.writable is False
        assert result.error is not None

    def test_music_probe_writes_nothing(self, tmp_path: Path) -> None:
        """The core safety property: observe, never mutate."""
        fixture = tmp_path / "fixture.txt"
        fixture.write_bytes(b"synthetic audio stand-in")
        before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}

        probe_music_mount(tmp_path)

        after = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
        assert after == before, "the music probe must not create or modify anything"

    def test_music_probe_reports_a_readable_directory(self, tmp_path: Path) -> None:
        (tmp_path / "a.txt").write_text("x")
        result = probe_music_mount(tmp_path)
        assert result.exists is True
        assert result.readable is True
        assert result.entry_count == 1

    def test_music_probe_reports_unknown_for_a_non_mount(self, tmp_path: Path) -> None:
        """A plain directory is not a mount point, so the mode is not knowable.

        'Unknown' must never be reported as a pass (PRD.md §4 invariant 5).
        """
        assert probe_music_mount(tmp_path).access_mode is LibraryAccessMode.UNKNOWN

    def test_music_probe_reports_a_missing_mount(self, tmp_path: Path) -> None:
        result = probe_music_mount(tmp_path / "absent")
        assert result.exists is False
        assert result.access_mode is LibraryAccessMode.UNKNOWN
        assert result.error is not None

    def test_access_modes_are_the_three_documented_values(self) -> None:
        """ADR-0007: a detected mode, not a boolean."""
        assert {mode.value for mode in LibraryAccessMode} == {
            "read_only",
            "read_write",
            "unknown",
        }


class TestWorkerEndToEnd:
    """The path the release gate depends on: enqueue, run, observe completion."""

    def test_worker_runs_a_synthetic_job_to_completion(
        self, migrated_engine: Engine, integration_settings: Settings, tmp_path: Path
    ) -> None:
        settings = integration_settings.model_copy(
            update={"assets_dir": tmp_path / "assets", "music_dir": tmp_path / "music"}
        )
        (tmp_path / "assets").mkdir()
        (tmp_path / "music").mkdir()

        factory = sessionmaker(bind=migrated_engine, expire_on_commit=False)
        with factory() as session, session.begin():
            job = queue.enqueue(
                session,
                kind="synthetic_noop",
                pool="analysis",
                payload={"steps": 3, "step_seconds": 0.05},
            )
            job_id = job.id

        worker = Worker(settings, "analysis", engine=migrated_engine)
        thread = threading.Thread(target=worker.run, daemon=True)
        thread.start()
        try:
            state = self._await_terminal(factory, job_id, timeout=30.0)
        finally:
            worker.request_shutdown()
            thread.join(timeout=15.0)

        assert state == JobState.SUCCEEDED.value

        with factory() as session:
            row = _job(session, job_id)
            assert row.progress_current == 3
            assert row.progress_total == 3
            assert row.lease_token is None
            assert row.finished_at is not None
            assert row.attempts == 1

            events = _events(session, job_id)
            assert events[0] == "enqueued"
            assert "claimed" in events
            assert events[-1] == "succeeded"

    def test_the_heartbeat_is_refreshed_during_a_long_job(
        self, migrated_engine: Engine, integration_settings: Settings, tmp_path: Path
    ) -> None:
        """A job longer than the staleness window must not look like a dead worker.

        Before 0.2.4 the heartbeat was written only *between* jobs, so the
        owner's multi-hour library scan made Settings report "No live worker in:
        analysis" throughout. The lease was being renewed the whole time, so
        nothing was actually at risk — but a liveness indicator that goes red
        during normal operation teaches you to ignore it, which is worse than
        not having one.
        """
        from trackledger.persistence.models import WorkerHeartbeat

        (tmp_path / "assets").mkdir()
        (tmp_path / "music").mkdir()
        settings = integration_settings.model_copy(
            update={
                "assets_dir": tmp_path / "assets",
                "music_dir": tmp_path / "music",
                # Far shorter than the job, so a heartbeat written only between
                # jobs would demonstrably go stale while it runs.
                "worker_heartbeat_seconds": 0.5,
                "worker_heartbeat_stale_seconds": 1.0,
            }
        )

        factory = sessionmaker(bind=migrated_engine, expire_on_commit=False)
        with factory() as session, session.begin():
            job = queue.enqueue(
                session,
                kind="synthetic_noop",
                pool="analysis",
                payload={"steps": 12, "step_seconds": 0.25},
            )
            job_id = job.id

        def heartbeat_at() -> Any:
            with factory() as session:
                return session.execute(select(WorkerHeartbeat.last_seen_at)).scalars().first()

        worker = Worker(settings, "analysis", engine=migrated_engine)
        thread = threading.Thread(target=worker.run, daemon=True)
        thread.start()
        try:
            # Wait for the job to actually start, then for the first heartbeat.
            deadline = time.monotonic() + 30.0
            first: Any = None
            while time.monotonic() < deadline and first is None:
                with factory() as session:
                    running = _job(session, job_id).state == JobState.RUNNING.value
                if running:
                    first = heartbeat_at()
                time.sleep(0.05)
            assert first is not None, "the worker never wrote a heartbeat"

            # ...and then for it to move, while the job is still running.
            refreshed = False
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                with factory() as session:
                    state = _job(session, job_id).state
                later = heartbeat_at()
                if later is not None and later > first:
                    refreshed = True
                    assert state == JobState.RUNNING.value, (
                        "the heartbeat only moved once the job had finished"
                    )
                    break
                if state != JobState.RUNNING.value:
                    break
                time.sleep(0.1)
        finally:
            worker.request_shutdown()
            thread.join(timeout=15.0)

        assert refreshed, "the heartbeat did not advance while the job was running"

    def test_worker_records_a_heartbeat_with_probe_results(
        self, migrated_engine: Engine, integration_settings: Settings, tmp_path: Path
    ) -> None:
        from trackledger.persistence.models import WorkerHeartbeat

        (tmp_path / "assets").mkdir()
        (tmp_path / "music").mkdir()
        settings = integration_settings.model_copy(
            update={"assets_dir": tmp_path / "assets", "music_dir": tmp_path / "music"}
        )

        worker = Worker(settings, "metadata", engine=migrated_engine)
        thread = threading.Thread(target=worker.run, daemon=True)
        thread.start()
        try:
            factory = sessionmaker(bind=migrated_engine, expire_on_commit=False)
            heartbeat = self._await_heartbeat(factory, timeout=30.0)
        finally:
            worker.request_shutdown()
            thread.join(timeout=15.0)

        assert heartbeat is not None
        assert heartbeat["pool"] == "metadata"
        probes = heartbeat["probes"]
        assert probes["assets"]["writable"] is True
        assert probes["music"]["exists"] is True

        # The heartbeat row is removed on clean shutdown, so the status page
        # shows the worker gone rather than stale after a redeployment.
        with sessionmaker(bind=migrated_engine)() as session:
            assert session.execute(select(WorkerHeartbeat)).scalars().all() == []

    @staticmethod
    def _await_terminal(
        factory: sessionmaker[Session], job_id: object, *, timeout: float
    ) -> str | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with factory() as session:
                state = session.execute(select(Job.state).where(Job.id == job_id)).scalar_one()
            if state in {s.value for s in JobState.terminal()}:
                return str(state)
            time.sleep(0.1)
        return None

    @staticmethod
    def _await_heartbeat(
        factory: sessionmaker[Session], *, timeout: float
    ) -> dict[str, Any] | None:
        from trackledger.persistence.models import WorkerHeartbeat

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with factory() as session:
                row = session.execute(select(WorkerHeartbeat)).scalars().first()
                if row is not None and row.probes is not None:
                    return {"pool": row.pool, "probes": dict(row.probes)}
            time.sleep(0.1)
        return None
