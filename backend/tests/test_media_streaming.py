"""The authorised audio streaming endpoint (WORK-001, ADR-0024).

Every test here runs against a real PostgreSQL and a real directory under
``tmp_path`` that ``settings.music_dir`` points at. Nothing touches a real
library, and no test asserts anything about write permission on one (CONTRIBUTING
safety rules). Fixture audio is copied from ``fixtures/``; the one large file is
generated at test time from deterministic bytes so that nothing over the 256 KiB
fixture ceiling is committed.

**What is deliberately not asserted.** The byte-range grammar belongs to
Starlette's ``FileResponse`` (ADR-0024 option C). The range tests here pin what
*this endpoint does* with each awkward input, observed on the installed version,
so that an upgrade or a hand-rolled replacement changes them visibly. They do not
re-derive RFC 9110.

**The two tests that are easiest to fake** are ``TestChunkedTransfer`` and
``TestRangesDoNotReadTheWholeFile``. Both rest on instruments rather than on
headers or timing, and both include a control that proves the instrument can see
the thing it claims is absent.
"""

from __future__ import annotations

import asyncio
import builtins
import hashlib
import io
import os
import shutil
import threading
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.responses import FileResponse

from trackledger.api.app import API_PREFIX, create_app
from trackledger.api.auth import SESSION_COOKIE
from trackledger.catalogue.formats import AudioCodec, Container, classify_suffix
from trackledger.config import load_settings
from trackledger.persistence.catalogue import (
    File,
    FileRevision,
    FileState,
    Library,
    ParseStatus,
    ScanMode,
    ScanRun,
    ScanStatus,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import Session

    from trackledger.config import Settings

OWNER = "test-owner"
PASSWORD = "a-sufficiently-long-test-password"

REPO_ROOT = Path(__file__).resolve().parents[2]
MP3_SOURCE = REPO_ROOT / "fixtures" / "long-audio" / "Full Length" / "original.mp3"
FLAC_SOURCE = REPO_ROOT / "fixtures" / "music" / "Synthetic Artist" / "Lossless Album"
FLAC_SOURCE = FLAC_SOURCE / "01 - Lossless Tone.flac"
M4A_SOURCE = (
    REPO_ROOT / "fixtures" / "music" / "Synthetic Artist" / "MP4 Album" / "01 - Lossy Tone.m4a"
)

#: Starlette's ``FileResponse.chunk_size``. The bound every chunking claim is
#: measured against.
CHUNK = 64 * 1024
#: 8 MiB: large enough that a whole-file buffer is unmistakable beside 64 KiB
#: chunks, generated rather than committed.
BIG_SIZE = 8 * 1024 * 1024

QUARANTINE = "_quarantine"
OLD_QUARANTINE = "_old_quarantine"
EXCLUDED = "Excluded"


def audio_url(file_id: UUID | str, **query: str) -> str:
    """The endpoint under test. One place, so a route move is a one-line change."""
    url = f"{API_PREFIX}/catalogue/files/{file_id}/audio"
    if query:
        url += "?" + "&".join(f"{key}={value}" for key, value in query.items())
    return url


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Seeded:
    file_id: UUID
    revision_id: UUID
    path: Path
    size: int
    sha256: str
    data: bytes | None


@dataclass
class Env:
    root: Path
    outside: Path
    engine: Engine
    settings: Settings
    session: Session
    library: Library
    run: ScanRun
    add: Callable[..., Seeded]
    client: TestClient

    def url(self, seeded: Seeded, **query: str) -> str:
        return audio_url(seeded.file_id, **query)


@pytest.fixture
def env(
    migrated_engine: Engine,
    test_database_url: str,
    db_session: Session,
    tmp_path: Path,
) -> Iterator[Env]:
    root = tmp_path / "library-root"
    outside = tmp_path / "outside-the-library"
    root.mkdir()
    outside.mkdir()

    settings = load_settings(
        _env_file=None,
        DATABASE_URL=test_database_url,
        TRACKLEDGER_OWNER_USERNAME=OWNER,
        TRACKLEDGER_OWNER_PASSWORD=PASSWORD,
        TRACKLEDGER_ALLOW_INSECURE_COOKIES="true",
        TRACKLEDGER_MUSIC_DIR=str(root),
    )

    library = Library(
        name="Test library",
        root_path="/music",
        quarantine_path=QUARANTINE,
        previous_quarantine_paths=[OLD_QUARANTINE],
        exclusions=[EXCLUDED],
    )
    db_session.add(library)
    db_session.flush()
    run = ScanRun(
        library_id=library.id,
        mode=ScanMode.FULL.value,
        status=ScanStatus.COMPLETED.value,
        coverage_complete=True,
        files_seen=0,
    )
    db_session.add(run)
    db_session.flush()

    def add(
        relative: str,
        *,
        source: Path | None = MP3_SOURCE,
        data: bytes | None = None,
        write: bool = True,
        state: FileState = FileState.PRESENT,
        container: Container | None = Container.MP3,
        codec: AudioCodec | None = AudioCodec.MP3,
        parse_status: ParseStatus = ParseStatus.OK,
        sha256: str | None = None,
        with_revision: bool = True,
    ) -> Seeded:
        target = root.joinpath(*Path(relative).parts) if not relative.startswith("/") else None
        if write and target is not None and ".." not in Path(relative).parts:
            target.parent.mkdir(parents=True, exist_ok=True)
            if data is not None:
                target.write_bytes(data)
            else:
                assert source is not None
                shutil.copy2(source, target)  # keeps mtime, so the revision can match it
        recorded = target if target is not None and target.exists() else None
        info = recorded.stat() if recorded is not None else None
        size = info.st_size if info else 1234
        mtime_ns = info.st_mtime_ns if info else 1
        content = recorded.read_bytes() if recorded is not None and size < 1_000_000 else None
        digest = sha256 or (
            hashlib.sha256(content).hexdigest() if content is not None else uuid4().hex * 2
        )

        record = File(
            library_id=library.id,
            relative_path=relative,
            normalised_path=relative.casefold(),
            state=state.value,
            kind=classify_suffix(relative[relative.rfind(".") :]).value,
            last_seen_run_id=run.id,
        )
        db_session.add(record)
        db_session.flush()
        revision_id = uuid4()
        if with_revision:
            revision = FileRevision(
                id=revision_id,
                file_id=record.id,
                scan_run_id=run.id,
                size_bytes=size,
                mtime_ns=mtime_ns,
                sha256=digest,
                parse_status=parse_status.value,
                bitrate_bps=128_000,
                container=container.value if container else None,
                audio_codec=codec.value if codec else None,
                lossless=bool(codec and codec.is_lossless),
                observer_version="test",
            )
            db_session.add(revision)
            db_session.flush()
            record.current_revision_id = revision.id
            db_session.flush()
        db_session.commit()
        return Seeded(
            file_id=record.id,
            revision_id=revision_id,
            path=target or Path(relative),
            size=size,
            sha256=digest,
            data=content,
        )

    app = create_app(settings, engine=migrated_engine)
    with TestClient(app) as client:
        login = client.post(
            f"{API_PREFIX}/auth/login", json={"username": OWNER, "password": PASSWORD}
        )
        assert login.status_code == 200
        yield Env(
            root=root,
            outside=outside,
            engine=migrated_engine,
            settings=settings,
            session=db_session,
            library=library,
            run=run,
            add=add,
            client=client,
        )


@pytest.fixture
def track(env: Env) -> Seeded:
    """The ordinary case: a real 176 KiB MP3 inside the library, scanned."""
    seeded = env.add("Artist/Album/track.mp3")
    assert seeded.data is not None
    assert 2 * CHUNK < seeded.size < 4 * CHUNK  # several chunks, but small
    return seeded


@pytest.fixture
def big(env: Env) -> Seeded:
    """A generated 8 MiB file. Its bytes are position-dependent, so a range
    served from the wrong offset is detectable."""
    block = bytes(range(256)) * 4096  # 1 MiB
    seeded = env.add("Artist/Big/big.mp3", data=block * (BIG_SIZE // len(block)))
    assert seeded.size == BIG_SIZE
    return seeded


def _no_leak(env: Env, response: Any, *extra: str) -> None:
    """The safety assertion for error bodies: no filesystem path, no credential."""
    haystack = response.text + repr(dict(response.headers))
    forbidden = [
        str(env.root),
        str(env.outside),
        env.root.name,
        env.outside.name,
        str(env.root.parent),
        PASSWORD,
        OWNER,
        env.client.cookies.get(SESSION_COOKIE) or "<no cookie>",
        "/music",
        "Traceback",
        *extra,
    ]
    for needle in forbidden:
        assert needle not in haystack, f"{needle!r} leaked into the response"


# ---------------------------------------------------------------------------
# Instruments
# ---------------------------------------------------------------------------


class _Counting:
    """Wraps a file object opened under the library root and counts bytes read."""

    def __init__(self, inner: Any, ledger: ReadLedger) -> None:
        self._inner = inner
        self._ledger = ledger

    def read(self, *args: Any) -> Any:
        data = self._inner.read(*args)
        self._ledger.add(len(data))
        return data

    def read1(self, *args: Any) -> Any:
        data = self._inner.read1(*args)
        self._ledger.add(len(data))
        return data

    def readinto(self, buffer: Any) -> Any:
        count = self._inner.readinto(buffer)
        self._ledger.add(count or 0)
        return count

    def readline(self, *args: Any) -> Any:
        data = self._inner.readline(*args)
        self._ledger.add(len(data))
        return data

    def __iter__(self) -> Any:
        for line in self._inner:
            self._ledger.add(len(line))
            yield line

    def __enter__(self) -> _Counting:
        self._inner.__enter__()
        return self

    def __exit__(self, *exc: Any) -> Any:
        return self._inner.__exit__(*exc)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class ReadLedger:
    """Bytes read from, and opens of, files under one directory.

    Hooks ``io.open``, ``builtins.open`` (how ``anyio.open_file`` and
    ``Path.read_bytes`` open files), ``os.open`` and ``os.read``. Any
    implementation that hashes or reads a file has to go through one of these,
    which is what makes a *zero* meaningful. The control tests in this module
    prove the ledger sees a full read when there is one.
    """

    def __init__(self, root: Path) -> None:
        self._root = str(root)
        self._lock = threading.Lock()
        self.bytes_read = 0
        self.opens: list[str] = []
        self._fds: set[int] = set()

    def add(self, count: int) -> None:
        with self._lock:
            self.bytes_read += count

    def _ours(self, target: Any) -> bool:
        try:
            return bool(os.fspath(target).startswith(self._root))
        except TypeError:
            return False

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        real_io_open, real_open = io.open, builtins.open
        real_os_open, real_os_read = os.open, os.read

        def wrap_open(real: Callable[..., Any]) -> Callable[..., Any]:
            def opener(file: Any, *args: Any, **kwargs: Any) -> Any:
                handle = real(file, *args, **kwargs)
                if isinstance(file, (str, bytes, os.PathLike)) and self._ours(file):
                    with self._lock:
                        self.opens.append("open")
                    return _Counting(handle, self)
                return handle

            return opener

        def os_open(path: Any, *args: Any, **kwargs: Any) -> int:
            fd = real_os_open(path, *args, **kwargs)
            if self._ours(path):
                with self._lock:
                    self.opens.append("os.open")
                    self._fds.add(fd)
            return fd

        def os_read(fd: int, length: int) -> bytes:
            data = real_os_read(fd, length)
            if fd in self._fds:
                self.add(len(data))
            return data

        monkeypatch.setattr(io, "open", wrap_open(real_io_open))
        monkeypatch.setattr(builtins, "open", wrap_open(real_open))
        monkeypatch.setattr(os, "open", os_open)
        monkeypatch.setattr(os, "read", os_read)


async def _drive(
    env: Env,
    url: str,
    *,
    method: str = "GET",
    range_header: str | None = None,
    on_body: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[int, dict[str, str], list[int]]:
    """Call the ASGI app directly and return status, headers and the size of
    each ``http.response.body`` message, *discarding* the bytes.

    Going below the HTTP client is the point: ``TestClient`` reassembles the
    body, so it cannot tell a streamed response from a buffered one. Message
    sizes can. Discarding the bytes keeps this harness from becoming the buffer
    it is trying to detect.
    """
    parts = urlsplit(url)
    token = env.client.cookies.get(SESSION_COOKIE)
    headers = [(b"host", b"testserver"), (b"cookie", f"{SESSION_COOKIE}={token}".encode())]
    if range_header:
        headers.append((b"range", range_header.encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": parts.path,
        "raw_path": parts.path.encode(),
        "query_string": parts.query.encode(),
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
        "root_path": "",
    }
    status = 0
    response_headers: dict[str, str] = {}
    sizes: list[int] = []
    requested = False
    hang = asyncio.Event()

    async def receive() -> dict[str, Any]:
        nonlocal requested
        if not requested:
            requested = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await hang.wait()  # a client that stays connected
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
            response_headers.update({k.decode().lower(): v.decode() for k, v in message["headers"]})
        elif message["type"] == "http.response.body":
            sizes.append(len(message.get("body", b"")))
            if on_body is not None:
                on_body(message)

    await env.client.app(scope, receive, send)  # type: ignore[arg-type]
    return status, response_headers, sizes


def _drive_sync(env: Env, url: str, **kwargs: Any) -> tuple[int, dict[str, str], list[int]]:
    return asyncio.run(_drive(env, url, **kwargs))


# ---------------------------------------------------------------------------
# Criterion 1: bytes, and a type from the container and codec
# ---------------------------------------------------------------------------


class TestServesTheFile:
    def test_get_returns_the_files_exact_bytes(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track))

        assert response.status_code == 200
        assert response.content == track.data
        assert response.headers["content-length"] == str(track.size)

    @pytest.mark.parametrize(
        ("relative", "source", "container", "codec", "expected"),
        [
            ("a/one.mp3", MP3_SOURCE, Container.MP3, AudioCodec.MP3, "audio/mpeg"),
            ("a/two.flac", FLAC_SOURCE, Container.FLAC, AudioCodec.FLAC, "audio/flac"),
            ("a/three.m4a", M4A_SOURCE, Container.MP4, AudioCodec.AAC, "audio/mp4"),
        ],
    )
    def test_media_type_comes_from_the_registry(
        self,
        env: Env,
        relative: str,
        source: Path,
        container: Container,
        codec: AudioCodec,
        expected: str,
    ) -> None:
        seeded = env.add(relative, source=source, container=container, codec=codec)

        response = env.client.get(env.url(seeded))

        assert response.status_code == 200
        assert response.headers["content-type"] == expected

    def test_media_type_is_not_taken_from_the_extension(self, env: Env) -> None:
        """MP3 data catalogued as MP3 but named ``.flac``. A guess from the path
        says ``audio/flac``; the detected container and codec say otherwise."""
        seeded = env.add("Misnamed/really-an-mp3.flac")

        response = env.client.get(env.url(seeded))

        assert response.status_code == 200
        assert response.headers["content-type"] == "audio/mpeg"


# ---------------------------------------------------------------------------
# Criterion 2: expected revision
# ---------------------------------------------------------------------------


class TestExpectedRevision:
    def test_the_current_revision_streams(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track, revision=str(track.revision_id)))

        assert response.status_code == 200
        assert response.content == track.data

    def test_a_stale_revision_is_refused_and_sends_no_audio(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track, revision=str(uuid4())))

        assert response.status_code == 409
        assert response.json()["details"]["reason"] == "revision_stale"
        assert response.headers["content-type"].startswith("application/json")
        assert track.data is not None
        assert track.data[:256] not in response.content
        _no_leak(env, response)

    def test_a_stale_revision_is_refused_on_head_too(self, env: Env, track: Seeded) -> None:
        response = env.client.head(env.url(track, revision=str(uuid4())))

        assert response.status_code == 409

    def test_a_malformed_revision_is_a_validation_error(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track, revision="not-a-uuid"))

        assert response.status_code == 422


# ---------------------------------------------------------------------------
# Criterion 3: ranges, 416, full 200, and HEAD parity
# ---------------------------------------------------------------------------


class TestRanges:
    def test_no_range_is_200_with_the_full_length_and_advertises_ranges(
        self, env: Env, track: Seeded
    ) -> None:
        response = env.client.get(env.url(track))

        assert response.status_code == 200
        assert response.headers["accept-ranges"] == "bytes"
        assert int(response.headers["content-length"]) == track.size
        assert "content-range" not in response.headers

    def test_a_single_range_is_206_with_exact_content_range_and_length(
        self, env: Env, track: Seeded
    ) -> None:
        response = env.client.get(env.url(track), headers={"Range": "bytes=1000-1999"})

        assert response.status_code == 206
        assert response.headers["content-range"] == f"bytes 1000-1999/{track.size}"
        assert response.headers["content-length"] == "1000"
        assert response.content == track.data[1000:2000]  # type: ignore[index]

    def test_a_range_crossing_chunk_boundaries_is_byte_exact(self, env: Env, track: Seeded) -> None:
        start, end = CHUNK - 10, 2 * CHUNK + 10  # spans two 64 KiB chunk edges
        response = env.client.get(env.url(track), headers={"Range": f"bytes={start}-{end}"})

        assert response.status_code == 206
        assert response.content == track.data[start : end + 1]  # type: ignore[index]

    def test_an_open_ended_range_runs_to_the_end(self, env: Env, track: Seeded) -> None:
        start = track.size - 500
        response = env.client.get(env.url(track), headers={"Range": f"bytes={start}-"})

        assert response.status_code == 206
        assert response.headers["content-range"] == f"bytes {start}-{track.size - 1}/{track.size}"
        assert response.content == track.data[start:]  # type: ignore[index]

    def test_a_suffix_range_is_the_last_n_bytes(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track), headers={"Range": "bytes=-300"})

        assert response.status_code == 206
        assert response.content == track.data[-300:]  # type: ignore[index]
        assert response.headers["content-range"] == (
            f"bytes {track.size - 300}-{track.size - 1}/{track.size}"
        )

    def test_a_range_starting_past_the_end_is_416_naming_the_size(
        self, env: Env, track: Seeded
    ) -> None:
        response = env.client.get(env.url(track), headers={"Range": f"bytes={track.size}-"})

        assert response.status_code == 416
        assert response.headers["content-range"] == f"bytes */{track.size}"
        assert track.data is not None
        assert track.data[:256] not in response.content

    def test_a_malformed_range_header_is_400_not_ignored(self, env: Env, track: Seeded) -> None:
        """Starlette answers 400, which RFC 9110 permits. A test written for
        "ignore the header and serve 200" would fail here for the wrong reason."""
        for header in ("garbage", "bytes", "items=0-5", "bytes=,"):
            response = env.client.get(env.url(track), headers={"Range": header})
            assert response.status_code == 400, header
            assert response.content != track.data, header


