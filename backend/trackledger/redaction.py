"""Secret redaction for logs, errors and API responses.

The specifications require that credentials never reach logs, health endpoints or
the frontend (``PRD.md`` §7, ``TECHNICAL_ARCHITECTURE.md`` §11). Relying on every
call site to remember that does not work: the dangerous cases are the ones nobody
writes by hand, such as a ``psycopg`` connection error whose message embeds the
whole DSN, surfacing through SQLAlchemy and out of a stdlib log handler.

So redaction happens in two layers, both applied centrally:

1. **Pattern redaction.** Credentials in URL userinfo are recognised structurally,
   so a DSN is scrubbed whether or not its password was ever registered.
2. **Known-value redaction.** Secrets registered at startup are replaced wherever
   they appear, in any string, however they got there.

Both are applied by the logging processor in :mod:`trackledger.logging`, so they
cover application logs and the stdlib loggers of uvicorn and SQLAlchemy alike.

This is defence in depth, not a licence to pass secrets around. Keep credentials
in ``SecretStr`` and out of messages in the first place.
"""

from __future__ import annotations

import re
from threading import RLock
from urllib.parse import quote

__all__ = [
    "PLACEHOLDER",
    "clear_secrets",
    "redact",
    "redact_url",
    "register_secret",
    "registered_secret_count",
]

PLACEHOLDER = "***REDACTED***"

# Shortest value registered for literal replacement. A very short secret would
# match ordinary prose and mangle unrelated log output, which is its own kind of
# failure. URL-userinfo redaction is structural and still applies at any length,
# so a short password in a DSN is scrubbed regardless.
_MIN_LITERAL_LENGTH = 4

# Credentials in URL userinfo: scheme://user:password@host
# The password group deliberately excludes "/" and whitespace so that a URL with
# no credentials, such as "postgresql://db:5432/trackledger", cannot match.
_URL_CREDENTIALS = re.compile(
    r"(?P<prefix>[a-zA-Z][a-zA-Z0-9+.\-]*://[^:/?#\s@]+:)(?P<password>[^@/?#\s]+)(?P<suffix>@)"
)

_lock = RLock()
_secrets: set[str] = set()


def register_secret(value: str | None) -> None:
    """Register a secret to be redacted wherever it appears in log output.

    Both the raw value and its percent-encoded form are registered, because a
    password reaches the DSN percent-encoded and could surface either way.

    Values shorter than four characters are not registered for literal
    replacement; see :data:`_MIN_LITERAL_LENGTH`. Idempotent and thread-safe.
    """
    if not value:
        return
    candidates = {value, quote(value, safe="")}
    with _lock:
        for candidate in candidates:
            if len(candidate) >= _MIN_LITERAL_LENGTH:
                _secrets.add(candidate)


def clear_secrets() -> None:
    """Forget every registered secret.

    Intended for tests, so that one test's fixture credentials cannot affect
    another's assertions.
    """
    with _lock:
        _secrets.clear()


def registered_secret_count() -> int:
    """Return how many secrets are registered. For tests and diagnostics only."""
    with _lock:
        return len(_secrets)


def redact_url(text: str) -> str:
    """Replace the password in any URL userinfo found in ``text``.

    Structural, so it works on URLs whose password was never registered:

    >>> redact_url("postgresql+psycopg://user:s3cr3t@db:5432/trackledger")
    'postgresql+psycopg://user:***REDACTED***@db:5432/trackledger'
    """
    return _URL_CREDENTIALS.sub(rf"\g<prefix>{PLACEHOLDER}\g<suffix>", text)


def redact(text: str) -> str:
    """Apply both redaction layers to ``text``.

    Longer secrets are replaced first, so that a secret which is a substring of
    another does not leave a partial value behind.
    """
    redacted = redact_url(text)
    with _lock:
        ordered = sorted(_secrets, key=len, reverse=True)
    for secret in ordered:
        if secret in redacted:
            redacted = redacted.replace(secret, PLACEHOLDER)
    return redacted
