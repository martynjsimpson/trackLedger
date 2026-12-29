"""Scan, analyse and simulate the committed fixtures, twice.

The expected proposals are documented in ``fixtures/planning/README.md``; change
both together. Built once for the module and only read afterwards.
"""

from __future__ import annotations

import hashlib
import shutil
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient
from mutagen.id3 import ID3
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from trackledger.analysis.engine import AnalysisEngine
from trackledger.catalogue.scanner import Scanner
from trackledger.config import load_settings
from trackledger.persistence.base import Base
from trackledger.persistence.catalogue import File, Library, ScanMode
from trackledger.persistence.engine import create_database_engine
from trackledger.persistence.planning import Action, ActionDependency, SimulationRun
from trackledger.persistence.schema import alembic_config
from trackledger.planning.policies import ensure_policies
from trackledger.planning.simulate import run_simulation

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy.engine import Engine

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
PASSWORD = "planning-fixture-password"

#: What a simulation is allowed to write. Everything else is observed state,
#: evidence or the owner's decisions, and must come out as it went in.
WRITTEN_BY_SIMULATION = {
    "action",
    "action_policy",
    "action_dependency",
    "simulation_run",
    "metadata_problem",
    "track_artist",
    "library_operation",
    "job",
    "job_event",
}

DUP = "Duplicates"
SAME = f"{DUP}/Same audio different tags"
EXACT = f"{DUP}/Exact copies"
COMPILATION = f"{DUP}/Compilation context"
PCM = f"{DUP}/Same PCM across containers"
BLANKS = "Blanks"


def removal(target: str, kept: str) -> tuple[str, str, str, str, str | None, str]:
    return ("quarantine_file", target, kept, "state", "present", "quarantined")


def fill(target: str, source: str, field: str, after: str, kind: str = "set_tag_fields") -> Any:
    return (kind, target, source, field, None, after)


EXPECTED = {
    removal(f"{EXACT}/01 - Identical (copy).mp3", f"{EXACT}/01 - Identical.mp3"),
    removal(f"{DUP}/Misleading names/dl_0049823.mp3", f"{EXACT}/01 - Identical.mp3"),
    removal(f"{PCM}/as-flac.flac", f"{PCM}/as-alac.m4a"),
    *(
        removal(f"{SAME}/single-edition.{ext}", f"{SAME}/album-edition.{ext}")
        for ext in ("flac", "m4a", "mp3")
    ),
    removal(f"{COMPILATION}/from-a-compilation.mp3", f"{COMPILATION}/from-the-album.mp3"),
    removal(f"{COMPILATION}/untagged-rip.mp3", f"{COMPILATION}/from-the-album.mp3"),
    removal(f"{BLANKS}/donor-house.mp3", f"{BLANKS}/kept.mp3"),
    removal(f"{BLANKS}/donor-techno.mp3", f"{BLANKS}/kept.mp3"),
    fill(f"{BLANKS}/kept.mp3", f"{BLANKS}/donor-house.mp3", "genre", "House"),
    fill(f"{BLANKS}/kept.mp3", f"{BLANKS}/donor-techno.mp3", "genre", "Techno"),
    fill(f"{BLANKS}/kept.mp3", f"{BLANKS}/donor-house.mp3", "bpm", "124"),
    fill(f"{BLANKS}/kept.mp3", f"{BLANKS}/donor-house.mp3", "year", "2001"),
    fill(f"{BLANKS}/kept.mp3", f"{BLANKS}/donor-house.mp3", "artwork", "<cover>", "set_artwork"),
}


def _source_files(music: Path) -> dict[str, tuple[str, int]]:
    return {
        str(path.relative_to(music)): (
            hashlib.sha256(path.read_bytes()).hexdigest(),
            path.stat().st_mtime_ns,
        )
        for path in sorted(music.rglob("*"))
        if path.is_file()
    }


#: Audit events, process-wide, recorded only while ``_file_access`` is active.
_WATCHED: list[tuple[str, list[str]]] = []


def _audit(event: str, args: tuple[Any, ...]) -> None:
    if not _WATCHED or not (event == "open" or event.startswith(("os.", "shutil."))):
        return
    root, seen = _WATCHED[0]
    if any(str(arg).startswith(root) for arg in args):
        seen.append(f"{event} {args[0]}")


@contextmanager
def _file_access(root: Path) -> Iterator[list[str]]:
    """Every open, rename, removal or metadata change attempted under ``root``.

    Catches the attempt itself, which unchanged bytes and a read-only mode do not.
    """
    seen: list[str] = []
    _WATCHED.append((str(root), seen))
    try:
        yield seen
    finally:
        _WATCHED.clear()