class TestHeadParity:
    def test_the_route_declares_head(self, env: Env, track: Seeded) -> None:
        """FastAPI's ``@router.get`` yields ``methods={'GET'}`` only, so a route
        that forgets HEAD answers 405. The route table is not inspectable here
        (FastAPI wraps included routers), so the declaration is read from the
        ``Allow`` header of a 405 for a method the route does not accept."""
        response = env.client.post(env.url(track))

        assert response.status_code == 405
        allowed = {m.strip() for m in response.headers["allow"].split(",")}
        assert {"GET", "HEAD"} <= allowed

    def test_head_is_not_405(self, env: Env, track: Seeded) -> None:
        assert env.client.head(env.url(track)).status_code == 200

    def test_head_has_get_s_headers_and_no_body(self, env: Env, track: Seeded) -> None:
        got = env.client.get(env.url(track))
        head = env.client.head(env.url(track))

        assert head.status_code == got.status_code == 200
        assert head.content == b""
        for name in (
            "content-length",
            "content-type",
            "accept-ranges",
            "etag",
            "cache-control",
            "vary",
            "x-content-type-options",
            "last-modified",
        ):
            assert head.headers[name] == got.headers[name], name
        assert head.headers["content-length"] == str(track.size)

    def test_head_with_a_range_has_206_headers_and_no_body(self, env: Env, track: Seeded) -> None:
        head = env.client.head(env.url(track), headers={"Range": "bytes=10-19"})

        assert head.status_code == 206
        assert head.content == b""
        assert head.headers["content-range"] == f"bytes 10-19/{track.size}"
        assert head.headers["content-length"] == "10"

    def test_head_never_starts_a_body_stream(self, env: Env, track: Seeded) -> None:
        """Beyond the client's view: no message carries a single byte."""
        status, _, sizes = _drive_sync(env, env.url(track), method="HEAD")

        assert status == 200
        assert sum(sizes) == 0


