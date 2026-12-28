"""Remounting the library read-write, or back, is not an instruction (PRD PLAN-09, WORK-012).

The mount is faked at the one place the access mode is read, so nothing here is
made writable. The real remount of a running stack is the container audit's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import select

from tests.planning_catalogue import pair_of_copies
from tests.test_batches import approve_all, assemble, confirm, count, read, stored
from tests.test_planning_decisions import signed_in, standing
from trackledger.jobs import probes
from trackledger.jobs.worker import Worker
from trackledger.persistence.catalogue import Library
from trackledger.persistence.library import ensure_library
from trackledger.persistence.models import Job
from trackledger.persistence.planning import ActionDecision, Policy
from trackledger.planning.policies import ensure_policies
from trackledger.planning.rules import default_template

if TYPE_CHECKING:
    from pathlib import Path

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration


def test_access_mode_changes_keep_approvals_and_start_nothing(
    catalogue: Catalogue, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mounted = {"options": "ro"}
    monkeypatch.setattr(probes, "read_mount_options", lambda _path: mounted["options"])
    settings = catalogue.settings.model_copy(update={"music_dir": tmp_path, "assets_dir": tmp_path})
    catalogue.settings = settings
    with catalogue.factory.begin() as session:
        ensure_library(session, settings)
    pair_of_copies(catalogue)
    catalogue.run()
    approve_all(catalogue)

    with signed_in(catalogue) as client:
        batch = assemble(client)
        assert confirm(client, batch).status_code == 200
        saved = client.put(
            "/api/v1/naming/template",
            json={"template": default_template(), "expected_version": 1},
        )
        assert saved.status_code == 200, saved.text

    def state() -> tuple[Any, ...]:
        with catalogue.factory() as session:
            table = ActionDecision.__table__
            decisions = [tuple(r) for r in session.execute(select(table).order_by(table.c.id))]
            rules = sorted(
                (p.kind, p.version, p.rules_hash) for p in session.scalars(select(Policy))
            )
        return (
            decisions,
            standing(catalogue),
            catalogue.published(),
            stored(catalogue),
            rules,
            count(catalogue, Job),
        )

    before = state()
    for options, mode in (("rw", "read_write"), ("ro", "read_only")):
        mounted["options"] = options
        # A redeployment: the migration task, then each worker's first heartbeat
        # and housekeeping, then the owner looking around.
        with catalogue.factory.begin() as session:
            library = ensure_library(session, settings)
            ensure_policies(session, session.get_one(Library, library.id), settings)
        for pool in ("analysis", "media", "metadata"):
            worker = Worker(settings, pool, engine=catalogue.engine)
            worker._heartbeat()
            worker._maintain()
            assert not worker._run_one(), "something was queued"
        with signed_in(catalogue) as client:
            checks = {c["name"]: c for c in read(client, "/system/status")["checks"]}
            assert checks["music_mount"]["detail"]["access_mode"] == mode
            assert read(client, f"/batches/{batch['id']}")["state"] == "confirmed"
            assert read(client, f"/batches/{batch['id']}/changes")["still_matches"]
            read(client, "/workspace")
            assert read(client, "/naming/template")["version"] == 2

        assert state() == before, mode