sys.addaudithook(_audit)


def _observed(engine: Engine) -> dict[str, list[str]]:
    with engine.connect() as connection:
        return {
            table: sorted(
                str(row)
                for row in connection.execute(text(f'SELECT t::text FROM "{table}" t'))  # noqa: S608
            )
            for table in Base.metadata.tables
            if table not in WRITTEN_BY_SIMULATION
        }


def _proposals(factory: sessionmaker[Any]) -> dict[Any, tuple[str, str, str]]:
    """Every row, drafts and stale included, so a duplicate cannot hide."""
    with factory() as session:
        return {
            a.id: (a.status, a.action_key, a.type) for a in session.scalars(select(Action)).all()
        }


@pytest.fixture(scope="module")
def simulated(
    test_database_url: str, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[dict[str, Any]]:
    music = tmp_path_factory.mktemp("music")
    shutil.copytree(FIXTURES / "music" / DUP, music / DUP)
    shutil.copytree(FIXTURES / "planning" / BLANKS, music / BLANKS)
    settings = load_settings(
        _env_file=None,
        DATABASE_URL=test_database_url,
        TRACKLEDGER_MUSIC_DIR=str(music),
        TRACKLEDGER_ASSETS_DIR=str(tmp_path_factory.mktemp("assets")),
        TRACKLEDGER_OWNER_USERNAME="owner",
        TRACKLEDGER_OWNER_PASSWORD=PASSWORD,
        TRACKLEDGER_ALLOW_INSECURE_COOKIES="true",
    )
    engine = create_database_engine(settings)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    alembic_command.upgrade(alembic_config(test_database_url), "head")
    factory = sessionmaker(engine, expire_on_commit=False, autoflush=False)
    with factory.begin() as session:
        library = Library(name="Fixtures", root_path=str(music))
        session.add(library)
        session.flush()
        ensure_policies(session, library, settings)
        library_id = library.id
    Scanner(factory, assets_dir=Path(settings.assets_dir)).scan(library_id, mode=ScanMode.FULL)
    AnalysisEngine(factory, settings).run(library_id, mode="full")

    files_before, observed_before = _source_files(music), _observed(engine)
    first = run_simulation(factory, settings, library_id)
    after_first = _proposals(factory)
    second = run_simulation(factory, settings, library_id)

    yield {
        "engine": engine,
        "settings": settings,
        "factory": factory,
        "music": music,
        "first": first,
        "second": second,
        "after_first": after_first,
        "after_second": _proposals(factory),
        "files_before": files_before,
        "files_after": _source_files(music),
        "observed_before": observed_before,
        "observed_after": _observed(engine),
    }
    engine.dispose()


def test_the_proposals_match_the_documented_results(simulated: dict[str, Any]) -> None:
    donor = ID3(simulated["music"] / BLANKS / "donor-house.mp3")  # type: ignore[no-untyped-call]
    cover = hashlib.sha256(donor.getall("APIC")[0].data).hexdigest()  # type: ignore[no-untyped-call]

    with simulated["factory"]() as session:
        paths = dict(session.execute(select(File.id, File.relative_path)).all())
        actual = [
            (
                a.type,
                paths[a.target_file_id],
                paths[a.counterpart_file_id],
                change["field"],
                change["before"],
                "<cover>" if change["after"] == cover else change["after"],
            )
            for a in session.scalars(select(Action).where(Action.status == "proposed"))
            for change in a.changes
        ]
        run = session.get(SimulationRun, simulated["first"].run_id)
        assert run is not None

    assert sorted(actual, key=str) == sorted(EXPECTED, key=str)
    assert run.held == {}
    assert simulated["first"].counters["sets_considered"] == 7
    assert simulated["first"].counters["conflicts"] == 1


def test_a_second_run_adds_no_proposal_and_keeps_every_id(simulated: dict[str, Any]) -> None:
    first, second = simulated["first"].counters, simulated["second"].counters

    assert simulated["after_second"] == simulated["after_first"]
    assert len(simulated["after_first"]) == len(EXPECTED)
    assert (first["proposals_current"], second["proposals_current"]) == (15, 15)
    assert (first["proposals_created"], second["proposals_created"]) == (15, 0)
    assert second["proposals_reused"] == 15
    assert second["proposals_superseded"] == second["proposals_withdrawn"] == 0


def test_observed_state_and_evidence_are_unchanged(simulated: dict[str, Any]) -> None:
    before = simulated["observed_before"]
    # Guards the comparison against passing on empty tables.
    assert all(before[t] for t in ("file_tags", "file_evidence", "keeper_recommendation"))
    assert simulated["observed_after"] == before


def test_the_source_files_are_not_touched(simulated: dict[str, Any]) -> None:
    assert simulated["files_after"] == simulated["files_before"]


def test_approving_and_batching_touch_no_file_on_a_read_only_library(
    simulated: dict[str, Any],
) -> None:
    from trackledger.api.app import create_app

    music: Path = simulated["music"]
    paths = [music, *music.rglob("*")]
    modes = {path: path.stat().st_mode for path in paths}
    app = create_app(simulated["settings"], engine=simulated["engine"])
    for path, mode in modes.items():
        path.chmod(mode & ~0o222)
    try:
        with TestClient(app) as client, _file_access(music) as touched:
            client.post("/api/v1/auth/login", json={"username": "owner", "password": PASSWORD})
            request = {
                "verb": "approve",
                "type": "quarantine_file",
                "evidence_classes": ["bytes", "payload", "decoded"],
            }
            preview = client.post("/api/v1/actions/decisions/previews", json=request).json()
            confirmed = client.post(
                f"/api/v1/actions/decisions/previews/{preview['id']}/confirm",
                json={"expected_count": preview["eligible"]},
            ).json()
            (year,) = client.get("/api/v1/actions", params={"facet": "release"}).json()["actions"]
            single = client.post(
                f"/api/v1/actions/{year['id']}/decision", json={"verdict": "approved"}
            )
            revoked = client.post(f"/api/v1/actions/{year['id']}/decision/revoke")
            batch = client.post("/api/v1/batches").json()
            url = f"/api/v1/batches/{batch['id']}"
            client.get(f"{url}/operations")
            client.get(f"{url}/changes")
            done = client.post(f"{url}/confirm", json={"manifest_hash": batch["manifest_hash"]})
            withdrawn = client.post(f"{url}/withdraw")
        # A control, so that an empty record above means something.
        with _file_access(music) as control:
            files_after = _source_files(music)
    finally:
        for path, mode in modes.items():
            path.chmod(mode)

    assert (confirmed["applied"], confirmed["skipped"]) == (10, 0)
    assert {n["code"]: n["count"] for n in preview["notices"]} == {"dependency_undecided": 2}
    assert (single.status_code, revoked.status_code) == (200, 200)
    # Two of the ten removals wait for tag edits nobody has approved.
    assert batch["operation_count"] == 8
    assert (done.json()["state"], withdrawn.json()["state"]) == ("confirmed", "withdrawn")
    assert control and touched == []
    assert files_after == simulated["files_before"]


def test_a_removal_waits_for_what_is_taken_from_that_copy(simulated: dict[str, Any]) -> None:
    with simulated["factory"]() as session:
        paths = dict(session.execute(select(File.id, File.relative_path)).all())
        actions = {a.id: a for a in session.scalars(select(Action))}
        edges = session.scalars(select(ActionDependency)).all()

    needed: dict[str, list[str]] = {}
    for edge in edges:
        successor = paths[actions[edge.successor_id].target_file_id]
        needed.setdefault(successor, []).append(actions[edge.predecessor_id].facet)
    assert {path: sorted(facets) for path, facets in needed.items()} == {
        f"{BLANKS}/donor-house.mp3": ["artwork", "bpm", "genre", "release"],
        f"{BLANKS}/donor-techno.mp3": ["genre"],
    }


def test_a_conflict_names_every_competing_proposal(simulated: dict[str, Any]) -> None:
    """Both survive publication, and each one names the other."""
    from trackledger.api.app import create_app

    app = create_app(simulated["settings"], engine=simulated["engine"])
    with TestClient(app) as client:
        login = client.post("/api/v1/auth/login", json={"username": "owner", "password": PASSWORD})
        assert login.status_code == 200
        listed = client.get("/api/v1/actions", params={"has_conflict": True}).json()
        details = [client.get(f"/api/v1/actions/{a['id']}").json() for a in listed["actions"]]

    assert listed["total"] == 2
    for detail in details:
        (conflict,) = detail["conflicts"]
        assert conflict["kind"] == "competing_values"
        assert {c["id"] for c in conflict["competing"]} == {a["id"] for a in listed["actions"]}
        assert sorted(c["changes"][0]["after"] for c in conflict["competing"]) == [
            "House",
            "Techno",
        ]
