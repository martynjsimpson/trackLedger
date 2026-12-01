"""Single-owner authentication.

``PRD.md`` §8.2: "Authenticate using deployment-configured username and
password; no account setup UI." One owner, credentials from the environment, no
registration, no password reset, no user table.

Design notes worth knowing:

**Argon2id**, per ``TECHNICAL_ARCHITECTURE.md`` §10. The configured password is
hashed once at startup and the plaintext is never compared directly, so a login
attempt costs the same work whether or not the username matched — which is also
why :func:`authenticate` verifies against a dummy hash on an unknown username
rather than returning early.

**Stateless signed sessions.** The session cookie carries a signed, expiring
token rather than an opaque identifier, so there is no session table to migrate
and sessions survive an API restart. The signing key is derived from the owner's
password hash, which means **changing the password invalidates every existing
session** — the correct behaviour, and one fewer secret for the operator to
manage.

**CSRF.** Cookies are ``SameSite=Lax``, and unsafe methods additionally require
an ``Origin`` or ``Referer`` matching the request's own host. ``SameSite`` alone
is good but not complete; origin validation is what ``TECHNICAL_ARCHITECTURE.md``
§10 asks for.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import dataclass
from threading import Lock
from typing import TYPE_CHECKING

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError

from trackledger.logging import get_logger

if TYPE_CHECKING:
    from trackledger.config import Settings

__all__ = [
    "SESSION_COOKIE",
    "AuthenticationError",
    "LoginThrottle",
    "SessionManager",
    "owner_password_hash",
]

_logger = get_logger(__name__)

SESSION_COOKIE = "trackledger_session"

#: Argon2id parameters. The defaults from argon2-cffi are a reasonable modern
#: baseline; memory cost is reduced from the library default because this runs
#: on NAS hardware alongside PostgreSQL and two workers, and a login that
#: swaps the box is worse than one that is marginally cheaper to attack.
_HASHER = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=2)

#: Verified against when the username does not match, so an attacker cannot
#: distinguish "no such user" from "wrong password" by timing.
_DUMMY_HASH = _HASHER.hash("timing-equalisation-placeholder")


class AuthenticationError(Exception):
    """Login failed. Carries no detail about which part was wrong."""


@dataclass(frozen=True, slots=True)
class Session:
    """An authenticated session."""

    username: str
    issued_at: int
    expires_at: int

    @property
    def expires_in_seconds(self) -> int:
        return max(0, self.expires_at - int(time.time()))


def owner_password_hash(settings: Settings) -> str:
    """Hash the configured owner password once, at startup."""
    password = settings.owner_password
    if password is None:
        raise RuntimeError(
            "TRACKLEDGER_OWNER_PASSWORD is not set. Single-owner authentication "
            "requires it; there is no default and no account setup UI."
        )
    return _HASHER.hash(password.get_secret_value())


class LoginThrottle:
    """Bounded login attempts, per username.

    ``TECHNICAL_ARCHITECTURE.md`` §10 requires login rate limits. In-memory is
    adequate: there is exactly one owner and one API process, and losing the
    counters on restart costs an attacker a restart they cannot trigger.
    """

    def __init__(self, *, max_attempts: int = 5, window_seconds: float = 300.0) -> None:
        self._max_attempts = max_attempts
        self._window = window_seconds
        self._attempts: dict[str, list[float]] = {}
        self._lock = Lock()

    def check(self, key: str) -> None:
        """Raise if ``key`` has too many recent failures."""
        now = time.monotonic()
        with self._lock:
            recent = [t for t in self._attempts.get(key, []) if now - t < self._window]
            self._attempts[key] = recent
            if len(recent) >= self._max_attempts:
                oldest = min(recent)
                retry_in = int(self._window - (now - oldest)) + 1
                raise AuthenticationError(
                    f"Too many failed attempts. Try again in {retry_in} seconds."
                )

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._attempts.setdefault(key, []).append(time.monotonic())

    def reset(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)


class SessionManager:
    """Issues and validates signed session tokens.

    Token format: ``base64(username).base64(expires_at).base64(hmac)``. The HMAC
    covers the first two parts, so neither the username nor the expiry can be
    altered without invalidating it.
    """

    def __init__(self, settings: Settings, password_hash: str) -> None:
        self._settings = settings
        self._password_hash = password_hash
        self._username = settings.owner_username
        # Derived from the password hash, so rotating the password invalidates
        # every session. The hash already contains a random salt, so this is a
        # high-entropy key without an extra variable for the operator to set.
        self._key = hashlib.blake2b(
            password_hash.encode(), person=b"tl-session", digest_size=32
        ).digest()
        self._throttle = LoginThrottle()

    @property
    def lifetime_seconds(self) -> int:
        return self._settings.session_lifetime_seconds

    def authenticate(self, username: str, password: str) -> str:
        """Verify credentials and return a session token.

        Raises:
            AuthenticationError: On any failure, with no detail about which part
                was wrong.
        """
        self._throttle.check(username)

        # Always perform a verification, even for an unknown username, so the
        # response time does not reveal whether the username exists.
        target = (
            self._password_hash if secrets.compare_digest(username, self._username) else _DUMMY_HASH
        )

        try:
            _HASHER.verify(target, password)
            matched = secrets.compare_digest(username, self._username)
        except (VerifyMismatchError, VerificationError):
            matched = False

        if not matched:
            self._throttle.record_failure(username)
            _logger.warning("login_failed", username_length=len(username))
            raise AuthenticationError("Invalid username or password.")

        self._throttle.reset(username)
        _logger.info("login_succeeded")
        return self._issue(username)

    def _issue(self, username: str) -> str:
        expires_at = int(time.time()) + self.lifetime_seconds
        payload = f"{_b64(username.encode())}.{_b64(str(expires_at).encode())}"
        signature = hmac.new(self._key, payload.encode(), hashlib.sha256).digest()
        return f"{payload}.{_b64(signature)}"

    def validate(self, token: str | None) -> Session | None:
        """Return the session a token represents, or ``None`` if it is not valid."""
        if not token:
            return None
        try:
            encoded_user, encoded_expiry, encoded_signature = token.split(".")
            payload = f"{encoded_user}.{encoded_expiry}"
            expected = hmac.new(self._key, payload.encode(), hashlib.sha256).digest()
            if not hmac.compare_digest(expected, _unb64(encoded_signature)):
                return None
            username = _unb64(encoded_user).decode()
            expires_at = int(_unb64(encoded_expiry).decode())
        except (ValueError, UnicodeDecodeError):
            return None

        if expires_at <= int(time.time()):
            return None
        if not secrets.compare_digest(username, self._username):
            return None
        return Session(
            username=username,
            issued_at=expires_at - self.lifetime_seconds,
            expires_at=expires_at,
        )


def _b64(raw: bytes) -> str:
    return urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return urlsafe_b64decode(encoded + padding)
