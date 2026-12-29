"""A real worker process stopped by SIGTERM, as every upgrade stops one (WORK-061).

The work is slowed inside the subprocess so the signal always lands mid-job.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import func, select

from tests.planning_catalogue import pair_of_copies
from tests.test_planning_decisions import signed_in
from tests.test_scanner_branches import Library, library
from trackledger.analysis.reservations import close_interrupted_runs
from trackledger.api.planning_routes import inputs_changed
from trackledger.catalogue import scanner
from trackledger.config import load_settings
from trackledger.jobs import queue
from trackledger.persistence.analysis import AnalysisRun
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import File, ScanRun
from trackledger.persistence.catalogue import Library as LibraryRow
from trackledger.persistence.models import Job
from trackledger.persistence.planning import SimulationRun
from trackledger.planning import simulate
from trackledger.planning.policies import ensure_policies

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sqlalchemy.orm import sessionmaker

    from tests.planning_catalogue import Catalogue
    from trackledger.catalogue.scanner import ScanProgress

pytestmark = pytest.mark.integration

__all__ = ["library"]

INTERRUPTED = "Interrupted: the worker stopped before this finished."

_WORKER = """
import time
from trackledger.analysis.engine import AnalysisEngine
from trackledger.catalogue import scanner
from trackledger.config import load_settings
from trackledger.jobs.worker import run_worker
from trackledger.planning import simulate

def slow(function):
    def run(*args, **kwargs):
        time.sleep(0.4)
        return function(*args, **kwargs)
    return run