# ---------------------------------------------------------------------------
# Criterion 4: awkward ranges, each tested, none unbounded
# ---------------------------------------------------------------------------


class TestAwkwardRanges:
    """What the endpoint does with each, observed rather than assumed."""

    def test_multi_range_is_supported_as_multipart_byteranges(
        self, env: Env, track: Seeded
    ) -> None:
        """Supported, not refused. Nothing in the player sends one."""
        response = env.client.get(env.url(track), headers={"Range": "bytes=0-9,100-109"})

        assert response.status_code == 206
        assert response.headers["content-type"].startswith("multipart/byteranges; boundary=")
        assert track.data is not None
        assert track.data[0:10] in response.content
        assert track.data[100:110] in response.content
        assert f"bytes 0-9/{track.size}".encode() in response.content
        assert f"bytes 100-109/{track.size}".encode() in response.content
        # The body is the two ranges plus framing, nowhere near the file.
        assert len(response.content) < 1024

    def test_overlapping_ranges_are_merged_not_served_twice(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track), headers={"Range": "bytes=0-99,50-149"})

        assert response.status_code == 206
        assert response.headers["content-range"] == f"bytes 0-149/{track.size}"
        assert response.content == track.data[0:150]  # type: ignore[index]

    def test_a_hundred_whole_file_ranges_cannot_multiply_the_read(
        self, env: Env, track: Seeded
    ) -> None:
        """The amplification attack: N overlapping whole-file ranges must cost
        one file, not N."""
        header = "bytes=" + ",".join(["0-"] * 100)
        response = env.client.get(env.url(track), headers={"Range": header})

        assert response.status_code == 206
        assert len(response.content) <= track.size

    def test_more_ranges_than_the_cap_is_ignored_and_serves_the_file_once(
        self, env: Env, track: Seeded
    ) -> None:
        """Above Starlette's 100-range cap the header is ignored: a plain 200
        of the whole file, read once. Observed, not refused; bounded either way."""
        header = "bytes=" + ",".join(f"{i * 2}-{i * 2}" for i in range(101))
        response = env.client.get(env.url(track), headers={"Range": header})

        assert response.status_code == 200
        assert response.content == track.data
        assert "content-range" not in response.headers

    def test_a_reversed_range_is_refused(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track), headers={"Range": "bytes=500-100"})

        assert response.status_code == 400
        assert response.content != track.data

    def test_a_zero_length_suffix_is_unsatisfiable(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track), headers={"Range": "bytes=-0"})

        assert response.status_code == 416
        assert response.headers["content-range"] == f"bytes */{track.size}"

    def test_a_single_byte_range_is_one_byte(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track), headers={"Range": "bytes=7-7"})

        assert response.status_code == 206
        assert response.content == track.data[7:8]  # type: ignore[index]
        assert response.headers["content-length"] == "1"

    def test_an_absurdly_large_end_is_clamped_to_the_file(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track), headers={"Range": "bytes=0-99999999999999999999"})

        assert response.status_code == 206
        assert response.headers["content-range"] == f"bytes 0-{track.size - 1}/{track.size}"
        assert len(response.content) == track.size

    @pytest.mark.parametrize("start", ["99999999999999999999", str(2**63), str(2**31)])
    def test_an_absurdly_large_start_is_unsatisfiable(
        self, env: Env, track: Seeded, start: str
    ) -> None:
        response = env.client.get(env.url(track), headers={"Range": f"bytes={start}-"})

        assert response.status_code == 416
        assert response.headers["content-range"] == f"bytes */{track.size}"

    def test_a_suffix_longer_than_the_file_is_the_whole_file_not_an_overread(
        self, env: Env, track: Seeded
    ) -> None:
        response = env.client.get(env.url(track), headers={"Range": "bytes=-99999999999"})

        assert response.status_code == 206
        assert len(response.content) == track.size

    def test_a_non_bytes_unit_is_refused(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track), headers={"Range": "pages=1-2"})

        assert response.status_code == 400

    def test_if_range_with_the_current_etag_honours_the_range(
        self, env: Env, track: Seeded
    ) -> None:
        etag = env.client.get(env.url(track)).headers["etag"]
        response = env.client.get(env.url(track), headers={"Range": "bytes=0-9", "If-Range": etag})

        assert response.status_code == 206

    def test_if_range_with_a_stale_etag_serves_the_whole_file(
        self, env: Env, track: Seeded
    ) -> None:
        response = env.client.get(
            env.url(track), headers={"Range": "bytes=0-9", "If-Range": '"stale"'}
        )

        assert response.status_code == 200
        assert response.content == track.data

    def test_a_range_with_no_unsatisfiable_input_never_exceeds_the_file(
        self, env: Env, track: Seeded
    ) -> None:
        """A sweep: whatever the range, the body is never larger than the file
        plus a small multipart frame."""
        headers = [
            "bytes=0-",
            "bytes=-1",
            "bytes=0-0,0-0,0-0",
            "bytes=0-1000000000",
            "bytes=5-,0-",
            "bytes=0-99,99-199,199-299",
            "bytes=" + ",".join(["-5"] * 50),
        ]
        for header in headers:
            response = env.client.get(env.url(track), headers={"Range": header})
            assert response.status_code in (200, 206), header
            assert len(response.content) <= track.size + 4096, header


