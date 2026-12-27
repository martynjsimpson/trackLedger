"""A request the database stops for taking too long (WORK-058)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.planning_catalogue import PASSWORD
from trackledger.api.app import create_app
from trackledger.persistence.engine import create_database_engine

if TYPE_CHECKING:
    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration


def test_an_over_long_request_says_so_and_leaves_no_lock(catalogue: Catalogue) -> None:
    engine = create_database_engine(catalogue.settings, statement_timeout_ms=500)
    held = text(
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND database = "
        "(SELECT oid FROM pg_database WHERE datname = current_database())"
    )
    try:
        with TestClient(create_app(catalogue.settings, engine=engine)) as client:
            client.post("/api/v1/auth/login", json={"username": "owner", "password": PASSWORD})
            with catalogue.engine.connect() as blocker:
                # Lets the route read and take its admission lock, then stalls its insert.
                blocker.execute(text("LOCK TABLE job IN SHARE MODE"))
                stopped = client.post("/api/v1/simulations")
                left = blocker.execute(held).scalar_one()
                blocker.rollback()

            assert stopped.status_code == 503, stopped.text
            assert stopped.json()["code"] == "database_timeout"
            assert left == 0
            assert client.post("/api/v1/simulations").status_code == 202
    finally:
        engine.dispose()
