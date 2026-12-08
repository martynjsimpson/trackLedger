"""A worker that starts before the database or its schema is ready.

On a NAS container start order is not guaranteed, and the Compose condition that
gates workers on the migration task may not be honoured by every Portainer version
(``docs/archive/PROGRESS.md``, K1). A worker that exited when it could not reach
the database, or when the schema was behind, would crash-loop and bury the real
cause under restarts. These prove the alternative: it waits, says why, and carries
on by itself the moment the condition clears, with no help from the ordering the
deployment tool may have ignored.
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

import pytest
from alembic import command as alembic_command
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

import trackledger.migrate as migrate_module
from trackledger.jobs import queue
from trackledger.jobs.worker import Worker
from trackledger.persistence.models import Job, JobState, WorkerHeartbeat
from trackledger.persistence.schema import alembic_config

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.engine import Engine

    from trackledger.config import Settings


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


def _start(worker: Worker) -> tuple[threading.Thread, list[int]]:
    codes: list[int] = []
    thread = threading.Thread(target=lambda: codes.append(worker.run()), daemon=True)
    thread.start()
    return thread, codes


@pytest.mark.integration
class TestSchemaNotReadyYet:
    def test_it_waits_then_converges_without_being_restarted(
        self, clean_engine: Engine, worker_settings: Settings, test_database_url: str
    ) -> None:
        """Database up, no schema: the state the migration task is about to fix."""
        worker = Worker(worker_settings, "analysis", engine=clean_engine)
        thread, codes = _start(worker)
        try:
            time.sleep(3.0)
            assert thread.is_alive(), "the worker gave up instead of waiting"
            assert codes == []

            alembic_command.upgrade(alembic_config(test_database_url), "head")

            factory = sessionmaker(bind=clean_engine, expire_on_commit=False)
            deadline = time.monotonic() + 30
            beat = None
            while time.monotonic() < deadline and beat is None:
                with factory() as session:
                    beat = session.execute(select(WorkerHeartbeat)).scalars().first()
                time.sleep(0.2)
            assert beat is not None, "the worker never came up after the schema appeared"
            assert beat.pool == "analysis"

            # And it is genuinely working, not just alive.
            with factory() as session, session.begin():
                job_id = queue.enqueue(
                    session,
                    kind="synthetic_noop",
                    pool="analysis",
                    payload={"steps": 1, "step_seconds": 0.05},
                ).id
            deadline = time.monotonic() + 30
            state = None
            while time.monotonic() < deadline and state != JobState.SUCCEEDED.value:
                with factory() as session:
                    state = session.execute(select(Job.state).where(Job.id == job_id)).scalar_one()
                time.sleep(0.2)
            assert state == JobState.SUCCEEDED.value
        finally:
            worker.request_shutdown()
            thread.join(timeout=20)
        assert codes == [0]

    def test_a_shutdown_request_ends_the_wait_promptly(
        self, clean_engine: Engine, worker_settings: Settings
    ) -> None:
        """`docker stop` during a slow deployment must not hang until it is killed."""
        worker = Worker(worker_settings, "analysis", engine=clean_engine)
        thread, codes = _start(worker)
        time.sleep(1.0)
        assert thread.is_alive()

        started = time.monotonic()
        worker.request_shutdown()
        thread.join(timeout=15)

        assert not thread.is_alive()
        assert time.monotonic() - started < 10
        assert codes == [3], "stopped before it ever became ready, which is not a clean run"


class TestDatabaseNotReachable:
    def test_it_keeps_trying_for_the_whole_window_then_reports_why_it_stopped(
        self, worker_settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        engine = create_engine("postgresql+psycopg://u:p@127.0.0.1:1/none", poolclass=NullPool)
        real = migrate_module.wait_for_database
        windows: list[float] = []

        def short_window(target: Engine, *, timeout_seconds: float = 0, **_: object) -> bool:
            windows.append(timeout_seconds)
            return real(target, timeout_seconds=1.2, interval_seconds=0.3)

        monkeypatch.setattr(migrate_module, "wait_for_database", short_window)
        worker = Worker(worker_settings, "analysis", engine=engine)

        started = time.monotonic()
        code = worker.run()
        elapsed = time.monotonic() - started

        # It waited out the window rather than failing on the first refusal...
        assert elapsed >= 1.0
        # ...asked for a generous one in production (two minutes, not seconds)...
        assert windows == [120]
        # ...and left with a distinct code rather than an exception, so the
        # restart policy, not a traceback, decides what happens next.
        assert code == 3
