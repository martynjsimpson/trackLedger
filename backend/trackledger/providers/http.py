"""The only code that opens a socket to a provider (ADR-0053).

One connection per request. Redirects are never followed here, and the answer is
bounded in size and in time.
"""

from __future__ import annotations

import contextlib
import http.client
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

__all__ = [
    "REDIRECTS",
    "RawReply",
    "ResponseTooLargeError",
    "connect",
    "get",
    "post",
    "retry_after",
]

#: Seconds any one socket operation may take.
SOCKET_TIMEOUT = 10.0
#: Seconds for the whole answer, so a slow drip cannot hold a worker.
DEADLINE = 30.0
MAX_BODY_BYTES = 5_000_000
REDIRECTS = frozenset({301, 302, 303, 307, 308})
#: Seconds. A longer wait than a day is not one to store.
_MAX_RETRY_AFTER = 86_400.0


class ResponseTooLargeError(Exception):
    pass


@dataclass(frozen=True)
class RawReply:
    status: int
    retry_after: str | None
    body: bytes
    location: str | None = None


def connect(
    host: str, port: int, connection_class: type[http.client.HTTPConnection]
) -> http.client.HTTPConnection:
    """A connected socket. Raises ``OSError`` if the host cannot be reached."""
    if issubclass(connection_class, http.client.HTTPSConnection):
        connection: http.client.HTTPConnection = connection_class(
            host, port, timeout=SOCKET_TIMEOUT, context=ssl.create_default_context()
        )
    else:
        connection = connection_class(host, port, timeout=SOCKET_TIMEOUT)
    try:
        connection.connect()
    except BaseException:
        connection.close()
        raise
    return connection


def get(
    connection: http.client.HTTPConnection,
    path: str,
    headers: dict[str, str],
    *,
    deadline: float | None = None,
    limit: int = MAX_BODY_BYTES,
) -> RawReply:
    """``deadline`` is on the monotonic clock, for a caller with more than one request."""
    return _exchange(connection, "GET", path, headers, None, deadline, limit)


def post(
    connection: http.client.HTTPConnection, path: str, headers: dict[str, str], body: bytes
) -> RawReply:
    return _exchange(connection, "POST", path, headers, body, None, MAX_BODY_BYTES)


def _exchange(
    connection: http.client.HTTPConnection,
    method: str,
    path: str,
    headers: dict[str, str],
    sent: bytes | None,
    deadline: float | None,
    limit: int,
) -> RawReply:
    if deadline is None:
        deadline = time.monotonic() + DEADLINE
    connection.request(method, path, body=sent, headers={**headers, "Connection": "close"})
    # A socket timeout restarts with every byte, so headers sent very slowly
    # would never meet it. Cutting the socket does.
    watchdog = threading.Timer(max(0.0, deadline - time.monotonic()), _cut, (connection.sock,))
    watchdog.daemon = True
    watchdog.start()
    try:
        response = connection.getresponse()
        retry_after = response.getheader("Retry-After")
        if response.status in REDIRECTS:
            return RawReply(response.status, retry_after, b"", response.getheader("Location"))
        if response.length is not None and response.length > limit:
            raise ResponseTooLargeError
        body = bytearray()
        while chunk := response.read1(65536):
            body += chunk
            if len(body) > limit:
                raise ResponseTooLargeError
            if time.monotonic() > deadline:
                raise TimeoutError("the response took too long")
    except (OSError, http.client.HTTPException) as exc:
        if time.monotonic() > deadline:
            raise TimeoutError("the response took too long") from exc
        raise
    finally:
        watchdog.cancel()
    # A cut socket ends a body of unstated length as if it were whole.
    if time.monotonic() > deadline:
        raise TimeoutError("the response took too long")
    # read1 returns short, without raising, when the server hangs up early.
    if response.length:
        raise http.client.IncompleteRead(bytes(body), response.length)
    return RawReply(response.status, retry_after, bytes(body))


def _cut(sock: socket.socket | None) -> None:
    if sock is None:
        return
    with contextlib.suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)


def retry_after(raw: RawReply) -> float | None:
    """Seconds the answer asked us to wait, from a number or a date."""
    value = (raw.retry_after or "").strip()
    if value.isascii() and value.isdigit():
        # Not int(): a header of any length must stay a number.
        seconds = float(value)
    else:
        try:
            seconds = (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    return min(max(0.0, seconds), _MAX_RETRY_AFTER)
