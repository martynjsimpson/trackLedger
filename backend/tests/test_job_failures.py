"""What a really failed job says for itself over HTTP (WORK-050).

Each job runs through the real worker against a synthetic library on disk, and
is broken either before its first progress report or after one.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
import subprocess
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import select

from tests.planning_catalogue import PASSWORD
from tests.test_planning_decisions import signed_in
from trackledger.analysis import engine as analysis_engine
from trackledger.analysis import mount
from trackledger.catalogue import scanner, traversal
from trackledger.config import load_settings
from trackledger.jobs import queue
from trackledger.jobs.worker import Worker, _Context
from trackledger.media.peaks import request_peaks
from trackledger.media.resolution import resolve_library_file
from trackledger.persistence.catalogue import File, Library
from trackledger.planning import simulate

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

LEAK = "postgresql+psycopg://u:hunter22@db:5432/trackledger"
TONE = "tone.flac"
POOLS = {
    "library_scan": "metadata",
    "duplicate_analysis": "analysis",
    "policy_simulation": "analysis",
}


@pytest.fixture
def library(catalogue: Catalogue, test_database_url: str, tmp_path: Path) -> Catalogue:
    """The catalogue fixture's library, pointed at real files: one tone and 60 broken ones."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg unavailable")
    music, assets = tmp_path / "music", tmp_path / "assets"
    music.mkdir()
    assets.mkdir()
    subprocess.run(  # noqa: S603 - local ffmpeg with fixed synthetic input
        [ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=duration=3", str(music / TONE)],
        check=True,
        timeout=30,
    )
    for number in range(60):
        (music / f"broken {number:02}.flac").write_bytes(b"not audio %d" % number)
    settings = load_settings(
        _env_file=None,
        DATABASE_URL=test_database_url,
        TRACKLEDGER_OWNER_USERNAME="owner",
        TRACKLEDGER_OWNER_PASSWORD=PASSWORD,
        TRACKLEDGER_ALLOW_INSECURE_COOKIES="true",
        TRACKLEDGER_MUSIC_DIR=str(music),
        TRACKLEDGER_ASSETS_DIR=str(assets),
    )
    with catalogue.factory.begin() as session:
        session.get_one(Library, catalogue.library_id).root_path = str(music)
    return dataclasses.replace(catalogue, settings=settings)


def drain(library: Catalogue, pool: str) -> None:
    worker = Worker(library.settings, pool, engine=library.engine)
    while worker._run_one():
        pass


def run(library: Catalogue, kind: str) -> str:
    payload: dict[str, Any] = {"library_id": str(library.library_id), "mode": "full"}
    if kind == "duplicate_analysis":
        payload["mechanisms"] = ["payload"]
    with library.factory.begin() as session:
        job_id = str(
            queue.enqueue(session, kind=kind, pool=POOLS[kind], payload=payload, max_attempts=1).id
        )
    drain(library, POOLS[kind])
    return job_id


def listed(library: Catalogue, job_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The job as ``/job-activity`` and as ``/jobs/{id}`` show it."""
    with signed_in(library) as client:
        rows = client.get("/api/v1/job-activity", params={"pane": "history", "size": 100})
        detail = client.get(f"/api/v1/jobs/{job_id}")
    assert rows.status_code == detail.status_code == 200, rows.text + detail.text
    return next(r for r in rows.json()["jobs"] if r["job_id"] == job_id), detail.json()


def raising(error: Exception) -> Callable[..., Any]:
    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise error

    return fail


def walk_failing_after(files: int, root: str) -> Callable[..., Any]:
    walk_library = traversal.walk_library

    def walk(*args: Any, **kwargs: Any) -> Any:
        for seen, entry in enumerate(walk_library(*args, **kwargs)):
            if seen == files:
                raise OSError(5, "Input/output error", f"{root}/broken 59.flac")
            yield entry
        if not files:
            raise OSError(5, "Input/output error", f"{root}/broken 59.flac")

    return walk


@pytest.mark.parametrize("part_way", [False, True], ids=["before_progress", "part_way"])
@pytest.mark.parametrize("kind", list(POOLS))
def test_a_failed_library_job_says_what_how_far_and_why(
    library: Catalogue, monkeypatch: pytest.MonkeyPatch, kind: str, part_way: bool
) -> None:
    if kind != "library_scan":
        run(library, "library_scan")
    if kind == "library_scan":
        root = library.settings.music_dir.as_posix()
        monkeypatch.setattr(scanner, "walk_library", walk_failing_after(55 * part_way, root))
        # Inside the root, so shown relative to it.
        cause = "Input/output error: 'broken 59.flac'"
    elif kind == "duplicate_analysis" and not part_way:
        with library.factory.begin() as session:
            session.get_one(Library, library.library_id).mount_identity = "other"
        monkeypatch.setattr(mount, "identity_of", lambda _path: "seen")
        cause = "mount"
    else:
        target, name = (
            (analysis_engine, "rebuild_groups")
            if kind == "duplicate_analysis"
            else (simulate, "_publish" if part_way else "load_current")
        )
        monkeypatch.setattr(target, name, raising(RuntimeError(f"could not reach {LEAK}")))
        cause = "could not reach <address>"

    job_id = run(library, kind)

    row, detail = listed(library, job_id)
    failure = row["failure"]
    assert row["state"] == "failed"
    assert failure["working_on"] == "the whole library (full run)"
    assert (failure["reached"] is not None) == part_way, failure["reached"]
    assert cause in failure["error"]
    assert row["result"] == f"Failed: {failure['error']}"
    assert failure["working_on"] in failure["text"]
    assert failure["error"] in failure["text"]
    assert detail["failure"]["error"] == failure["error"]
    assert "hunter22" not in str(row) + str(detail)


def rewrite_keeping_stat(path: Path) -> None:
    before = path.stat()
    path.write_bytes(os.urandom(before.st_size))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


@pytest.mark.parametrize(
    ("damage", "part_way"),
    [(lambda path: path.write_bytes(b"x"), False), (rewrite_keeping_stat, True)],
    ids=["before_progress", "part_way"],
)
def test_a_failed_waveform_names_its_file(
    library: Catalogue, damage: Callable[[Path], object], part_way: bool
) -> None:
    run(library, "library_scan")
    with library.factory.begin() as session:
        file = session.scalars(select(File).where(File.relative_path == TONE)).one()
        source = resolve_library_file(session, file_id=file.id, settings=library.settings)
        job_id = request_peaks(session, library.settings, source)["job_id"]
    damage(library.settings.music_dir / TONE)

    drain(library, "media")

    row, _detail = listed(library, job_id)
    failure = row["failure"]
    assert row["state"] == "failed"
    assert failure["working_on"] == TONE
    assert (failure["reached"] is not None) == part_way, failure["reached"]
    assert failure["error"]
    assert row["result"] == f"Failed: {failure['error']}"
    assert TONE in failure["text"]


@pytest.mark.parametrize("kind", ["library_scan", "duplicate_analysis"])
def test_cancelling_just_before_a_progress_report_is_not_a_failure(
    library: Catalogue, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    if kind != "library_scan":
        run(library, "library_scan")
    checkpoint = _Context.checkpoint

    def cancel_then_report(context: _Context, **progress: Any) -> None:
        with library.factory.begin() as session:
            queue.cancel(session, context._job.job_id)
        checkpoint(context, **progress)

    monkeypatch.setattr(_Context, "checkpoint", cancel_then_report)

    row, _detail = listed(library, run(library, kind))

    assert (row["state"], row["failure"]) == ("cancelled", None)
