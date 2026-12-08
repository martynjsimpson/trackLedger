"""The status and readiness endpoints, and the API's error contract.

Release 0.1 shipped the API with no automated tests and verified it by hand. What
that left unexercised was every path where something was *wrong*: the status page
exists to say which part of a broken stack is broken, so a probe that only ever
ran in the all-healthy case had never been shown to do its job. The one defect the
hand verification missed (the session dependency being read as a query parameter)
is the kind of thing a single request-level test catches at once.

These tests drive the real application through ``TestClient`` and the probes
directly. Nothing here writes to a music library: the music probe is substituted
with a constructed result, because the kernel's mount flags cannot be set from a
test and must never be changed on a real library to find out.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from trackledger.api import status as status_module
from trackledger.api.app import API_PREFIX, create_app
from trackledger.api.status import (
    CheckState,
    _check_music_mount,
    _worst,
    assemble_status,
)
from trackledger.config import load_settings
from trackledger.jobs import queue
from trackledger.jobs.probes import LibraryAccessMode, MusicProbe
from trackledger.persistence.models import WORKER_POOLS, WorkerHeartbeat

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

OWNER = "status-owner"
PASSWORD = "a-sufficiently-long-test-password"


def _settings(database_url: str | None = None, **overrides: object) -> Settings:
    base: dict[str, object] = {
        "_env_file": None,
        "TRACKLEDGER_OWNER_USERNAME": OWNER,
        "TRACKLEDGER_OWNER_PASSWORD": PASSWORD,
        "TRACKLEDGER_ALLOW_INSECURE_COOKIES": "true",
    }
    if database_url is None:
        base["DB_PASSWORD"] = "unused-no-connection-is-made"
    else:
        base["DATABASE_URL"] = database_url
    base.update(overrides)
    return load_settings(**base)


def _unreachable_engine() -> Engine:
    """An engine pointing at a port nothing listens on, so every probe fails fast."""
    return create_engine("postgresql+psycopg://u:p@127.0.0.1:1/none", poolclass=NullPool)


def _login(client: TestClient) -> None:
    response = client.post(
        f"{API_PREFIX}/auth/login", json={"username": OWNER, "password": PASSWORD}
    )
    assert response.status_code == 200


def _probe(**overrides: Any) -> MusicProbe:
    fields: dict[str, Any] = {
        "path": "/music",
        "exists": True,
        "is_directory": True,
        "readable": True,
        "access_mode": LibraryAccessMode.READ_ONLY,
    }
    fields.update(overrides)
    return MusicProbe(**fields)


# ---------------------------------------------------------------------------
# Aggregation and the music mount verdict (no database)
# ---------------------------------------------------------------------------


class TestOverallStateAggregation:
    """Failed dominates degraded dominates unknown dominates ok."""

    @pytest.mark.parametrize(
        ("states", "expected"),
        [
            ([CheckState.OK, CheckState.OK], CheckState.OK),
            ([CheckState.OK, CheckState.UNKNOWN], CheckState.UNKNOWN),
            ([CheckState.UNKNOWN, CheckState.DEGRADED, CheckState.OK], CheckState.DEGRADED),
            ([CheckState.DEGRADED, CheckState.FAILED, CheckState.UNKNOWN], CheckState.FAILED),
            ([CheckState.FAILED, CheckState.OK], CheckState.FAILED),
        ],
    )
    def test_the_worst_state_wins(self, states: list[CheckState], expected: CheckState) -> None:
        assert _worst(states) is expected

    def test_order_does_not_matter(self) -> None:
        states = [CheckState.UNKNOWN, CheckState.FAILED, CheckState.OK, CheckState.DEGRADED]
        assert _worst(states) is _worst(list(reversed(states))) is CheckState.FAILED

    def test_unknown_is_never_reported_as_ok(self) -> None:
        """PRD §4: a stack with an unmeasurable component is not healthy."""
        assert _worst([CheckState.OK, CheckState.OK, CheckState.UNKNOWN]) is not CheckState.OK


class TestMusicMountVerdict:
    """The access mode is detected from kernel flags; the verdict is applied here."""

    def _verdict(self, monkeypatch: pytest.MonkeyPatch, probe: MusicProbe) -> Any:
        monkeypatch.setattr(status_module, "probe_music_mount", lambda _path: probe)
        return _check_music_mount(_settings())

    def test_a_read_only_mount_is_ok(self, monkeypatch: pytest.MonkeyPatch) -> None:
        check = self._verdict(monkeypatch, _probe())
        assert check.state is CheckState.OK
        assert check.detail["access_mode"] == "read_only"
        assert check.detail["required_access_mode"] == "read_only"

    def test_a_writable_mount_fails_and_says_how_to_fix_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The condition the release gate exists to catch."""
        check = self._verdict(monkeypatch, _probe(access_mode=LibraryAccessMode.READ_WRITE))
        assert check.state is CheckState.FAILED
        assert "READ-WRITE" in check.summary
        assert ":ro" in check.summary

    def test_an_undeterminable_mode_is_unknown_not_a_pass(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        check = self._verdict(monkeypatch, _probe(access_mode=LibraryAccessMode.UNKNOWN))
        assert check.state is CheckState.UNKNOWN

    def test_a_missing_directory_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        check = self._verdict(
            monkeypatch,
            _probe(exists=False, is_directory=False, readable=False),
        )
        assert check.state is CheckState.FAILED
        assert "not mounted" in check.summary

    def test_an_unreadable_directory_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        check = self._verdict(monkeypatch, _probe(readable=False))
        assert check.state is CheckState.FAILED
        assert "not readable" in check.summary

    def test_a_writable_mount_makes_the_whole_report_failed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """What turns the smoke gate red and blocks publication."""
        monkeypatch.setattr(
            status_module,
            "probe_music_mount",
            lambda _path: _probe(access_mode=LibraryAccessMode.READ_WRITE),
        )
        report = assemble_status(_settings(), _unreachable_engine(), None)
        music = report.check("music_mount")
        assert music is not None
        assert music.state is CheckState.FAILED
        assert report.state is CheckState.FAILED


# ---------------------------------------------------------------------------
# A database that is not there (no database needed: that is the point)
# ---------------------------------------------------------------------------


class TestWithTheDatabaseDown:
    def test_ready_says_503_and_why(self) -> None:
        with TestClient(create_app(_settings(), engine=_unreachable_engine())) as client:
            response = client.get(f"{API_PREFIX}/ready")
        assert response.status_code == 503
        assert response.json() == {"ready": False, "reason": "database_unreachable"}

    def test_health_still_answers(self) -> None:
        """Liveness must not depend on the database, or an outage becomes a restart loop."""
        with TestClient(create_app(_settings(), engine=_unreachable_engine())) as client:
            assert client.get(f"{API_PREFIX}/health").status_code == 200

    def test_status_degrades_instead_of_returning_500(self) -> None:
        with TestClient(create_app(_settings(), engine=_unreachable_engine())) as client:
            _login(client)
            response = client.get(f"{API_PREFIX}/system/status")

        assert response.status_code == 200
        body = response.json()
        checks = {check["name"]: check for check in body["checks"]}
        assert checks["database"]["state"] == "failed"
        # Everything that needs the database says so, rather than vanishing.
        for name in ("migrations", "workers", "installation", "assets_storage"):
            assert checks[name]["state"] == "unknown", name
            assert "database is unreachable" in checks[name]["summary"]
        assert body["state"] == "failed"

    def test_the_failure_response_carries_no_credential(self) -> None:
        settings = _settings(DB_PASSWORD="hunter2-database-secret")
        with TestClient(create_app(settings, engine=_unreachable_engine())) as client:
            _login(client)
            body = client.get(f"{API_PREFIX}/system/status").text
            ready = client.get(f"{API_PREFIX}/ready").text
        assert "hunter2-database-secret" not in body + ready
        assert PASSWORD not in body + ready


# ---------------------------------------------------------------------------
# Correlation IDs and the unhandled-exception handler
# ---------------------------------------------------------------------------


class TestCorrelationAndErrors:
    def test_a_supplied_correlation_id_is_propagated(self) -> None:
        with TestClient(create_app(_settings(), engine=_unreachable_engine())) as client:
            response = client.get(f"{API_PREFIX}/health", headers={"x-correlation-id": "abc-123"})
        assert response.headers["x-correlation-id"] == "abc-123"

    def test_one_is_generated_when_none_is_supplied(self) -> None:
        with TestClient(create_app(_settings(), engine=_unreachable_engine())) as client:
            first = client.get(f"{API_PREFIX}/health").headers["x-correlation-id"]
            second = client.get(f"{API_PREFIX}/health").headers["x-correlation-id"]
        assert re.fullmatch(r"[0-9a-f]{16}", first)
        assert first != second

    def test_a_structured_error_carries_the_same_id(self) -> None:
        with TestClient(create_app(_settings(), engine=_unreachable_engine())) as client:
            response = client.get(f"{API_PREFIX}/jobs", headers={"x-correlation-id": "trace-7"})
        assert response.status_code == 401
        assert response.json()["correlation_id"] == "trace-7"

    def test_an_unhandled_exception_returns_a_generic_body_and_leaks_nothing(self) -> None:
        """The exception text could hold a DSN; a response body is not redacted."""
        app = create_app(_settings(), engine=_unreachable_engine())
        leak = "postgresql://trackledger:hunter2-in-a-traceback@db.internal/prod"

        def explode() -> None:
            raise RuntimeError(f"connection failed: {leak}")

        _add_route(app, "/__boom", explode)

        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/__boom", headers={"x-correlation-id": "trace-9"})

        assert response.status_code == 500
        body = response.json()
        assert body["code"] == "internal_error"
        assert body["correlation_id"] == "trace-9"
        assert "hunter2" not in response.text
        assert "RuntimeError" not in response.text
        assert "db.internal" not in response.text

    def test_a_string_http_error_keeps_its_message(self) -> None:
        with TestClient(create_app(_settings(), engine=_unreachable_engine())) as client:
            body = client.get(f"{API_PREFIX}/jobs").json()
        assert body["code"] == "http_401"
        assert isinstance(body["message"], str)


def _add_route(app: FastAPI, path: str, endpoint: Any) -> None:
    app.add_api_route(path, endpoint, methods=["GET"])


# ---------------------------------------------------------------------------
# Probes that read the database
# ---------------------------------------------------------------------------


@pytest.fixture
def stack(migrated_engine: Engine, test_database_url: str, tmp_path: Path) -> dict[str, Any]:
    assets = tmp_path / "assets"
    assets.mkdir()
    music = tmp_path / "music"
    music.mkdir()
    settings = _settings(
        test_database_url,
        TRACKLEDGER_ASSETS_DIR=str(assets),
        TRACKLEDGER_MUSIC_DIR=str(music),
        TRACKLEDGER_WORKER_HEARTBEAT_STALE_SECONDS="45",
    )
    return {"engine": migrated_engine, "settings": settings, "assets": assets}


def _heartbeat(
    session: Session,
    pool: str,
    *,
    assets: dict[str, Any] | None = None,
    age_seconds: float = 0.0,
) -> None:
    queue.record_heartbeat(
        session,
        worker_id=uuid4(),
        pool=pool,
        hostname="test",
        pid=1,
        version="test",
        probes={"assets": assets} if assets is not None else None,
    )
    session.flush()
    if age_seconds:
        # The database clock stamps freshness, so ageing a row means moving it.
        session.execute(
            update(WorkerHeartbeat)
            .where(WorkerHeartbeat.pool == pool)
            .values(last_seen_at=text(f"now() - make_interval(secs => {float(age_seconds)})"))
        )
        session.flush()


def _all_pools_alive(session: Session, assets: dict[str, Any] | None = None) -> None:
    for pool in WORKER_POOLS:
        _heartbeat(session, pool, assets=assets if pool != "media" else None)


@pytest.mark.integration
class TestReadiness:
    def test_ready_when_the_schema_is_current(self, stack: dict[str, Any]) -> None:
        with TestClient(create_app(stack["settings"], engine=stack["engine"])) as client:
            response = client.get(f"{API_PREFIX}/ready")
        assert response.status_code == 200
        assert response.json()["ready"] is True

    def test_503_while_migrations_have_not_run(
        self, clean_engine: Engine, test_database_url: str
    ) -> None:
        """Verified by hand only for the ready case until now."""
        with TestClient(create_app(_settings(test_database_url), engine=clean_engine)) as client:
            response = client.get(f"{API_PREFIX}/ready")
        assert response.status_code == 503
        body = response.json()
        assert body["ready"] is False
        assert body["reason"] == "migrations_not_current"
        assert body["migration_state"] == "not_initialised"

    def test_503_when_the_database_is_behind(self, stack: dict[str, Any]) -> None:
        """A pending migration: the revision is one this build knows, but not its head."""
        from trackledger.persistence.schema import expected_head

        with stack["engine"].begin() as connection:
            first = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert first == expected_head()
            connection.execute(text("UPDATE alembic_version SET version_num = '0001'"))

        with TestClient(create_app(stack["settings"], engine=stack["engine"])) as client:
            response = client.get(f"{API_PREFIX}/ready")
        assert response.status_code == 503
        assert response.json()["migration_state"] == "pending"

    def test_503_when_the_database_is_ahead_of_this_build(self, stack: dict[str, Any]) -> None:
        with stack["engine"].begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num = 'from_the_future'"))

        with TestClient(create_app(stack["settings"], engine=stack["engine"])) as client:
            response = client.get(f"{API_PREFIX}/ready")
            _login(client)
            status = client.get(f"{API_PREFIX}/system/status").json()

        assert response.status_code == 503
        assert response.json()["migration_state"] == "ahead"
        migrations = next(c for c in status["checks"] if c["name"] == "migrations")
        assert migrations["state"] == "failed"
        assert status["state"] == "failed"


@pytest.mark.integration
class TestWorkerLiveness:
    def test_a_pool_with_no_worker_fails_the_check(
        self, stack: dict[str, Any], db_session: Session
    ) -> None:
        for pool in ("analysis", "metadata"):
            _heartbeat(db_session, pool)

        report = assemble_status(stack["settings"], stack["engine"], db_session)

        workers = report.check("workers")
        assert workers is not None
        assert workers.state is CheckState.FAILED
        assert workers.summary == "No live worker in: media."
        assert workers.detail["pools"]["media"]["present"] is False

    def test_stale_is_told_apart_from_absent(
        self, stack: dict[str, Any], db_session: Session
    ) -> None:
        """Both fail the check, but the operator needs to know which it is."""
        _heartbeat(db_session, "analysis")
        _heartbeat(db_session, "metadata")
        _heartbeat(db_session, "media", age_seconds=600)

        report = assemble_status(stack["settings"], stack["engine"], db_session)

        workers = report.check("workers")
        assert workers is not None
        assert workers.state is CheckState.FAILED
        media = workers.detail["pools"]["media"]
        assert media["present"] is True
        assert media["live"] == 0
        assert media["stale"] == 1
        assert media["youngest_age_seconds"] >= 600

    def test_every_pool_live_is_ok(self, stack: dict[str, Any], db_session: Session) -> None:
        _all_pools_alive(db_session)
        report = assemble_status(stack["settings"], stack["engine"], db_session)
        workers = report.check("workers")
        assert workers is not None
        assert workers.state is CheckState.OK
        assert all(entry["live"] == 1 for entry in workers.detail["pools"].values())

    def test_a_live_worker_beside_a_stale_one_keeps_the_pool_live(
        self, stack: dict[str, Any], db_session: Session
    ) -> None:
        """A redeployment leaves a dead worker's row behind; the pool is still served."""
        _all_pools_alive(db_session)
        queue.record_heartbeat(
            db_session,
            worker_id=uuid4(),
            pool="analysis",
            hostname="old",
            pid=2,
            version="old",
            probes=None,
        )
        db_session.flush()
        db_session.execute(
            update(WorkerHeartbeat)
            .where(WorkerHeartbeat.hostname == "old")
            .values(last_seen_at=text("now() - interval '1 hour'"))
        )
        db_session.flush()

        report = assemble_status(stack["settings"], stack["engine"], db_session)
        workers = report.check("workers")
        assert workers is not None
        assert workers.state is CheckState.OK
        analysis = workers.detail["pools"]["analysis"]
        assert (analysis["live"], analysis["stale"]) == (1, 1)


@pytest.mark.integration
class TestAssetsStorage:
    """The API cannot prove assets are writable; it relays what a worker proved."""

    def _check(self, stack: dict[str, Any], session: Session) -> Any:
        report = assemble_status(stack["settings"], stack["engine"], session)
        check = report.check("assets_storage")
        assert check is not None
        return check

    def test_unknown_until_a_worker_has_reported(
        self, stack: dict[str, Any], db_session: Session
    ) -> None:
        check = self._check(stack, db_session)
        assert check.state is CheckState.UNKNOWN
        assert check.detail["worker_probe"] is None
        assert check.detail["api_readable"] is True

    def test_ok_once_a_worker_reports_it_writable(
        self, stack: dict[str, Any], db_session: Session
    ) -> None:
        _all_pools_alive(db_session, assets={"writable": True})
        assert self._check(stack, db_session).state is CheckState.OK

    def test_failed_when_a_worker_reports_it_unwritable(
        self, stack: dict[str, Any], db_session: Session
    ) -> None:
        _all_pools_alive(db_session, assets={"writable": False, "error": "EROFS"})
        check = self._check(stack, db_session)
        assert check.state is CheckState.FAILED
        assert "cannot write" in check.summary

    def test_the_media_pool_is_not_asked_about_assets(
        self, stack: dict[str, Any], db_session: Session
    ) -> None:
        """Its heartbeat carries no assets probe; it must not read as 'unwritable'."""
        _heartbeat(db_session, "media", assets={"writable": False})
        assert self._check(stack, db_session).state is CheckState.UNKNOWN

    def test_failed_when_the_directory_is_not_mounted(
        self, stack: dict[str, Any], db_session: Session
    ) -> None:
        stack["assets"].rmdir()
        _all_pools_alive(db_session, assets={"writable": True})
        check = self._check(stack, db_session)
        assert check.state is CheckState.FAILED
        assert "not mounted" in check.summary

    def test_a_failing_check_makes_the_overall_state_failed(
        self, stack: dict[str, Any], db_session: Session
    ) -> None:
        _all_pools_alive(db_session, assets={"writable": False})
        report = assemble_status(stack["settings"], stack["engine"], db_session)
        assert report.state is CheckState.FAILED


@pytest.mark.integration
class TestStatusOverHttp:
    def test_every_probe_reports_and_nothing_secret_or_host_specific_does(
        self, stack: dict[str, Any], test_database_url: str
    ) -> None:
        with TestClient(create_app(stack["settings"], engine=stack["engine"])) as client:
            _login(client)
            response = client.get(f"{API_PREFIX}/system/status")
        assert response.status_code == 200
        body = response.json()
        assert [c["name"] for c in body["checks"]] == [
            "database",
            "migrations",
            "workers",
            "installation",
            "assets_storage",
            "music_mount",
        ]
        assert PASSWORD not in response.text
        # The database URL is shown, with its password replaced.
        database_password = make_url(test_database_url).password
        assert database_password
        assert database_password not in response.text
        assert "REDACTED" in response.text
        # With no workers running, an honest report is not a healthy one.
        assert body["state"] != "ok"

    def test_the_state_is_the_worst_of_the_checks(self, stack: dict[str, Any]) -> None:
        with TestClient(create_app(stack["settings"], engine=stack["engine"])) as client:
            _login(client)
            body = client.get(f"{API_PREFIX}/system/status").json()
        states = {c["state"] for c in body["checks"]}
        assert "failed" in states  # no worker is running in this test
        assert body["state"] == "failed"


@pytest.mark.integration
class TestJobListBound:
    @pytest.fixture
    def many_jobs(self, stack: dict[str, Any]) -> dict[str, Any]:
        with Session(stack["engine"]) as session, session.begin():
            for _ in range(105):
                queue.enqueue(session, kind="synthetic_noop", pool="analysis")
        return stack

    def _count(self, stack: dict[str, Any], limit: int | None) -> int:
        suffix = "" if limit is None else f"?limit={limit}"
        with TestClient(create_app(stack["settings"], engine=stack["engine"])) as client:
            _login(client)
            response = client.get(f"{API_PREFIX}/jobs{suffix}")
        assert response.status_code == 200
        return len(response.json()["jobs"])

    def test_the_default_is_twenty(self, many_jobs: dict[str, Any]) -> None:
        assert self._count(many_jobs, None) == 20

    def test_a_limit_is_honoured(self, many_jobs: dict[str, Any]) -> None:
        assert self._count(many_jobs, 7) == 7

    def test_an_enormous_limit_is_clamped_to_one_hundred(self, many_jobs: dict[str, Any]) -> None:
        assert self._count(many_jobs, 100_000) == 100

    @pytest.mark.parametrize("limit", [0, -5])
    def test_a_non_positive_limit_returns_one_job_not_all_of_them(
        self, many_jobs: dict[str, Any], limit: int
    ) -> None:
        assert self._count(many_jobs, limit) == 1
