"""The only code that opens a socket to a provider (ADR-0053).

One connection per request. Redirects are never followed, and the answer is
bounded in size and in time.
"""

from __future__ import annotations

import http.client
import ssl
import time
from dataclasses import dataclass

__all__ = ["RawReply", "ResponseTooLargeError", "connect", "get", "post"]

#: Seconds any one socket operation may take.
SOCKET_TIMEOUT = 10.0
#: Seconds for the whole answer, so a slow drip cannot hold a worker.
DEADLINE = 30.0
MAX_BODY_BYTES = 5_000_000


class ResponseTooLargeError(Exception):
    pass


@dataclass(frozen=True)
class RawReply:
    status: int
    retry_after: str | None
    body: bytes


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


def get(connection: http.client.HTTPConnection, path: str, headers: dict[str, str]) -> RawReply:
    return _exchange(connection, "GET", path, headers, None)


def post(
    connection: http.client.HTTPConnection, path: str, headers: dict[str, str], body: bytes
) -> RawReply:
    return _exchange(connection, "POST", path, headers, body)


def _exchange(
    connection: http.client.HTTPConnection,
    method: str,
    path: str,
    headers: dict[str, str],
    sent: bytes | None,
) -> RawReply:
    deadline = time.monotonic() + DEADLINE
    connection.request(method, path, body=sent, headers={**headers, "Connection": "close"})
    response = connection.getresponse()
    body = bytearray()
    while chunk := response.read1(65536):
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise ResponseTooLargeError
        if time.monotonic() > deadline:
            raise TimeoutError("the response took too long")
    # read1 returns short, without raising, when the server hangs up early.
    if response.length:
        raise http.client.IncompleteRead(bytes(body), response.length)
    return RawReply(response.status, response.getheader("Retry-After"), bytes(body))