# ---------------------------------------------------------------------------
# Criterion 5: path resolution, one rejection per test
# ---------------------------------------------------------------------------


class TestPathResolutionRefusals:
    def test_traversal_in_the_stored_path_is_refused(self, env: Env) -> None:
        secret = env.outside / "secret.mp3"
        shutil.copy2(MP3_SOURCE, secret)
        seeded = env.add("../outside-the-library/secret.mp3", write=False)

        response = env.client.get(env.url(seeded))

        assert response.status_code == 403
        assert response.json()["details"]["reason"] == "path_escaped"
        _no_leak(env, response)

    def test_deeper_traversal_is_refused(self, env: Env) -> None:
        seeded = env.add("Artist/../../outside-the-library/secret.mp3", write=False)

        response = env.client.get(env.url(seeded))

        assert response.status_code == 403
        assert response.json()["details"]["reason"] == "path_escaped"

    def test_an_absolute_stored_path_is_refused(self, env: Env) -> None:
        secret = env.outside / "absolute.mp3"
        shutil.copy2(MP3_SOURCE, secret)
        seeded = env.add(str(secret), write=False)

        response = env.client.get(env.url(seeded))

        assert response.status_code == 403
        assert response.json()["details"]["reason"] == "path_escaped"
        _no_leak(env, response)

    def test_a_browser_supplied_path_is_not_a_file_id(self, env: Env, track: Seeded) -> None:
        """The endpoint takes an internal ID only. A path in its place is not
        found by identity, and must not be resolved against the filesystem."""
        for attempt in (
            "../../../etc/passwd",
            str(track.path),
            "Artist/Album/track.mp3",
            "%2e%2e%2f%2e%2e%2fetc%2fpasswd",
        ):
            response = env.client.get(f"{API_PREFIX}/catalogue/files/{attempt}/audio")
            assert response.status_code in (404, 422), attempt
            assert track.data is not None
            assert track.data[:256] not in response.content, attempt
            _no_leak(env, response)

    def test_a_symlink_to_a_file_outside_the_library_is_refused(self, env: Env) -> None:
        target = env.outside / "real.mp3"
        shutil.copy2(MP3_SOURCE, target)
        link = env.root / "Linked" / "escape.mp3"
        link.parent.mkdir()
        link.symlink_to(target)
        info = target.stat()
        seeded = env.add("Linked/escape.mp3", write=False)
        # Make the revision match the target so only the symlink rule can refuse.
        _align_revision(env, seeded, size=info.st_size, mtime_ns=info.st_mtime_ns)

        response = env.client.get(env.url(seeded))

        # The containment check resolves links, so an escaping link is reported
        # as an escape; the final-component rule is the next test.
        assert response.status_code == 403
        assert response.json()["details"]["reason"] == "path_escaped"
        assert response.content != target.read_bytes()
        _no_leak(env, response)

    def test_a_symlinked_directory_escaping_the_root_is_refused(self, env: Env) -> None:
        target = env.outside / "behind-a-dir-link.mp3"
        shutil.copy2(MP3_SOURCE, target)
        (env.root / "dirlink").symlink_to(env.outside, target_is_directory=True)
        seeded = env.add("dirlink/behind-a-dir-link.mp3", write=False)
        _align_revision(env, seeded, size=target.stat().st_size, mtime_ns=target.stat().st_mtime_ns)

        response = env.client.get(env.url(seeded))

        assert response.status_code == 403
        assert response.json()["details"]["reason"] == "path_escaped"
        assert response.content != target.read_bytes()
        _no_leak(env, response)

    def test_a_symlink_that_stays_inside_the_library_is_still_refused(self, env: Env) -> None:
        """The rule is "the final component is not a symlink", not "the link
        escapes". An in-library link is refused too."""
        real = env.add("Real/real.mp3")
        link = env.root / "Real" / "alias.mp3"
        link.symlink_to(real.path)
        seeded = env.add("Real/alias.mp3", write=False)
        _align_revision(env, seeded, size=real.size, mtime_ns=real.path.stat().st_mtime_ns)

        response = env.client.get(env.url(seeded))

        assert response.status_code == 403
        assert response.json()["details"]["reason"] == "symlink_refused"

    def test_an_excluded_directory_is_refused(self, env: Env) -> None:
        seeded = env.add(f"{EXCLUDED}/Nested/track.mp3")

        response = env.client.get(env.url(seeded))

        assert response.status_code == 403
        assert response.json()["details"]["reason"] == "path_excluded"
        _no_leak(env, response)

    def test_the_quarantine_subtree_is_refused_even_if_the_row_says_present(self, env: Env) -> None:
        seeded = env.add(f"{QUARANTINE}/Deep/Nested/track.mp3", state=FileState.PRESENT)

        response = env.client.get(env.url(seeded))

        assert response.status_code == 403
        assert response.json()["details"]["reason"] == "file_quarantined"
        _no_leak(env, response)

    def test_a_previous_quarantine_location_is_refused(self, env: Env) -> None:
        seeded = env.add(f"{OLD_QUARANTINE}/track.mp3")

        response = env.client.get(env.url(seeded))

        assert response.status_code == 403
        assert response.json()["details"]["reason"] == "file_quarantined"

    def test_a_file_whose_state_is_quarantined_is_refused(self, env: Env) -> None:
        seeded = env.add("Artist/track.mp3", state=FileState.QUARANTINED)

        response = env.client.get(env.url(seeded))

        assert response.status_code == 403
        assert response.json()["details"]["reason"] == "file_quarantined"

    def test_a_quarantined_and_missing_file_reports_quarantine(self, env: Env) -> None:
        """ADR-0024's check order: the fact the owner needs wins. A file
        recorded as quarantined whose bytes are also gone from disk."""
        seeded = env.add("Artist/gone.mp3", state=FileState.QUARANTINED, write=False)

        response = env.client.get(env.url(seeded))

        assert response.json()["details"]["reason"] == "file_quarantined"

    def test_a_missing_file_under_quarantine_reports_missing_state_first(self, env: Env) -> None:
        """Recorded state is the catalogue's own finding; a path prefix is an
        inference. Where they disagree the finding wins (ADR-0024). ``missing``
        is only set after a complete-coverage scan, so the bytes have left the
        library and quarantine alike, and "quarantined" would mislead."""
        seeded = env.add(f"{QUARANTINE}/gone.mp3", state=FileState.MISSING, write=False)

        response = env.client.get(env.url(seeded))

        assert response.status_code == 404
        assert response.json()["details"]["reason"] == "file_missing"
        _no_leak(env, response)

    def test_none_of_the_refusals_send_audio_bytes(self, env: Env) -> None:
        """Across every 403 above: the body is JSON and never the file."""
        quarantined = env.add(f"{QUARANTINE}/q.mp3")
        excluded = env.add(f"{EXCLUDED}/e.mp3")
        for seeded in (quarantined, excluded):
            response = env.client.get(env.url(seeded))
            assert response.status_code == 403
            assert response.headers["content-type"].startswith("application/json")
            assert "etag" not in response.headers
            assert "accept-ranges" not in response.headers


