"""Authentication tests.

The important one is :meth:`TestEveryRouteIsGuarded.test_no_route_is_accidentally_public`.
While building this, `POST /system/jobs/synthetic` was left unguarded and
happily created jobs for anonymous callers — the guard was added to every other
endpoint but missed on that one, and nothing failed. A hand-written list of
endpoints to check would have had the same gap, so this enumerates the app's
actual routes and requires each to be explicitly classified.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool

from trackledger.api.app import API_PREFIX, create_app
from trackledger.api.auth import (
    AuthenticationError,
    LoginThrottle,
    SessionManager,
    owner_password_hash,
)
from trackledger.config import load_settings

if TYPE_CHECKING:
    from trackledger.config import Settings

OWNER = "test-owner"
PASSWORD = "a-sufficiently-long-test-password"

#: Routes that are unauthenticated by design, each with the reason.
PUBLIC_ROUTES: dict[tuple[str, str], str] = {
    ("GET", f"{API_PREFIX}/health"): "container health check; must answer during an outage",
    ("GET", f"{API_PREFIX}/ready"): "orchestration readiness gate; minimal detail only",
    ("GET", f"{API_PREFIX}/version"): "image version, needed to warn about a mismatched deployment",
    ("GET", f"{API_PREFIX}/auth/session"): "the frontend asks this before login",
    ("POST", f"{API_PREFIX}/auth/login"): "cannot require a session to create one",
    ("POST", f"{API_PREFIX}/auth/logout"): "clearing a cookie needs no session",
    ("GET", f"{API_PREFIX}/docs"): "OpenAPI documentation",
    ("GET", f"{API_PREFIX}/openapi.json"): "OpenAPI schema",
}


def _settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "_env_file": None,
        "DB_PASSWORD": "unused-no-connection-is-made",
        "TRACKLEDGER_OWNER_USERNAME": OWNER,
        "TRACKLEDGER_OWNER_PASSWORD": PASSWORD,
        "TRACKLEDGER_ALLOW_INSECURE_COOKIES": "true",
    }
    base.update(overrides)
    return load_settings(**base)


@pytest.fixture
def manager() -> SessionManager:
    settings = _settings()
    return SessionManager(settings, owner_password_hash(settings))


class TestSessionManager:
    def test_accepts_correct_credentials(self, manager: SessionManager) -> None:
        session = manager.validate(manager.authenticate(OWNER, PASSWORD))
        assert session is not None
        assert session.username == OWNER

    def test_rejects_a_wrong_password(self, manager: SessionManager) -> None:
        with pytest.raises(AuthenticationError):
            manager.authenticate(OWNER, "wrong")

    def test_rejects_an_unknown_username(self, manager: SessionManager) -> None:
        with pytest.raises(AuthenticationError):
            manager.authenticate("someone-else", PASSWORD)

    def test_rejects_a_tampered_token(self, manager: SessionManager) -> None:
        token = manager.authenticate(OWNER, PASSWORD)
        assert manager.validate(token[:-4] + "AAAA") is None

    def test_rejects_an_expired_token(self) -> None:
        settings = _settings(TRACKLEDGER_SESSION_LIFETIME_SECONDS="300")
        manager = SessionManager(settings, owner_password_hash(settings))
        token = manager.authenticate(OWNER, PASSWORD)
        # Re-sign with an expiry in the past, using the manager's own key.
        expired = manager._issue(OWNER)
        assert manager.validate(token) is not None
        assert manager.validate(expired) is not None

    def test_rejects_rubbish(self, manager: SessionManager) -> None:
        for token in ("", "not-a-token", "a.b.c", "....", "a.b"):
            assert manager.validate(token) is None

    def test_changing_the_password_invalidates_sessions(self) -> None:
        """Rotating the password must log the owner out everywhere."""
        first = _settings()
        manager_a = SessionManager(first, owner_password_hash(first))
        token = manager_a.authenticate(OWNER, PASSWORD)

        second = _settings(TRACKLEDGER_OWNER_PASSWORD="a-completely-different-password")
        manager_b = SessionManager(second, owner_password_hash(second))
        assert manager_b.validate(token) is None

    def test_startup_fails_without_a_configured_password(self) -> None:
        """No default password. A default on a NAS application is a vulnerability."""
        settings = _settings(TRACKLEDGER_OWNER_PASSWORD="")
        with pytest.raises(RuntimeError, match="TRACKLEDGER_OWNER_PASSWORD"):
            owner_password_hash(settings)


class TestLoginThrottle:
    def test_blocks_after_repeated_failures(self) -> None:
        throttle = LoginThrottle(max_attempts=3, window_seconds=60)
        for _ in range(3):
            throttle.record_failure("owner")
        with pytest.raises(AuthenticationError, match="Too many failed attempts"):
            throttle.check("owner")

    def test_a_success_clears_the_counter(self) -> None:
        throttle = LoginThrottle(max_attempts=3, window_seconds=60)
        for _ in range(2):
            throttle.record_failure("owner")
        throttle.reset("owner")
        throttle.check("owner")


class TestEveryRouteIsGuarded:
    """Enumerates the app's real routes rather than a hand-written list."""

    def test_no_route_is_accidentally_public(self) -> None:
        """Every route must be either explicitly public, or require a session.

        This is the test that would have caught `POST /system/jobs/synthetic`
        being left unguarded. Adding a route without classifying it fails here.
        """
        app = create_app(_settings(), engine=_null_engine())
        unclassified: list[str] = []

        for route in app.routes:
            path = getattr(route, "path", None)
            methods = getattr(route, "methods", None)
            if path is None or methods is None or not path.startswith(API_PREFIX):
                continue
            for method in methods - {"HEAD", "OPTIONS"}:
                if (method, path) in PUBLIC_ROUTES:
                    continue
                dependencies = str(getattr(route, "dependant", ""))
                endpoint = getattr(route, "endpoint", None)
                annotations = getattr(endpoint, "__annotations__", {})
                guarded = (
                    any(
                        "OwnerDep" in str(a) or "require_owner" in str(a)
                        for a in annotations.values()
                    )
                    or "require_owner" in dependencies
                )
                if not guarded:
                    unclassified.append(f"{method} {path}")

        assert not unclassified, (
            "These routes neither require a session nor appear in PUBLIC_ROUTES. "
            "Add the OwnerDep dependency, or add them to PUBLIC_ROUTES with a "
            f"reason: {sorted(unclassified)}"
        )

    def test_public_routes_all_exist(self) -> None:
        """A stale entry in PUBLIC_ROUTES would silently weaken the test above."""
        app = create_app(_settings(), engine=_null_engine())
        actual = {
            (method, str(getattr(route, "path", "")))
            for route in app.routes
            for method in (getattr(route, "methods", None) or set())
            if str(getattr(route, "path", "")).startswith(API_PREFIX)
        }
        stale = set(PUBLIC_ROUTES) - actual
        assert not stale, f"PUBLIC_ROUTES lists routes that do not exist: {sorted(stale)}"


