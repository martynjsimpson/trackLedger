"""The AcoustID adapter: the text it sends, and what it makes of each answer.

``compress`` is held to ``fpcalc`` itself, because nothing but AcoustID would
otherwise notice it drifting (ADR-0086).
"""

from __future__ import annotations

import http.client
import json
import shutil
import subprocess
import uuid
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs

import pytest

from tests.stub_musicbrainz import Answer, serve
from tests.test_fingerprint import fpcalc_required
from trackledger.analysis.fingerprint import compress
from trackledger.providers.acoustid import AcoustID
from trackledger.providers.contract import Outcome

if TYPE_CHECKING:
    from pathlib import Path

    from tests.stub_musicbrainz import Stub
    from trackledger.providers.contract import Reply

APP_KEY, USER_KEY = "app-key-S3CRET", "user-key-S3CRET"


def adapter(stub: Stub) -> AcoustID:
    return AcoustID(
        "9.9.9",
        APP_KEY,
        USER_KEY,
        host="127.0.0.1",
        port=stub.port,
        connection_class=http.client.HTTPConnection,
    )


def ask(stub: Stub) -> Reply:
    provider = adapter(stub)
    connection = provider.connect()
    try:
        return provider.send(connection, provider.fingerprint_request("AQAAtext_-", 200.4))
    finally:
        connection.close()


@fpcalc_required
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")
@pytest.mark.parametrize("seconds", [5, 150], ids=["short", "over 120 seconds"])
def test_compress_writes_what_fpcalc_writes(tmp_path: Path, seconds: int) -> None:
    audio = tmp_path / "noise.wav"
    source = f"anoisesrc=seed=3:duration={seconds}"
    subprocess.run(  # noqa: S603
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, str(audio)],  # noqa: S607
        check=True,
        timeout=60,
    )

    def fpcalc(*options: str) -> Any:
        command = ["fpcalc", "-json", "-algorithm", "2", *options, str(audio)]
        done = subprocess.run(  # noqa: S603
            command, check=True, capture_output=True, timeout=60
        )
        return json.loads(done.stdout)["fingerprint"]

    # All of it, as an analysis with a longer length setting would have stored.
    stored = [value & 0xFFFFFFFF for value in fpcalc("-raw", "-length", "0")]

    assert compress(stored) == fpcalc("-length", "120")


def test_a_lookup_sends_four_fields_to_one_path_with_the_keys_in_headers() -> None:
    with serve() as stub:
        stub.answer = lambda _request: Answer(body=b'{"status": "ok", "results": []}')
        ask(stub)

    (request,) = stub.requests
    head = request.raw.split(b"\r\n\r\n")[0].decode()
    assert head.startswith("POST /v2/lookup HTTP/1.1\r\n")
    assert f"Acoustid-App-Key: {APP_KEY}\r\n" in head
    assert f"Acoustid-User-Key: {USER_KEY}" in head
    assert "Content-Type: application/x-www-form-urlencoded\r\n" in head
    assert parse_qs(request.body.decode()) == {
        "format": ["json"],
        "meta": ["recordingids"],
        "duration": ["200"],
        "fingerprint": ["AQAAtext_-"],
    }
    assert APP_KEY.encode() not in request.body and USER_KEY.encode() not in request.body


def error(code: int, status: int) -> Answer:
    document = {"status": "error", "error": {"code": code, "message": f"echo of {APP_KEY}"}}
    return Answer(status, json.dumps(document).encode())


@pytest.mark.parametrize(
    ("answer", "outcome", "detail"),
    [
        (error(4, 400), Outcome.AUTHENTICATION, "application_key"),
        (error(17, 400), Outcome.AUTHENTICATION, "application_key"),
        (error(6, 400), Outcome.AUTHENTICATION, "user_key"),
        (error(21, 400), Outcome.AUTHENTICATION, "user_key"),
        (error(12, 403), Outcome.AUTHENTICATION, "access"),
        (error(99, 401), Outcome.AUTHENTICATION, "access"),
        # The code decides, whatever the status says.
        (error(4, 200), Outcome.AUTHENTICATION, "application_key"),
        (Answer(403, b"<html>"), Outcome.AUTHENTICATION, "access"),
        (error(14, 429), Outcome.THROTTLED, "error 14"),
        (error(13, 503), Outcome.THROTTLED, "error 13"),
        (Answer(429, b""), Outcome.THROTTLED, "HTTP 429"),
        (error(5, 500), Outcome.TRANSIENT, "error 5"),
        (Answer(502, b""), Outcome.TRANSIENT, "HTTP 502"),
        (Answer(200, b"{oops"), Outcome.TRANSIENT, "invalid JSON"),
        (Answer(200, b"[]"), Outcome.TRANSIENT, "invalid JSON"),
        (Answer(200, b'{"status": "ok"}'), Outcome.TRANSIENT, "invalid JSON"),
        (Answer(200, b'{"status": "ok", "results": [7]}'), Outcome.TRANSIENT, "invalid JSON"),
        (error(3, 400), Outcome.PERMANENT, "error 3"),
        (error(8, 400), Outcome.PERMANENT, "error 8"),
        (Answer(404, b""), Outcome.PERMANENT, "HTTP 404"),
        (Answer(200, b'{"status": "ok", "results": []}'), Outcome.NO_MATCH, ""),
        (Answer(200, b'{"status": "ok", "results": [{"id": "x"}]}'), Outcome.NO_MATCH, ""),
    ],
)
def test_an_answer_is_classed_and_a_refusal_is_never_no_match(
    answer: Answer, outcome: Outcome, detail: str
) -> None:
    with serve() as stub:
        stub.answer = lambda _request: answer
        reply = ask(stub)

    assert (reply.outcome, reply.detail) == (outcome, detail)
    assert not reply.recordings
    assert "S3CRET" not in repr(reply)


def test_recording_ids_come_best_first_without_repeats_and_no_more_than_five() -> None:
    ids = [str(uuid.UUID(int=number)) for number in range(1, 8)]
    results = [
        {"recordings": [{"id": ids[6]}]},  # no score: last
        {"score": 0.5, "recordings": [{"id": ids[2]}, {"id": ids[0]}]},
        {"score": 0.9, "recordings": [{"id": ids[0]}, {"id": "not-an-id"}, {}, {"id": ids[1]}]},
        {"score": 0.4, "recordings": [{"id": ids[3]}, {"id": ids[4]}, {"id": ids[5]}]},
    ]
    with serve() as stub:
        body = json.dumps({"status": "ok", "results": results}).encode()
        stub.answer = lambda _request: Answer(body=body)
        reply = ask(stub)

    assert reply.outcome is Outcome.FOUND
    assert [recording.recording_id for recording in reply.recordings] == ids[:5]
