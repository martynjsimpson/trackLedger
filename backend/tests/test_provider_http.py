"""What leaves for MusicBrainz and how each answer is classed, over a real socket (ADR-0053)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.stub_musicbrainz import VERSION, Answer, found, recording, serve
from trackledger.providers import http as transport
from trackledger.providers.contract import Outcome, Reply

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.stub_musicbrainz import Stub

MBID = "4c49ff0b-4824-423b-bb84-0fa97a5a7679"


@pytest.fixture
def stub() -> Iterator[Stub]:
    with serve() as server:
        yield server


def ask(stub: Stub, request: str | None = None) -> Reply:
    provider = stub.provider()
    connection = provider.connect()
    try:
        return provider.send(connection, request or provider.search_request("recording:x"))
    finally:
        connection.close()


def test_each_call_sends_these_bytes_and_no_licensed_extras(stub: Stub) -> None:
    provider = stub.provider()

    for path in (
        provider.recording_request(MBID),
        provider.isrc_request("GB28K1100036"),
        provider.search_request('recording:("Caf\u00e9 & Co") AND artist:("A")'),
    ):
        ask(stub, path)

    assert [r.raw.split(b"\r\n")[0] for r in stub.requests] == [
        f"GET /ws/2/recording/{MBID}?fmt=json"
        "&inc=artist-credits+isrcs+releases+release-groups+media HTTP/1.1".encode(),
        b"GET /ws/2/isrc/GB28K1100036?fmt=json&inc=artist-credits HTTP/1.1",
        b"GET /ws/2/recording?fmt=json&limit=10&query="
        b"recording%3A%28%22Caf%C3%A9+%26+Co%22%29+AND+artist%3A%28%22A%22%29 HTTP/1.1",
    ]
    agent = f"TrackLedger/{VERSION} ( https://github.com/martynjsimpson/trackLedger )"
    for request in stub.requests:
        headers = sorted(request.raw.split(b"\r\n\r\n")[0].split(b"\r\n")[1:])
        assert headers == sorted(
            [
                f"Host: 127.0.0.1:{stub.port}".encode(),
                f"User-Agent: {agent}".encode(),
                b"Accept: application/json",
                b"Accept-Encoding: identity",
                b"Connection: close",
            ]
        )


@pytest.mark.parametrize(
    ("answer", "outcome", "retry_after"),
    [
        (Answer(429, headers={"Retry-After": "7"}), Outcome.THROTTLED, 7.0),
        (
            Answer(503, headers={"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}),
            Outcome.THROTTLED,
            0.0,
        ),
        (Answer(503), Outcome.THROTTLED, None),
        (Answer(503, headers={"Retry-After": "9" * 20}), Outcome.THROTTLED, 86_400.0),
        (Answer(503, headers={"Retry-After": "9" * 400}), Outcome.THROTTLED, 86_400.0),
        (Answer(502), Outcome.TRANSIENT, None),
        (Answer(401), Outcome.AUTHENTICATION, None),
        (Answer(404), Outcome.NO_MATCH, None),
        (Answer(body=b"<html>"), Outcome.TRANSIENT, None),
        (Answer(body=b'{"error": "busy"}'), Outcome.TRANSIENT, None),
        (Answer(body=b'{"recordings": [', short_by=20), Outcome.TRANSIENT, None),
        (Answer(body=b" " * (transport.MAX_BODY_BYTES + 1)), Outcome.PERMANENT, None),
    ],
    ids=[
        "429",
        "503-date",
        "503",
        "503-huge",
        "503-enormous",
        "502",
        "401",
        "404",
        "not-json",
        "not-an-answer",
        "cut-off",
        "too-large",
    ],
)
def test_an_answer_is_classed_and_never_mistaken_for_no_match(
    stub: Stub, answer: Answer, outcome: Outcome, retry_after: float | None
) -> None:
    stub.answer = lambda _request: answer

    reply = ask(stub)

    assert (reply.outcome, reply.retry_after, reply.recordings) == (outcome, retry_after, [])


def test_a_redirect_is_not_followed(stub: Stub) -> None:
    with serve() as elsewhere:
        stub.answer = lambda _request: Answer(
            302, headers={"Location": f"http://127.0.0.1:{elsewhere.port}/ws/2/recording"}
        )

        assert ask(stub).outcome is Outcome.PERMANENT
        assert elsewhere.requests == []
    assert len(stub.requests) == 1


def test_an_answer_that_does_not_come_is_a_timeout(
    stub: Stub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transport, "SOCKET_TIMEOUT", 0.1)
    stub.answer = lambda _request: Answer(delay=0.5)

    reply = ask(stub)

    assert (reply.outcome, reply.detail) == (Outcome.TRANSIENT, "TimeoutError")


@pytest.mark.parametrize("tracks", ["track", "tracks"], ids=["search", "lookup"])
def test_a_release_keeps_what_choosing_an_album_needs(stub: Stub, tracks: str) -> None:
    medium = {"position": 2, "format": "Vinyl", "track-offset": 3, tracks: [{"number": "B1"}]}
    release = {
        "title": "Tones",
        "status": "Official",
        "artist-credit": [{"name": "Various", "artist": {"id": MBID, "name": "Various"}}],
        "release-group": {"primary-type": "Album", "first-release-date": "1998-04-17"},
    }
    stub.answer = lambda _request: found(
        recording("One", "A", releases=[release | {"media": [medium]}, release | {"media": []}])
    )
    placed, unplaced = ask(stub).recordings[0].releases
    assert (
        placed.items()
        >= {
            "status": "Official",
            "credit": "Various",
            "artist_ids": [MBID],
            "group_first_date": "1998-04-17",
            "disc": 2,
            "track": 4,
            "format": "Vinyl",
        }.items()
    )
    assert (unplaced["disc"], unplaced["track"]) == (None, None)