def _align_revision(env: Env, seeded: Seeded, *, size: int, mtime_ns: int) -> None:
    revision = env.session.get(FileRevision, seeded.revision_id)
    assert revision is not None
    revision.size_bytes = size
    revision.mtime_ns = mtime_ns
    env.session.commit()


# ---------------------------------------------------------------------------
# Other refusals, and their status codes
# ---------------------------------------------------------------------------


class TestOtherRefusals:
    def test_an_unknown_id_is_404(self, env: Env) -> None:
        response = env.client.get(audio_url(uuid4()))

        assert response.status_code == 404
        assert response.json()["details"]["reason"] == "not_found"

    def test_a_file_that_is_not_audio_is_415(self, env: Env) -> None:
        seeded = env.add(
            "Artist/Album/cover.jpg",
            data=b"\xff\xd8\xff not music",
            state=FileState.UNSUPPORTED,
            container=None,
            codec=None,
            with_revision=False,
        )

        response = env.client.get(env.url(seeded))

        assert response.status_code == 415
        assert response.json()["details"]["reason"] == "not_audio"

    def test_audio_the_reader_could_not_parse_is_415(self, env: Env) -> None:
        seeded = env.add(
            "Artist/broken.mp3",
            data=b"not an mp3 at all",
            parse_status=ParseStatus.MALFORMED,
            container=None,
            codec=None,
        )

        response = env.client.get(env.url(seeded))

        assert response.status_code == 415
        assert response.json()["details"]["reason"] == "unsupported_format"

    def test_a_file_with_no_scanned_revision_is_409(self, env: Env) -> None:
        seeded = env.add("Artist/unscanned.mp3", with_revision=False)

        response = env.client.get(env.url(seeded))

        assert response.status_code == 409
        assert response.json()["details"]["reason"] == "no_revision"


