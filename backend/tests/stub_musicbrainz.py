"""A provider stand-in on the loopback interface that keeps the bytes it was sent.

It answers as MusicBrainz unless a test says otherwise; AcoustID is stood in for by a second one.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import re
import socketserver
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from trackledger.providers.musicbrainz import MusicBrainz

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

VERSION = "9.9.9"


@dataclass
class Answer:
    status: int = 200
    body: bytes = b'{"recordings": []}'
    headers: dict[str, str] = field(default_factory=dict)
    #: Seconds to sit on the request before answering.
    delay: float = 0.0
    #: Claim this many more bytes than are sent.
    short_by: int = 0


@dataclass
class Request:
    raw: bytes
    at: float

    @property
    def target(self) -> str:
        return self.raw.split(b" ", 2)[1].decode("ascii")

    @property
    def body(self) -> bytes:
        return self.raw.split(b"\r\n\r\n", 1)[1]

    @property
    def query(self) -> dict[str, list[str]]:
        return parse_qs(urlsplit(self.target).query)


class Stub:
    def __init__(self, port: int) -> None:
        self.port = port
        self.requests: list[Request] = []
        #: Chooses the answer to a request. Replace it in a test.
        self.answer: Callable[[Request], Answer] = lambda _request: Answer()

    def provider(self) -> MusicBrainz:
        return MusicBrainz(
            VERSION, host="127.0.0.1", port=self.port, connection_class=http.client.HTTPConnection
        )


def recording(
    title: str,
    artist: str | list[tuple[str, str]],
    seconds: float | None = 200.0,
    **extra: Any,
) -> dict[str, Any]:
    """One recording as the web service writes it; a list is ``(name, joinphrase)``."""
    credit = [(artist, "")] if isinstance(artist, str) else artist
    return {
        "id": extra.pop("id", str(uuid.uuid5(uuid.NAMESPACE_URL, f"{title}|{credit}|{seconds}"))),
        "title": title,
        "length": None if seconds is None else round(seconds * 1000),
        "artist-credit": [
            {"name": name, "joinphrase": join, "artist": {"id": str(uuid.uuid4()), "name": name}}
            for name, join in credit
        ],
        **extra,
    }


def found(*recordings: dict[str, Any]) -> Answer:
    return Answer(body=json.dumps({"recordings": list(recordings)}).encode())


@contextmanager
def serve() -> Iterator[Stub]:
    class Handler(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            raw = b""
            while b"\r\n\r\n" not in raw:
                chunk = self.request.recv(65536)
                if not chunk:
                    return  # connected, then hung up without asking anything
                raw += chunk
            fields, _, sent = raw.partition(b"\r\n\r\n")
            length = re.search(rb"(?i)\r\ncontent-length: *(\d+)", fields)
            missing = int(length[1]) - len(sent) if length else 0
            while missing > 0 and (chunk := self.request.recv(65536)):
                raw += chunk
                missing -= len(chunk)
            request = Request(raw, time.monotonic())
            stub.requests.append(request)
            answer = stub.answer(request)
            time.sleep(answer.delay)
            headers = {
                "Content-Length": str(len(answer.body) + answer.short_by),
                "Connection": "close",
                **answer.headers,
            }
            head = "".join(f"{name}: {value}\r\n" for name, value in headers.items())
            # The client may have given up, which some tests are about.
            with contextlib.suppress(OSError):
                self.request.sendall(
                    f"HTTP/1.1 {answer.status} x\r\n{head}\r\n".encode() + answer.body
                )

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True

    with Server(("127.0.0.1", 0), Handler) as server:
        stub = Stub(server.server_address[1])
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield stub
        finally:
            server.shutdown()
