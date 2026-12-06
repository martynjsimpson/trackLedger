"""Decide whether the integration-test database is available, absent or broken.

The skip guard used to test only whether ``TRACKLEDGER_TEST_DATABASE_URL`` was
set. ``make`` exports that variable unconditionally, so under ``make verify`` the
guard always concluded a database existed and every integration test errored on
connection when none was running.

Testing reachability alone would fail the opposite way: "cannot connect, so
skip" lets a genuinely broken CI database pass as a clean skip. So the outcome
is three-way, and only one of the three may skip:

``AVAILABLE``
    Connected and ran ``SELECT 1``. Tests run.
``ABSENT``
    Nothing answered: connection refused, timed out, host unresolvable. This is
    what a developer machine without ``make dev-db`` looks like. Tests skip, and
    only when the environment has not declared a database mandatory.
``BROKEN``
    Something answered and refused us (wrong password, missing database, server
    still starting), or the URL is unusable. A database was specified and it does
    not work: this fails loudly, never skips.

The line between ABSENT and BROKEN is whether anything accepted a TCP
connection. Nothing listening is absent; anything listening that then refuses us
is broken. (libpq reports startup refusals such as bad passwords without a
SQLSTATE, so error codes cannot draw this line.)

Independently of that, ``TRACKLEDGER_REQUIRE_TEST_DATABASE`` (set by CI) turns
ABSENT into a failure. CI always provisions a database, so there an unreachable
one is a defect, not a reason to skip.
"""

from __future__ import annotations

import enum
import os
import socket
from dataclasses import dataclass

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, DBAPIError
from sqlalchemy.pool import NullPool

TEST_DATABASE_URL_VAR = "TRACKLEDGER_TEST_DATABASE_URL"
REQUIRE_DATABASE_VAR = "TRACKLEDGER_REQUIRE_TEST_DATABASE"

#: What ``make dev-db`` starts. Used when the variable is unset so that direct
#: pytest and ``make`` (which exports exactly this) agree on what to probe. A
#: throwaway container on a non-standard port, holding no real data.
#: See CONTRIBUTING.md, "The test database", for what this resets when the
#: variable is unset.
DEFAULT_TEST_DATABASE_URL = (
    "postgresql+psycopg://trackledger:devpass@127.0.0.1:55432/trackledger_test"
)

#: Upper bound on connecting, in seconds, so a hung or firewalled host cannot stall the suite.
PROBE_TIMEOUT_SECONDS = 3

_TRUTHY = frozenset({"1", "true", "yes", "on"})


class Availability(enum.Enum):
    AVAILABLE = "available"
    ABSENT = "absent"
    BROKEN = "broken"


@dataclass(frozen=True)
class ProbeResult:
    availability: Availability
    url: str
    message: str


def database_required() -> bool:
    """Whether the environment declares that a test database must be present."""
    return os.environ.get(REQUIRE_DATABASE_VAR, "").strip().lower() in _TRUTHY


def resolve_url() -> str:
    """The configured URL, or the ``make dev-db`` default when unset or empty."""
    return os.environ.get(TEST_DATABASE_URL_VAR) or DEFAULT_TEST_DATABASE_URL


def _tcp_reachable(host: str, port: int, timeout: float) -> str | None:
    """Return None if a TCP connection succeeds, else a short description of why not."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return None
    except TimeoutError:
        return f"timed out after {timeout:g}s"
    except OSError as exc:
        return f"{type(exc).__name__}: {exc.strerror or exc}"


def probe(url: str, *, timeout: float = PROBE_TIMEOUT_SECONDS) -> ProbeResult:
    """Classify ``url`` as available, absent or broken, within ``timeout`` seconds per step.

    Step one is a plain TCP connect. If nothing accepts the connection the
    database is absent. If something does, a database *is* there, so every later
    failure (authentication, missing database, a non-PostgreSQL listener) is
    broken. This split is made on the transport rather than by parsing libpq
    messages: libpq reports server refusals during startup without a SQLSTATE,
    so error codes cannot be relied on to tell the two apart.
    """
    try:
        parsed = make_url(url)
        safe_url = parsed.render_as_string(hide_password=True)
    except ArgumentError:
        return ProbeResult(
            Availability.BROKEN, "<unparseable>", "the URL is not a valid database URL"
        )

    # Only TCP targets can be classified as absent. A Unix socket path or a URL
    # with no host cannot be told apart from a misconfiguration, so it must work.
    if parsed.host and not parsed.host.startswith("/"):
        reason = _tcp_reachable(parsed.host, parsed.port or 5432, timeout)
        if reason is not None:
            return ProbeResult(Availability.ABSENT, safe_url, f"nothing answered: {reason}")

    engine = create_engine(
        url, poolclass=NullPool, connect_args={"connect_timeout": max(1, int(timeout))}
    )
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except DBAPIError as exc:
        detail = str(exc.orig).strip().splitlines()[0] if exc.orig else "connection failed"
        return ProbeResult(
            Availability.BROKEN,
            safe_url,
            f"something is listening but refused the connection: {detail}",
        )
    except Exception as exc:
        return ProbeResult(
            Availability.BROKEN, safe_url, f"could not connect: {type(exc).__name__}"
        )
    finally:
        engine.dispose()
    return ProbeResult(Availability.AVAILABLE, safe_url, "reachable")


def skip_reason(result: ProbeResult) -> str:
    return (
        f"No test database is reachable at {result.url} ({result.message}). Integration tests "
        "need a real PostgreSQL; run `make dev-db` from the repository root, or set "
        f"{TEST_DATABASE_URL_VAR}. See backend/README.md."
    )


def failure_reason(result: ProbeResult, *, required: bool) -> str:
    if result.availability is Availability.ABSENT and required:
        return (
            f"{REQUIRE_DATABASE_VAR} is set, so a missing test database is a failure, not a skip: "
            f"{result.url} - {result.message}."
        )
    return (
        f"A test database was specified but is unusable, so this fails rather than skips. "
        f"Target {result.url}: {result.message}. Check {TEST_DATABASE_URL_VAR}."
    )


def decide(
    url: str, *, required: bool, timeout: float = PROBE_TIMEOUT_SECONDS
) -> tuple[str, str | None]:
    """Return ``("ok" | "skip" | "fail", reason)`` for ``url``."""
    result = probe(url, timeout=timeout)
    if result.availability is Availability.AVAILABLE:
        return "ok", None
    if result.availability is Availability.ABSENT and not required:
        return "skip", skip_reason(result)
    return "fail", failure_reason(result, required=required)