# ---------------------------------------------------------------------------
# Criterion 6: missing or replaced on disk
# ---------------------------------------------------------------------------


class TestDiskDrift:
    def test_a_file_deleted_since_the_scan_does_not_stream(self, env: Env, track: Seeded) -> None:
        track.path.unlink()

        response = env.client.get(env.url(track))

        assert response.status_code == 404
        assert response.json()["details"]["reason"] == "file_missing"
        assert response.headers["content-type"].startswith("application/json")
        _no_leak(env, response, track.path.name, "Artist/Album")

    def test_a_file_the_catalogue_records_as_missing_does_not_stream(self, env: Env) -> None:
        seeded = env.add("Artist/lost.mp3", state=FileState.MISSING)

        response = env.client.get(env.url(seeded))

        assert response.status_code == 404
        assert response.json()["details"]["reason"] == "file_missing"
        _no_leak(env, response)

    def test_a_file_replaced_with_different_bytes_does_not_stream(
        self, env: Env, track: Seeded
    ) -> None:
        track.path.write_bytes(b"replacement bytes of another length")

        response = env.client.get(env.url(track))

        assert response.status_code == 409
        assert response.json()["details"]["reason"] == "changed_on_disk"
        assert b"replacement bytes" not in response.content
        _no_leak(env, response, track.path.name)

    def test_a_same_size_replacement_with_a_new_mtime_does_not_stream(
        self, env: Env, track: Seeded
    ) -> None:
        """Size alone would pass. mtime is the second half of stat identity."""
        assert track.data is not None
        track.path.write_bytes(b"X" * track.size)
        os.utime(track.path, ns=(1_000_000_000, 1_000_000_000))

        response = env.client.get(env.url(track))

        assert response.status_code == 409
        assert response.json()["details"]["reason"] == "changed_on_disk"
        assert b"XXXXXXXX" not in response.content

    def test_a_directory_in_place_of_the_file_does_not_stream(
        self, env: Env, track: Seeded
    ) -> None:
        track.path.unlink()
        track.path.mkdir()

        response = env.client.get(env.url(track))

        assert response.status_code in (404, 409)
        assert response.headers["content-type"].startswith("application/json")
        _no_leak(env, response)

    def test_a_refusal_names_no_path_and_no_credential_in_body_or_headers(
        self, env: Env, track: Seeded
    ) -> None:
        """The safety criterion, over every reason that can be produced from a
        seeded row. Asserted on the body *and* the headers *and* the cookie."""
        quarantined = env.add(f"{QUARANTINE}/q.mp3")
        excluded = env.add(f"{EXCLUDED}/e.mp3")
        escaped = env.add("../outside-the-library/x.mp3", write=False)
        track.path.write_bytes(b"changed")
        cases = [track, quarantined, excluded, escaped, env.add("Artist/nope.mp3", write=False)]
        for seeded in cases:
            response = env.client.get(env.url(seeded))
            assert response.status_code >= 400
            _no_leak(env, response, seeded.path.name)

    def test_the_refusal_is_not_logged_with_a_path(
        self, env: Env, track: Seeded, capsys: pytest.CaptureFixture[str]
    ) -> None:
        track.path.write_bytes(b"changed")

        env.client.get(env.url(track))

        captured = capsys.readouterr()
        logged = captured.out + captured.err
        assert str(env.root) not in logged
        assert track.path.name not in logged


# ---------------------------------------------------------------------------
# Criterion 7: authentication, and no stream started
# ---------------------------------------------------------------------------