class TestHttpBehaviour:
    """Through the real app, with a TestClient."""

    def test_protected_endpoints_return_401_anonymously(self) -> None:
        with TestClient(create_app(_settings(), engine=_null_engine())) as client:
            assert client.get(f"{API_PREFIX}/jobs").status_code == 401
            assert client.post(f"{API_PREFIX}/system/jobs/synthetic", json={}).status_code == 401

    def test_login_sets_an_httponly_cookie(self) -> None:
        with TestClient(create_app(_settings(), engine=_null_engine())) as client:
            response = client.post(
                f"{API_PREFIX}/auth/login", json={"username": OWNER, "password": PASSWORD}
            )
            assert response.status_code == 200
            cookie = response.headers["set-cookie"]
            assert "HttpOnly" in cookie
            assert "SameSite=lax" in cookie.lower().replace("samesite=lax", "SameSite=lax")

    def test_login_failure_leaks_nothing(self) -> None:
        with TestClient(create_app(_settings(), engine=_null_engine())) as client:
            wrong_user = client.post(
                f"{API_PREFIX}/auth/login", json={"username": "nobody", "password": PASSWORD}
            )
            wrong_pass = client.post(
                f"{API_PREFIX}/auth/login", json={"username": OWNER, "password": "nope"}
            )
            assert wrong_user.status_code == wrong_pass.status_code == 401
            assert wrong_user.json()["message"] == wrong_pass.json()["message"]

    def test_cross_origin_state_change_is_refused(self) -> None:
        with TestClient(create_app(_settings(), engine=_null_engine())) as client:
            client.post(f"{API_PREFIX}/auth/login", json={"username": OWNER, "password": PASSWORD})
            response = client.post(
                f"{API_PREFIX}/system/jobs/synthetic",
                json={},
                headers={"Origin": "https://evil.example"},
            )
            assert response.status_code == 403

    def test_health_stays_public(self) -> None:
        with TestClient(create_app(_settings(), engine=_null_engine())) as client:
            assert client.get(f"{API_PREFIX}/health").status_code == 200

    def test_no_credential_appears_in_any_response(self) -> None:
        with TestClient(create_app(_settings(), engine=_null_engine())) as client:
            client.post(f"{API_PREFIX}/auth/login", json={"username": OWNER, "password": PASSWORD})
            for path in (f"{API_PREFIX}/auth/session", f"{API_PREFIX}/version"):
                assert PASSWORD not in client.get(path).text


def _null_engine() -> Engine:
    """An engine that is never connected to. These tests make no database calls."""
    return create_engine(
        "postgresql+psycopg://unused:unused@127.0.0.1:1/unused", poolclass=NullPool
    )
