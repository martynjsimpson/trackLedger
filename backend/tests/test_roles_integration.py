"""Integration tests for least-privilege database roles.

Closes technical debt D1 and known issue K8 from release 0.1, where a single
shared role meant the API could execute DDL.

These ask **PostgreSQL** what each role can do, rather than checking that the
right GRANT statements were issued. The distinction matters: a grant that looks
correct but is overridden elsewhere would pass the second kind of test and fail
in production.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import sessionmaker

from tests.planning_catalogue import PASSWORD, pair_of_copies
from trackledger.api.app import create_app
from trackledger.config import ConfigurationError
from trackledger.jobs.worker import Worker
from trackledger.persistence.planning import DecisionVerb, Verdict
from trackledger.persistence.roles import ensure_roles
from trackledger.planning.batches import assemble, prune_discarded
from trackledger.planning.decisions import confirm_preview, create_preview, decide, revoke
from trackledger.planning.previews import prune_path_previews
from trackledger.planning.rules import default_template

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from tests.planning_catalogue import Catalogue
    from trackledger.config import Settings

pytestmark = pytest.mark.integration

API_PASSWORD = "test-api-password"
WORKER_PASSWORD = "test-worker-password"


@pytest.fixture
def role_settings(integration_settings: Settings) -> Settings:
    return integration_settings.model_copy(
        update={
            "db_api_password": _secret(API_PASSWORD),
            "db_worker_password": _secret(WORKER_PASSWORD),
        }
    )


def _secret(value: str) -> object:
    from pydantic import SecretStr

    return SecretStr(value)


def _connect_as(migrated_engine: Engine, user: str, password: str) -> Engine:
    """An engine connecting as ``user``, derived from the test database URL."""
    url = migrated_engine.url.set(username=user, password=password)
    return create_engine(
        url, poolclass=__import__("sqlalchemy.pool", fromlist=["NullPool"]).NullPool
    )


def _ensure_twice(engine: Engine, settings: Settings) -> None:
    """The second run is the one that would hand back a revoked privilege."""
    ensure_roles(engine, settings)
    ensure_roles(engine, settings)


class TestEnsureRoles:
    def test_reports_both_runtime_roles(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        """Roles are not dropped between tests.

        DROP ROLE is cluster-wide and fails while the role holds grants in any
        database, so tearing them down is unreliable and tests nothing. The
        function is idempotent by design, so this asserts the outcome shape
        rather than requiring a pristine cluster.
        """
        outcome = ensure_roles(migrated_engine, role_settings)
        assert set(outcome) == {"trackledger_api", "trackledger_worker"}
        assert set(outcome.values()) <= {"created", "password updated"}

    def test_is_idempotent(self, migrated_engine: Engine, role_settings: Settings) -> None:
        """Runs on every deployment, so a second run must be harmless."""
        ensure_roles(migrated_engine, role_settings)
        outcome = ensure_roles(migrated_engine, role_settings)
        assert set(outcome.values()) == {"password updated"}

    def test_requires_both_passwords(self, integration_settings: Settings) -> None:
        """The owner role is deliberately not a fallback."""
        settings = integration_settings.model_copy(update={"db_api_password": None})
        with pytest.raises(ConfigurationError, match="DB_API_PASSWORD"):
            settings.credentials_for("api")


class TestPrivilegesAreEnforced:
    """What PostgreSQL actually permits. The point of the whole exercise."""

    def test_api_role_cannot_execute_ddl(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        """D1/K8: in release 0.1 the API could create and drop tables."""
        ensure_roles(migrated_engine, role_settings)
        engine = _connect_as(migrated_engine, "trackledger_api", API_PASSWORD)
        try:
            with (
                engine.connect() as connection,
                pytest.raises(Exception, match="permission denied"),
            ):
                connection.execute(text("CREATE TABLE should_not_exist (id int)"))
        finally:
            engine.dispose()

    def test_api_role_can_decide_about_a_proposal_but_not_change_it(
        self, catalogue: Catalogue, role_settings: Settings
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        ensure_roles(catalogue.engine, role_settings)
        engine = _connect_as(catalogue.engine, "trackledger_api", API_PASSWORD)
        try:
            (action_id,) = catalogue.current().values()
            with sessionmaker(engine).begin() as session:
                decide(session, catalogue.library_id, action_id, Verdict.REJECTED)
                revoke(session, catalogue.library_id, action_id)
                preview = create_preview(
                    session,
                    catalogue.library_id,
                    verb=DecisionVerb.APPROVE,
                    action_type="quarantine_file",
                    evidence_classes=["payload"],
                )
                confirm_preview(session, catalogue.library_id, preview.id, 1)
            with (
                engine.connect() as connection,
                pytest.raises(ProgrammingError, match="permission denied"),
            ):
                connection.execute(text("UPDATE action SET status = 'stale'"))
        finally:
            engine.dispose()

    def test_the_api_role_can_take_a_batch_all_the_way_and_the_worker_can_prune(
        self, catalogue: Catalogue, role_settings: Settings
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        (action_id,) = catalogue.current().values()
        _ensure_twice(catalogue.engine, role_settings)
        api = _connect_as(catalogue.engine, "trackledger_api", API_PASSWORD)
        worker = _connect_as(catalogue.engine, "trackledger_worker", WORKER_PASSWORD)
        app = create_app(catalogue.settings, engine=api)
        try:
            with TestClient(app) as client:
                login = {"username": "owner", "password": PASSWORD}
                assert client.post("/api/v1/auth/login", json=login).status_code == 200
                decision = client.post(
                    f"/api/v1/actions/{action_id}/decision", json={"verdict": "approved"}
                )
                assert decision.status_code == 200
                assert client.get("/api/v1/batches/readiness").json()["can_assemble"]

                def assemble() -> tuple[str, dict[str, str]]:
                    response = client.post("/api/v1/batches")
                    assert response.status_code == 201, response.text
                    batch = response.json()
                    body = {"manifest_hash": batch["manifest_hash"]}
                    return f"/api/v1/batches/{batch['id']}", body

                url, body = assemble()
                for path in (url, f"{url}/operations", f"{url}/changes"):
                    assert client.get(path).status_code == 200, path
                assert client.post(f"{url}/confirm", json=body).json()["state"] == "confirmed"
                assert client.post(f"{url}/withdraw").json()["state"] == "withdrawn"
                discarded, _body = assemble()
                assert client.post(f"{discarded}/discard").json()["state"] == "discarded"
            with sessionmaker(worker).begin() as session:
                assert prune_discarded(session) == 1
        finally:
            api.dispose()
            worker.dispose()

    def test_only_the_api_role_may_turn_a_metadata_provider_on(
        self, catalogue: Catalogue, role_settings: Settings
    ) -> None:
        pair_of_copies(catalogue)
        _ensure_twice(catalogue.engine, role_settings)
        api = _connect_as(catalogue.engine, "trackledger_api", API_PASSWORD)
        worker = _connect_as(catalogue.engine, "trackledger_worker", WORKER_PASSWORD)
        app = create_app(catalogue.settings, engine=api)
        try:
            with TestClient(app) as client:
                login = {"username": "owner", "password": PASSWORD}
                assert client.post("/api/v1/auth/login", json=login).status_code == 200
                url = "/api/v1/metadata/providers/musicbrainz"
                for enabled in (True, False, True):
                    assert client.put(url, json={"enabled": enabled}).status_code == 200
                body = {"scope": "state", "state": "not_looked_up"}
                assert client.post("/api/v1/metadata/lookups", json=body).status_code == 202
            for statement in (
                "UPDATE provider_consent SET enabled = true",
                "DELETE FROM provider_consent",
            ):
                with (
                    worker.connect() as connection,
                    pytest.raises(ProgrammingError, match="permission denied"),
                ):
                    connection.execute(text(statement))
        finally:
            api.dispose()
            worker.dispose()

    def test_the_api_role_can_name_and_preview_but_change_neither_once_stored(
        self, catalogue: Catalogue, role_settings: Settings
    ) -> None:
        """Both are appended, never edited (ADR-0049, ADR-0051)."""
        pair_of_copies(catalogue)
        _ensure_twice(catalogue.engine, role_settings)
        api = _connect_as(catalogue.engine, "trackledger_api", API_PASSWORD)
        worker = _connect_as(catalogue.engine, "trackledger_worker", WORKER_PASSWORD)
        app = create_app(catalogue.settings, engine=api)
        try:
            with TestClient(app) as client:
                login = {"username": "owner", "password": PASSWORD}
                assert client.post("/api/v1/auth/login", json=login).status_code == 200
                body = {"template": default_template()}
                naming = "/api/v1/naming"
                assert client.post(f"{naming}/check", json=body).json()["valid"]
                saved = client.put(f"{naming}/template", json=body | {"expected_version": 1})
                assert saved.status_code == 200, saved.text
                for _ in range(2):
                    made = client.post(f"{naming}/previews", json=body)
                    assert made.status_code == 201, made.text
                for part in ("", "/files", "/clashes"):
                    url = f"{naming}/previews/{made.json()['id']}{part}"
                    assert client.get(url).status_code == 200, url
            tables = ("policy", "path_preview", "path_preview_item", "path_preview_clash")
            statements = [f"DELETE FROM {table}" for table in tables]  # noqa: S608
            statements += [
                "UPDATE policy SET version = version",
                "UPDATE path_preview SET created_at = now()",
                "UPDATE path_preview_item SET status = 'moves'",
                "UPDATE path_preview_clash SET member_count = 0",
            ]
            for statement in statements:
                with (
                    api.connect() as connection,
                    pytest.raises(ProgrammingError, match="permission denied"),
                ):
                    connection.execute(text(statement))
            with (
                worker.connect() as connection,
                pytest.raises(ProgrammingError, match="permission denied"),
            ):
                connection.execute(
                    text(
                        "INSERT INTO policy (id, library_id, kind, version, rules, rules_hash, "
                        "source) SELECT gen_random_uuid(), library_id, kind, version + 1, rules, "
                        "rules_hash, source FROM policy"
                    )
                )
            with sessionmaker(worker).begin() as session:
                assert prune_path_previews(session) == 1
        finally:
            api.dispose()
            worker.dispose()

    def test_the_database_refuses_every_other_way_to_make_or_change_a_batch(
        self, catalogue: Catalogue, role_settings: Settings
    ) -> None:
        """Only the owner's request confirms (ADR-0045)."""
        pair_of_copies(catalogue)
        catalogue.run()
        (action_id,) = catalogue.current().values()
        with catalogue.factory.begin() as session:
            decide(session, catalogue.library_id, action_id, Verdict.APPROVED)
            assemble(session, catalogue.library_id)
        _ensure_twice(catalogue.engine, role_settings)

        insert = "INSERT INTO batch (id, library_id, operation_count, manifest_hash{}) "
        values = f"VALUES (gen_random_uuid(), '{catalogue.library_id}', 1, 'x'{{}})"
        confirm = "UPDATE batch SET confirmed_at = now(), confirmed_by = 'x'"
        alter = "UPDATE batch_action SET position = position"
        remove = "DELETE FROM batch_action"
        rehash = "UPDATE batch SET manifest_hash = 'x'"
        denied = {
            ("trackledger_worker", WORKER_PASSWORD): [
                insert.format("") + values.format(""),
                confirm,
                rehash,
                "INSERT INTO batch_action SELECT * FROM batch_action",
                alter,
                remove,
            ],
            ("trackledger_api", API_PASSWORD): [
                insert.format(", confirmed_at, confirmed_by") + values.format(", now(), 'x'"),
                rehash,
                alter,
                remove,
                "DELETE FROM batch",
            ],
        }
        for (role, password), statements in denied.items():
            engine = _connect_as(catalogue.engine, role, password)
            try:
                for statement in statements:
                    with (
                        engine.connect() as connection,
                        pytest.raises(ProgrammingError, match="permission denied"),
                    ):
                        connection.execute(text(statement))
            finally:
                engine.dispose()

    def test_worker_role_cannot_execute_ddl(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        ensure_roles(migrated_engine, role_settings)
        engine = _connect_as(migrated_engine, "trackledger_worker", WORKER_PASSWORD)
        try:
            with (
                engine.connect() as connection,
                pytest.raises(ProgrammingError, match="must be owner"),
            ):
                connection.execute(text("DROP TABLE job"))
        finally:
            engine.dispose()

    def test_api_role_can_read_and_enqueue(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        ensure_roles(migrated_engine, role_settings)
        engine = _connect_as(migrated_engine, "trackledger_api", API_PASSWORD)
        try:
            with engine.begin() as connection:
                connection.execute(text("SELECT count(*) FROM job"))
                connection.execute(
                    text(
                        "INSERT INTO job (id, kind, pool, state, max_attempts) "
                        "VALUES (gen_random_uuid(), 'synthetic_noop', 'analysis', 'queued', 3)"
                    )
                )
        finally:
            engine.dispose()

    def test_api_role_cannot_modify_the_installation_marker(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        """The persistence proof must not be rewritable by the web-facing role."""
        ensure_roles(migrated_engine, role_settings)
        engine = _connect_as(migrated_engine, "trackledger_api", API_PASSWORD)
        try:
            with (
                engine.connect() as connection,
                pytest.raises(Exception, match="permission denied"),
            ):
                connection.execute(
                    text("UPDATE deployment_marker SET created_by_version = 'tampered'")
                )
        finally:
            engine.dispose()

    def test_worker_role_can_write_operational_data(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        ensure_roles(migrated_engine, role_settings)
        engine = _connect_as(migrated_engine, "trackledger_worker", WORKER_PASSWORD)
        try:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO job (id, kind, pool, state, max_attempts) "
                        "VALUES (gen_random_uuid(), 'synthetic_noop', 'analysis', 'queued', 3)"
                    )
                )
        finally:
            engine.dispose()


def test_the_worker_can_read_rule_sets_but_not_write_them(
    migrated_engine: Engine, role_settings: Settings
) -> None:
    """ADR-0030. The blanket worker grant has to be taken back on every run."""
    ensure_roles(migrated_engine, role_settings)
    ensure_roles(migrated_engine, role_settings)
    engine = _connect_as(migrated_engine, "trackledger_worker", WORKER_PASSWORD)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT * FROM policy"))
            for statement in (
                "UPDATE policy SET rules_hash = rules_hash",
                "DELETE FROM policy",
                "INSERT INTO policy (id) VALUES (gen_random_uuid())",
            ):
                with pytest.raises(ProgrammingError, match="permission denied"):
                    connection.execute(text(statement))
                connection.rollback()
    finally:
        engine.dispose()


def test_the_worker_cannot_give_or_withdraw_the_owners_answers(
    migrated_engine: Engine, role_settings: Settings
) -> None:
    ensure_roles(migrated_engine, role_settings)
    engine = _connect_as(migrated_engine, "trackledger_worker", WORKER_PASSWORD)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT * FROM metadata_decision"))
            for statement in (
                "UPDATE metadata_decision SET revoked_at = now()",
                "DELETE FROM metadata_decision",
                "INSERT INTO metadata_decision (id) VALUES (gen_random_uuid())",
                "UPDATE metadata_accept_preview SET confirmed_at = now()",
            ):
                with pytest.raises(ProgrammingError, match="permission denied"):
                    connection.execute(text(statement))
                connection.rollback()
    finally:
        engine.dispose()


def test_only_the_api_role_declines_a_value_and_it_cannot_rewrite_one(
    catalogue: Catalogue, role_settings: Settings
) -> None:
    _ensure_twice(catalogue.engine, role_settings)
    denied = {
        ("trackledger_worker", WORKER_PASSWORD): [
            "UPDATE declined_value SET revoked_at = now()",
            "DELETE FROM declined_value",
            "INSERT INTO declined_value (id) VALUES (gen_random_uuid())",
        ],
        ("trackledger_api", API_PASSWORD): [
            "UPDATE declined_value SET value = 'x'",
            "UPDATE declined_value SET audio = '{x}'",
            "DELETE FROM declined_value",
        ],
    }
    for (user, password), statements in denied.items():
        engine = _connect_as(catalogue.engine, user, password)
        try:
            with engine.connect() as connection:
                for statement in statements:
                    with pytest.raises(ProgrammingError, match="permission denied"):
                        connection.execute(text(statement))
                    connection.rollback()
                if user == "trackledger_api":
                    connection.execute(
                        text(
                            "INSERT INTO declined_value (id, library_id, field, value, audio) "
                            "SELECT gen_random_uuid(), id, 'genre', 'House', '{x}' FROM library"
                        )
                    )
                    connection.execute(
                        text(
                            "UPDATE declined_value SET revoked_at = now(), "
                            "revoke_reason = 'owner_revoked'"
                        )
                    )
        finally:
            engine.dispose()


def test_only_the_api_role_maps_artists_and_only_the_worker_lists_them(
    catalogue: Catalogue, role_settings: Settings
) -> None:
    _ensure_twice(catalogue.engine, role_settings)
    denied = {
        ("trackledger_worker", WORKER_PASSWORD): [
            "INSERT INTO artist_mapping SELECT * FROM artist_mapping",
            "UPDATE artist_mapping SET revoked_at = now()",
            "DELETE FROM artist_mapping",
        ],
        ("trackledger_api", API_PASSWORD): [
            "INSERT INTO track_artist SELECT * FROM track_artist",
            "DELETE FROM track_artist",
            "UPDATE artist_mapping SET name = 'x'",
            "DELETE FROM artist_mapping",
        ],
    }
    for (role, password), statements in denied.items():
        engine = _connect_as(catalogue.engine, role, password)
        try:
            for statement in statements:
                with (
                    engine.connect() as connection,
                    pytest.raises(ProgrammingError, match="permission denied"),
                ):
                    connection.execute(text(statement))
        finally:
            engine.dispose()


def test_only_the_worker_keeps_what_was_found_for_a_cover(
    catalogue: Catalogue, role_settings: Settings
) -> None:
    ensure_roles(catalogue.engine, role_settings)
    insert = (
        "INSERT INTO release_cover (provider, release_id, outcome, reason) "
        "VALUES ('coverartarchive', gen_random_uuid(), 'failed', 'x')"
    )
    engine = _connect_as(catalogue.engine, "trackledger_api", API_PASSWORD)
    try:
        with engine.connect() as connection:
            for statement in (
                insert,
                "UPDATE release_cover SET reason = 'y'",
                "DELETE FROM release_cover",
            ):
                with pytest.raises(ProgrammingError, match="permission denied"):
                    connection.execute(text(statement))
                connection.rollback()
    finally:
        engine.dispose()
    engine = _connect_as(catalogue.engine, "trackledger_worker", WORKER_PASSWORD)
    try:
        with engine.begin() as connection:
            connection.execute(text(insert))
    finally:
        engine.dispose()


def test_only_the_worker_records_a_measurement(
    catalogue: Catalogue, role_settings: Settings
) -> None:
    catalogue.file("a.mp3")
    ensure_roles(catalogue.engine, role_settings)
    insert = (
        "INSERT INTO audio_analysis (revision_id, measure, library_id, status, value, level, "
        "algorithm, version) SELECT current_revision_id, 'tempo', library_id, 'measured', '120', "
        "'clear', 'tl-tempo', '1' FROM file"
    )
    engine = _connect_as(catalogue.engine, "trackledger_api", API_PASSWORD)
    try:
        with engine.connect() as connection:
            for statement in (
                insert,
                "UPDATE audio_analysis SET level = 'clear'",
                "DELETE FROM audio_analysis",
            ):
                with pytest.raises(ProgrammingError, match="permission denied"):
                    connection.execute(text(statement))
                connection.rollback()
    finally:
        engine.dispose()
    engine = _connect_as(catalogue.engine, "trackledger_worker", WORKER_PASSWORD)
    try:
        with engine.begin() as connection:
            connection.execute(text(insert))
            assert connection.execute(text("SELECT count(*) FROM audio_analysis")).scalar() == 1
    finally:
        engine.dispose()


class TestPasswordRotation:
    """Changing a configured password must change the role, not leave the old one valid.

    Roles outlive every test (they are cluster-wide), so the original password is
    restored in a ``finally`` for the tests that follow.
    """

    def test_the_old_password_stops_working_and_the_new_one_starts(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        rotated = "rotated-api-password"
        ensure_roles(migrated_engine, role_settings)
        try:
            outcome = ensure_roles(
                migrated_engine,
                role_settings.model_copy(update={"db_api_password": _secret(rotated)}),
            )
            assert outcome["trackledger_api"] == "password updated"

            old = _connect_as(migrated_engine, "trackledger_api", API_PASSWORD)
            try:
                with pytest.raises(Exception, match="password authentication failed"):
                    old.connect().close()
            finally:
                old.dispose()

            new = _connect_as(migrated_engine, "trackledger_api", rotated)
            try:
                with new.connect() as connection:
                    assert connection.execute(text("SELECT 1")).scalar_one() == 1
            finally:
                new.dispose()
        finally:
            ensure_roles(migrated_engine, role_settings)

    def test_rotating_one_role_leaves_the_other_alone(
        self, migrated_engine: Engine, role_settings: Settings
    ) -> None:
        ensure_roles(migrated_engine, role_settings)
        try:
            ensure_roles(
                migrated_engine,
                role_settings.model_copy(update={"db_api_password": _secret("another-one")}),
            )
            worker = _connect_as(migrated_engine, "trackledger_worker", WORKER_PASSWORD)
            try:
                with worker.connect() as connection:
                    assert connection.execute(text("SELECT 1")).scalar_one() == 1
            finally:
                worker.dispose()
        finally:
            ensure_roles(migrated_engine, role_settings)


def test_the_worker_plans_moves_and_the_api_may_only_read_them(
    catalogue: Catalogue, role_settings: Settings
) -> None:
    """The API asks and approves; writing a proposal stays with the worker (ADR-0033)."""
    catalogue.file("a.mp3", title="one")
    _ensure_twice(catalogue.engine, role_settings)
    api = _connect_as(catalogue.engine, "trackledger_api", API_PASSWORD)
    worker = _connect_as(catalogue.engine, "trackledger_worker", WORKER_PASSWORD)
    app = create_app(catalogue.settings, engine=api)
    template = default_template() | {
        "folder": {"preset": "custom", "pattern": ""},
        "filename": {"preset": "custom", "pattern": "{title}"},
    }
    try:
        with TestClient(app) as client:
            login = {"username": "owner", "password": PASSWORD}
            assert client.post("/api/v1/auth/login", json=login).status_code == 200
            naming = "/api/v1/naming"
            body = {"template": template}
            client.put(f"{naming}/template", json=body | {"expected_version": 1})
            made = client.post(f"{naming}/previews", json=body).json()
            url = f"{naming}/previews/{made['id']}/plan"
            assert client.get(url).json()["moves"] == 1
            queued = client.post(url, json={"expected_count": 1, "expected_left": 0})
            assert queued.status_code == 202, queued.text

            assert Worker(catalogue.settings, "analysis", engine=worker)._run_one()

            job = client.get(f"/api/v1/jobs/{queued.json()['job_id']}").json()
            assert job["state"] == "succeeded", job["error"]
            move = client.get("/api/v1/actions", params={"type": "move_file"}).json()
            decision = f"/api/v1/actions/{move['actions'][0]['id']}/decision"
            assert client.post(decision, json={"verdict": "approved"}).status_code == 200
            assert client.post("/api/v1/batches").status_code == 201
        with api.connect() as connection:
            for statement in (
                "UPDATE action SET status = 'stale'",
                "DELETE FROM action",
                "DELETE FROM action_move",
                "UPDATE action_move SET place_key = 'x'",
                "INSERT INTO action_move SELECT * FROM action_move",
            ):
                with pytest.raises(ProgrammingError, match="permission denied"):
                    connection.execute(text(statement))
                connection.rollback()
    finally:
        api.dispose()
        worker.dispose()
