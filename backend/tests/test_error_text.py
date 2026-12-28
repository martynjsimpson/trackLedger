"""Stored error text must not carry a password or a host path to the browser (WORK-050)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.test_planning_decisions import signed_in
from trackledger.persistence.analysis import AnalysisRun
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import ScanRun
from trackledger.persistence.planning import SimulationRun

if TYPE_CHECKING:
    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

LEAK = "postgresql://trackledger:hunter2@db/trackledger refused; see /srv/private/notes.txt"


@pytest.mark.parametrize(
    "path",
    [
        "/analysis/status",
        "/analysis/runs",
        "/catalogue/scans",
        "/catalogue/overview",
        "/simulations",
    ],
)
def test_run_errors_are_shown_without_secrets_or_host_paths(
    catalogue: Catalogue, path: str
) -> None:
    now = utc_now()
    common = {"library_id": catalogue.library_id, "error": LEAK, "started_at": now}
    with catalogue.factory.begin() as session:
        session.add(ScanRun(mode="full", status="failed", finished_at=now, **common))
        session.add(AnalysisRun(mode="full", status="failed", finished_at=now, **common))
        session.add(
            SimulationRun(status="failed", evaluator_version="2", finished_at=now, **common)
        )

    with signed_in(catalogue) as client:
        response = client.get(f"/api/v1{path}")

    assert response.status_code == 200, response.text
    assert "refused" in response.text
    assert "hunter2" not in response.text
    assert "/srv/private" not in response.text