class _StreamTripwire:
    """Records every way a response body could begin."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.ledger = ReadLedger(root)
        self.ledger.install(monkeypatch)
        self.responses_started = 0
        original = FileResponse.__call__
        tripwire = self

        async def counting(self_: FileResponse, scope: Any, receive: Any, send: Any) -> None:
            tripwire.responses_started += 1
            await original(self_, scope, receive, send)

        monkeypatch.setattr(FileResponse, "__call__", counting)

    def assert_nothing_began(self) -> None:
        assert self.responses_started == 0, "a FileResponse began streaming"
        assert self.ledger.opens == [], "the library file was opened"
        assert self.ledger.bytes_read == 0


class TestAuthentication:
    @pytest.mark.parametrize("method", ["GET", "HEAD"])
    def test_no_cookie_is_401_and_starts_no_stream(
        self, env: Env, track: Seeded, monkeypatch: pytest.MonkeyPatch, method: str
    ) -> None:
        tripwire = _StreamTripwire(env.root, monkeypatch)
        env.client.cookies.clear()

        response = env.client.request(method, env.url(track))

        assert response.status_code == 401
        assert response.headers["content-type"].startswith("application/json") or method == "HEAD"
        assert "accept-ranges" not in response.headers
        assert "etag" not in response.headers
        assert track.data is not None
        assert track.data[:256] not in response.content
        tripwire.assert_nothing_began()

    def test_a_ranged_request_without_a_cookie_starts_no_stream(
        self, env: Env, track: Seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tripwire = _StreamTripwire(env.root, monkeypatch)
        env.client.cookies.clear()

        response = env.client.get(env.url(track), headers={"Range": "bytes=0-99"})

        assert response.status_code == 401
        assert "content-range" not in response.headers
        tripwire.assert_nothing_began()

    def test_a_forged_cookie_starts_no_stream(
        self, env: Env, track: Seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tripwire = _StreamTripwire(env.root, monkeypatch)
        env.client.cookies.clear()
        env.client.cookies.set(SESSION_COOKIE, "Zm9yZ2Vk.MjAwMDAwMDAwMA.Zm9yZ2Vk")

        response = env.client.get(env.url(track))

        assert response.status_code == 401
        tripwire.assert_nothing_began()

    def test_an_expired_session_is_401_and_starts_no_stream(
        self, env: Env, track: Seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert env.client.get(env.url(track)).status_code == 200  # valid now
        tripwire = _StreamTripwire(env.root, monkeypatch)
        lifetime = env.settings.session_lifetime_seconds
        real_time = time.time
        monkeypatch.setattr(time, "time", lambda: real_time() + lifetime + 60)

        response = env.client.get(env.url(track))

        assert response.status_code == 401
        assert track.data is not None
        assert track.data[:256] not in response.content
        tripwire.assert_nothing_began()

    def test_a_logged_out_session_cannot_fetch_audio(self, env: Env, track: Seeded) -> None:
        assert env.client.post(f"{API_PREFIX}/auth/logout").status_code in (200, 204)
        env.client.cookies.clear()

        assert env.client.get(env.url(track)).status_code == 401

    def test_the_stream_is_unauthenticated_at_the_asgi_layer_too(
        self, env: Env, track: Seeded
    ) -> None:
        """Below the HTTP client: no ``http.response.body`` carries file bytes."""
        env.client.cookies.clear()
        env.client.cookies.set(SESSION_COOKIE, "forged")

        status, headers, sizes = _drive_sync(env, env.url(track))

        assert status == 401
        assert "etag" not in headers
        assert sum(sizes) < 256  # the JSON refusal, not 176 KiB of audio

    def test_a_token_in_the_url_does_not_authenticate(self, env: Env, track: Seeded) -> None:
        token = env.client.cookies.get(SESSION_COOKIE)
        env.client.cookies.clear()

        for query in (f"token={token}", f"access_token={token}", f"session={token}"):
            response = env.client.get(f"{env.url(track)}?{query}")
            assert response.status_code == 401, query


# ---------------------------------------------------------------------------
# Criterion 8: caching, and no token anywhere
# ---------------------------------------------------------------------------


class TestResponseHeaders:
    def test_caching_and_sniffing_headers(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track))

        assert response.headers["cache-control"] == "private, no-cache"
        assert response.headers["vary"] == "Cookie"
        assert response.headers["x-content-type-options"] == "nosniff"

    def test_the_etag_is_the_revisions_content_hash_strongly_quoted(
        self, env: Env, track: Seeded
    ) -> None:
        response = env.client.get(env.url(track))

        assert response.headers["etag"] == f'"{track.sha256}"'
        assert not response.headers["etag"].startswith("W/")

    def test_there_is_no_content_disposition(self, env: Env, track: Seeded) -> None:
        for response in (
            env.client.get(env.url(track)),
            env.client.get(env.url(track), headers={"Range": "bytes=0-9"}),
            env.client.head(env.url(track)),
        ):
            assert "content-disposition" not in response.headers

    def test_cache_headers_survive_a_range_response(self, env: Env, track: Seeded) -> None:
        response = env.client.get(env.url(track), headers={"Range": "bytes=0-9"})

        assert response.headers["cache-control"] == "private, no-cache"
        assert response.headers["vary"] == "Cookie"

    def test_no_credential_appears_in_a_success_response_or_a_log_line(
        self, env: Env, track: Seeded, capsys: pytest.CaptureFixture[str]
    ) -> None:
        token = env.client.cookies.get(SESSION_COOKIE)
        assert token

        response = env.client.get(env.url(track), headers={"Range": "bytes=0-9"})

        assert token not in repr(dict(response.headers))
        assert "set-cookie" not in response.headers
        captured = capsys.readouterr()
        logged = captured.out + captured.err
        assert token not in logged
        assert PASSWORD not in logged
        assert str(env.root) not in logged


# ---------------------------------------------------------------------------
# Criterion 9: chunked transfer, not whole-file buffering
# ---------------------------------------------------------------------------


class TestChunkedTransfer:
    """What proves streaming is not a header. It is the *shape of what the
    application sends to the server*: the ASGI body messages and the memory the
    process holds while it sends them.

    ``TestClient`` is not used here because it reassembles the body and so
    cannot distinguish a stream from a buffer; ``Content-Length`` and
    ``Accept-Ranges`` are the same either way. These tests call the ASGI app
    and look at each ``http.response.body`` message.
    """

    def test_a_full_response_is_sent_as_many_bounded_messages(self, env: Env, big: Seeded) -> None:
        status, headers, sizes = _drive_sync(env, env.url(big))

        assert status == 200
        assert headers["content-length"] == str(BIG_SIZE)
        assert sum(sizes) == BIG_SIZE
        assert max(sizes) <= CHUNK, "a message exceeded the chunk bound"
        # 8 MiB in 64 KiB chunks is 128 messages. A buffered body is one.
        assert len(sizes) >= BIG_SIZE // CHUNK

    def test_a_range_response_is_chunked_too(self, env: Env, big: Seeded) -> None:
        status, _, sizes = _drive_sync(env, env.url(big), range_header=f"bytes=0-{BIG_SIZE - 1}")

        assert status == 206
        assert sum(sizes) == BIG_SIZE
        assert max(sizes) <= CHUNK
        assert len(sizes) >= BIG_SIZE // CHUNK

    def test_the_first_chunk_is_sent_before_the_rest_of_the_file_is_read(
        self, env: Env, big: Seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The direct proof. When the first body message goes out, the server
        has read about one chunk of an 8 MiB file, not all of it. A
        read-it-all-then-send implementation reads 8 MiB first."""
        ledger = ReadLedger(env.root)
        ledger.install(monkeypatch)
        read_at_first_message: list[int] = []

        def on_body(_message: dict[str, Any]) -> None:
            if not read_at_first_message:
                read_at_first_message.append(ledger.bytes_read)

        status, _, _ = _drive_sync(env, env.url(big), on_body=on_body)

        assert status == 200
        assert read_at_first_message, "no body message was sent"
        assert 0 < read_at_first_message[0] <= 2 * CHUNK
        assert ledger.bytes_read == BIG_SIZE  # and it did read it all, eventually

    def test_peak_memory_while_serving_is_a_small_fraction_of_the_file(
        self, env: Env, big: Seeded
    ) -> None:
        tracemalloc.start()
        try:
            tracemalloc.reset_peak()
            baseline, _ = tracemalloc.get_traced_memory()
            status, _, sizes = _drive_sync(env, env.url(big))
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        assert status == 200
        assert sum(sizes) == BIG_SIZE
        assert peak - baseline < BIG_SIZE // 4, (
            f"peak {peak - baseline} bytes while serving {BIG_SIZE}: the body was buffered"
        )

    def test_concurrent_range_requests_stay_bounded(self, env: Env, big: Seeded) -> None:
        """Several simultaneous large ranges: every message is bounded and
        total memory stays well under what buffering even one of them costs."""
        ranges = [
            f"bytes=0-{BIG_SIZE // 2}",
            f"bytes={BIG_SIZE // 4}-",
            f"bytes={BIG_SIZE // 2}-{BIG_SIZE - 1}",
            "bytes=-4194304",
        ]
        tracemalloc.start()
        try:
            tracemalloc.reset_peak()
            baseline, _ = tracemalloc.get_traced_memory()
            with ThreadPoolExecutor(max_workers=len(ranges)) as pool:
                results = list(
                    pool.map(lambda r: _drive_sync(env, env.url(big), range_header=r), ranges)
                )
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        total = 0
        for status, _, sizes in results:
            assert status == 206
            assert max(sizes) <= CHUNK
            total += sum(sizes)
        assert total > 2 * BIG_SIZE  # far more served than could ever be resident
        assert peak - baseline < BIG_SIZE // 2

    def test_no_database_connection_is_held_while_the_body_streams(
        self, env: Env, big: Seeded
    ) -> None:
        """ADR-0024's pool trap: five concurrent seeks must not exhaust a pool
        of five. At every body message, nothing is checked out."""
        pool = env.engine.pool
        # The test's own ``db_session`` fixture holds one connection on this
        # engine; only connections taken *during* the request count.
        baseline = pool.checkedout()  # type: ignore[attr-defined]
        checked_out: list[int] = []

        def on_body(_message: dict[str, Any]) -> None:
            checked_out.append(pool.checkedout())  # type: ignore[attr-defined]

        status, _, sizes = _drive_sync(env, env.url(big), on_body=on_body)

        assert status == 200
        assert len(checked_out) == len(sizes) > 1
        assert max(checked_out) == baseline