scanner._COMMIT_EVERY = 2
scanner.Scanner._record_audio = slow(scanner.Scanner._record_audio)
AnalysisEngine._compute = slow(AnalysisEngine._compute)
simulate.load_units = slow(simulate.load_units)
settings = load_settings(_env_file=None).model_copy(update={"simulation_batch_size": 1})
raise SystemExit(run_worker(settings, "analysis"))
"""


def _enqueue(factory: sessionmaker[Any], kind: str, **options: Any) -> Any:
    with factory.begin() as session:
        return queue.enqueue(session, kind=kind, pool="analysis", **options).id


def _stop_mid_job(url: str, tmp_path: Path, ready: Callable[[], bool]) -> None:
    for name in ("music", "assets"):
        (tmp_path / name).mkdir(exist_ok=True)
    music = tmp_path / "library" if (tmp_path / "library").exists() else tmp_path / "music"
    env = os.environ | {
        "DATABASE_URL": url,
        "TRACKLEDGER_MUSIC_DIR": str(music),
        "TRACKLEDGER_ASSETS_DIR": str(tmp_path / "assets"),
    }
    process = subprocess.Popen([sys.executable, "-c", _WORKER], env=env)  # noqa: S603
    try:
        deadline = time.monotonic() + 60
        while not ready():
            assert process.poll() is None, "the worker exited before the job got going"
            assert time.monotonic() < deadline, "the job never got going"
            time.sleep(0.05)
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=30) == 0
    finally:
        process.kill()


def _assert_interrupted(factory: sessionmaker[Any], job_id: Any, run_model: Any) -> Any:
    with factory() as session:
        job = session.get_one(Job, job_id)
        run = session.scalars(select(run_model).where(run_model.job_id == job_id)).one()
    assert (job.state, job.error, job.lease_token) == ("failed", INTERRUPTED, None)
    assert (run.status, run.error) == ("failed", INTERRUPTED)
    assert run.finished_at is not None
    return run


def _run_exists(factory: sessionmaker[Any], run_model: Any) -> bool:
    with factory() as session:
        return session.scalar(select(run_model.id).limit(1)) is not None


def test_a_scan_is_recorded_as_interrupted_with_the_counts_it_saved(
    library: Library, test_database_url: str, tmp_path: Path
) -> None:
    for n in range(12):
        library.add(f"t{n:02d}.mp3")
    job_id = _enqueue(
        library.factory,
        "library_scan",
        payload={"library_id": str(library.library_id)},
        max_attempts=1,
    )

    def saved_something() -> bool:
        with library.factory() as session:
            return bool(session.scalar(select(ScanRun.files_seen)))

    _stop_mid_job(test_database_url, tmp_path, saved_something)

    run = _assert_interrupted(library.factory, job_id, ScanRun)
    with library.factory() as session:
        saved = session.scalar(select(func.count()).select_from(File))
    assert run.files_seen == run.files_added == saved
    assert saved is not None and 0 < saved < 12


def test_a_scan_that_fails_part_way_counts_only_what_was_saved(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scanner, "_COMMIT_EVERY", 3)
    for n in range(8):
        library.add(f"t{n}.mp3")

    def die_at_the_fifth(progress: ScanProgress) -> bool:
        if progress.files_seen == 5:
            raise RuntimeError("died mid-batch")
        return False

    seen: list[ScanProgress] = []
    result = library.scan(
        should_stop=lambda: bool(seen) and die_at_the_fifth(seen[0]),
        on_progress=seen.append,
    )

    with library.factory() as session:
        saved = session.scalar(select(func.count()).select_from(File))
    run = library.run(result.scan_run_id)
    assert result.status == "failed"
    assert run.files_seen == run.files_added == result.progress.files_seen == saved == 3


def test_a_killed_scan_marks_nothing_missing_and_leaves_the_simulation_behind(
    library: Library, test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scanner, "_COMMIT_EVERY", 2)
    settings = load_settings(
        _env_file=None,
        DATABASE_URL=test_database_url,
        TRACKLEDGER_MUSIC_DIR=str(library.root),
    )
    library.add("kept.mp3")
    gone = library.add("gone.mp3")
    library.scan()
    with library.factory.begin() as session:
        row = session.get_one(LibraryRow, library.library_id)
        row.exclusions = ["private"]
        ensure_policies(session, row, settings)
    simulate.run_simulation(library.factory, settings, library.library_id)

    def behind() -> bool:
        with library.factory() as session:
            run = session.scalars(select(SimulationRun)).one()
            return "scan" in inputs_changed(session, library.library_id, run)

    assert not behind()
    gone.unlink()
    library.add("PRIVATE/secret.mp3")
    for n in range(4):
        library.add(f"new{n}.mp3")

    # Not an Exception, so nothing records the end of the run: as a killed worker.
    class Killed(BaseException):
        pass

    def die(progress: ScanProgress) -> None:
        # At the first commit that adds a file: which one depends on the folder's order.
        if progress.files_added:
            raise Killed

    with pytest.raises(Killed):
        library.scan(on_progress=die)

    def catalogued() -> dict[str, str]:
        with library.factory() as session:
            return dict(session.execute(select(File.relative_path, File.state)).all())

    saved = catalogued()
    assert set(saved.values()) == {"present"}
    assert (
        {"kept.mp3", "gone.mp3"}
        < set(saved)
        < {
            "kept.mp3",
            "gone.mp3",
            *(f"new{n}.mp3" for n in range(4)),
        }
    )
    assert behind()

    with library.factory.begin() as session:
        assert close_interrupted_runs(session, library_id=library.library_id) == 1
    assert catalogued() == saved
    assert behind()


def test_an_empty_library_that_has_been_scanned_says_so(catalogue: Catalogue) -> None:
    with catalogue.factory.begin() as session:
        session.add(
            ScanRun(
                library_id=catalogue.library_id,
                mode="full",
                status="completed",
                coverage_complete=True,
                finished_at=utc_now(),
            )
        )

    with signed_in(catalogue) as client:
        overview = client.get("/api/v1/catalogue/overview").json()
        workspace = client.get("/api/v1/workspace").json()

    total = next(m for m in overview["metrics"] if m["key"] == "total_files")
    assert (total["state"], total["count"]) == ("ok", 0)
    assert workspace["next_step"]["key"] == "nothing"
    assert "No scan has finished" not in str(workspace)


def test_an_analysis_is_recorded_as_interrupted(
    library: Library, test_database_url: str, tmp_path: Path
) -> None:
    for n in range(12):
        library.add(f"t{n:02d}.mp3")
    library.scan()
    job_id = _enqueue(
        library.factory,
        "duplicate_analysis",
        payload={"library_id": str(library.library_id)},
        max_attempts=1,
    )

    _stop_mid_job(test_database_url, tmp_path, lambda: _run_exists(library.factory, AnalysisRun))

    _assert_interrupted(library.factory, job_id, AnalysisRun)


def test_a_simulation_is_recorded_as_interrupted(
    catalogue: Catalogue, test_database_url: str, tmp_path: Path
) -> None:
    for folder in "abcdefgh":
        pair_of_copies(catalogue, folder)
    job_id = _enqueue(
        catalogue.factory,
        "policy_simulation",
        payload={"library_id": str(catalogue.library_id)},
        max_attempts=1,
    )

    _stop_mid_job(
        test_database_url, tmp_path, lambda: _run_exists(catalogue.factory, SimulationRun)
    )

    _assert_interrupted(catalogue.factory, job_id, SimulationRun)


def test_a_job_with_attempts_to_spare_is_queued_again_without_spending_one(
    catalogue: Catalogue, test_database_url: str, tmp_path: Path
) -> None:
    job_id = _enqueue(
        catalogue.factory,
        "synthetic_noop",
        payload={"steps": 40, "step_seconds": 0.2},
        max_attempts=2,
    )

    def started() -> bool:
        with catalogue.factory() as session:
            return bool(session.get_one(Job, job_id).progress_current)

    _stop_mid_job(test_database_url, tmp_path, started)

    with catalogue.factory() as session:
        job = session.get_one(Job, job_id)
    assert (job.state, job.attempts, job.error) == ("queued", 0, INTERRUPTED)
    with catalogue.factory.begin() as session:
        claimed = queue.claim(session, pool="analysis", worker_id=job_id, lease_seconds=60)
    assert claimed is not None and claimed.job_id == job_id