# ---------------------------------------------------------------------------
# Criterion 10: a range does not re-read or re-hash the whole file
# ---------------------------------------------------------------------------


class TestRangesDoNotReadTheWholeFile:
    """Counted bytes, not elapsed time.

    Any implementation that re-hashes or re-reads a file does so through
    ``open``/``os.read``, so :class:`ReadLedger` sees it. A *zero* from an
    instrument that cannot see is worthless, so the first test is the control:
    a full GET must register the whole file. Only then is a small read for a
    small range evidence.
    """

    def test_control_the_ledger_sees_a_full_read(
        self, env: Env, big: Seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ledger = ReadLedger(env.root)
        ledger.install(monkeypatch)

        response = env.client.get(env.url(big))

        assert response.status_code == 200
        assert ledger.opens, "the ledger saw no open: the instrument is blind"
        assert ledger.bytes_read >= BIG_SIZE, "the ledger missed reads: the instrument is blind"

    def test_control_the_ledger_sees_a_whole_file_hash(
        self, env: Env, big: Seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """What a re-hash would look like to the ledger."""
        ledger = ReadLedger(env.root)
        ledger.install(monkeypatch)

        with open(big.path, "rb") as handle:  # noqa: PTH123
            digest = hashlib.sha256()
            while block := handle.read(CHUNK):
                digest.update(block)

        assert ledger.bytes_read == BIG_SIZE

    @pytest.mark.parametrize(
        ("range_header", "expected"),
        [
            ("bytes=0-99", 100),
            (f"bytes={BIG_SIZE // 2}-{BIG_SIZE // 2 + 99}", 100),
            (f"bytes={BIG_SIZE - 100}-", 100),
            ("bytes=-100", 100),
            ("bytes=0-0", 1),
        ],
    )
    def test_a_small_range_reads_only_that_range(
        self,
        env: Env,
        big: Seeded,
        monkeypatch: pytest.MonkeyPatch,
        range_header: str,
        expected: int,
    ) -> None:
        ledger = ReadLedger(env.root)
        ledger.install(monkeypatch)

        response = env.client.get(env.url(big), headers={"Range": range_header})

        assert response.status_code == 206
        assert len(response.content) == expected
        # The range, and nothing more. 4 KiB of slack for a buffered reader's
        # readahead; a re-hash would be 8 MiB.
        assert ledger.bytes_read <= expected + 4096, (
            f"read {ledger.bytes_read} bytes to serve {expected}"
        )

    def test_a_range_is_not_a_re_hash_the_etag_is_the_recorded_hash(self, env: Env) -> None:
        """A second, independent line of evidence. The revision records a hash
        that is *not* the file's real SHA-256. If the endpoint re-hashed the
        file it would either refuse or serve the real digest; it serves what the
        catalogue recorded."""
        recorded = "ab" * 32
        seeded = env.add("Artist/recorded-hash.mp3", sha256=recorded)
        real = hashlib.sha256(seeded.path.read_bytes()).hexdigest()
        assert real != recorded

        response = env.client.get(env.url(seeded), headers={"Range": "bytes=0-9"})

        assert response.status_code == 206
        assert response.headers["etag"] == f'"{recorded}"'

    def test_a_head_reads_no_bytes_at_all(
        self, env: Env, big: Seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ledger = ReadLedger(env.root)
        ledger.install(monkeypatch)

        response = env.client.head(env.url(big))

        assert response.status_code == 200
        assert ledger.bytes_read == 0

    def test_a_refused_revision_reads_no_bytes(
        self, env: Env, big: Seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ledger = ReadLedger(env.root)
        ledger.install(monkeypatch)

        response = env.client.get(env.url(big, revision=str(uuid4())))

        assert response.status_code == 409
        assert ledger.bytes_read == 0

    def test_repeated_seeks_do_not_accumulate_reads(
        self, env: Env, big: Seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A player seeking around: twenty small ranges cost twenty small reads."""
        ledger = ReadLedger(env.root)
        ledger.install(monkeypatch)

        for index in range(20):
            start = index * 400_000
            response = env.client.get(
                env.url(big), headers={"Range": f"bytes={start}-{start + 999}"}
            )
            assert response.status_code == 206

        assert ledger.bytes_read <= 20 * (1000 + 4096)
        assert ledger.bytes_read < BIG_SIZE // 10

    def test_resolution_does_not_leak_descriptors(self, env: Env, track: Seeded) -> None:
        """Count live descriptors on Linux and macOS (ADR-0024)."""
        fd_dir = Path("/proc/self/fd")
        if not fd_dir.is_dir():
            fd_dir = Path("/dev/fd")
        if not fd_dir.is_dir():
            pytest.skip("No descriptor directory on this platform")
        # Some systems expose a fixed list of slots. Prove this directory
        # reports live descriptors before relying on it for the leak check.
        from contextlib import ExitStack

        baseline = len(list(fd_dir.iterdir()))
        with ExitStack() as opened:
            for _ in range(8):
                opened.enter_context(track.path.open("rb"))
            assert len(list(fd_dir.iterdir())) >= baseline + 5

        env.client.get(env.url(track))  # warm-up: pools, imports
        before = len(list(fd_dir.iterdir()))

        for _ in range(50):
            env.client.get(env.url(track), headers={"Range": "bytes=0-9"})

        after = len(list(fd_dir.iterdir()))
        assert after - before <= 3, f"{after - before} descriptors leaked over 50 requests"


# ---------------------------------------------------------------------------
# Criterion 11: read-only, no new write path
# ---------------------------------------------------------------------------


class TestNothingIsWritten:
    def test_serving_leaves_the_library_byte_and_mtime_identical(
        self, env: Env, track: Seeded
    ) -> None:
        """Against ``tmp_path`` only, never a real library."""
        before = {
            path: (path.stat().st_size, path.stat().st_mtime_ns, path.read_bytes())
            for path in env.root.rglob("*")
            if path.is_file()
        }
        listing = sorted(p.relative_to(env.root).as_posix() for p in env.root.rglob("*"))

        env.client.get(env.url(track))
        env.client.get(env.url(track), headers={"Range": "bytes=0-9"})
        env.client.head(env.url(track))

        after = {
            path: (path.stat().st_size, path.stat().st_mtime_ns, path.read_bytes())
            for path in env.root.rglob("*")
            if path.is_file()
        }
        assert after == before
        assert sorted(p.relative_to(env.root).as_posix() for p in env.root.rglob("*")) == listing

    def test_the_endpoint_opens_files_read_only(
        self, env: Env, track: Seeded, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        flags_seen: list[int] = []
        real_open = os.open
        root = str(env.root)

        def spying(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            if os.fspath(path).startswith(root):
                flags_seen.append(flags)
            return real_open(path, flags, *args, **kwargs)

        monkeypatch.setattr(os, "open", spying)

        assert env.client.get(env.url(track)).status_code == 200

        writing = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
        assert flags_seen
        assert all(flag & writing == 0 for flag in flags_seen)
