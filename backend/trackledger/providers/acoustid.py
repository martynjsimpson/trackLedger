"""AcoustID: how it is asked about a fingerprint, and how it answers (``docs/PROVIDERS.md``)."""

from __future__ import annotations

import http.client
import json
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from trackledger.providers import http as transport
from trackledger.providers.contract import Outcome, Recording, Reply

__all__ = ["AcoustID"]

_HOST = "api.acoustid.org"
_PATH = "/v2/lookup"
_PROJECT_URL = "https://github.com/martynjsimpson/trackLedger"
#: Seconds between the starts of two requests. AcoustID allows three a second.
INTERVAL = 0.4
#: Seconds a busy answer is waited out. Shorter than MusicBrainz's: a lookup can
#: do without this one.
BUSY_BUDGET_SECONDS = 300.0
_MAX_RECORDINGS = 5

#: What AcoustID's error codes mean for us. Its own message is never kept.
_ERRORS: dict[int, tuple[Outcome, str]] = {
    4: (Outcome.AUTHENTICATION, "application_key"),
    5: (Outcome.TRANSIENT, "error 5"),
    6: (Outcome.AUTHENTICATION, "user_key"),
    12: (Outcome.AUTHENTICATION, "access"),
    13: (Outcome.THROTTLED, "error 13"),
    14: (Outcome.THROTTLED, "error 14"),
    17: (Outcome.AUTHENTICATION, "application_key"),
    21: (Outcome.AUTHENTICATION, "user_key"),
}


class AcoustID:
    key = "acoustid"
    name = "AcoustID"

    def __init__(
        self,
        version: str,
        app_key: str,
        user_key: str,
        *,
        # For tests and a local stub only. No setting reaches these.
        host: str = _HOST,
        port: int = 443,
        connection_class: type[http.client.HTTPConnection] = http.client.HTTPSConnection,
    ) -> None:
        self._host = host
        self._port = port
        self._connection_class = connection_class
        self._headers = {
            "User-Agent": f"TrackLedger/{version} ( {_PROJECT_URL} )",
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            # Headers, so that no key is in an address or a cached request.
            "Acoustid-App-Key": app_key,
            "Acoustid-User-Key": user_key,
        }

    def fingerprint_request(self, fingerprint: str, seconds: float) -> str:
        """The form body of a lookup."""
        return urlencode(
            {
                "format": "json",
                "meta": "recordingids",
                "duration": max(1, round(seconds)),
                "fingerprint": fingerprint,
            }
        )

    def connect(self) -> http.client.HTTPConnection:
        return transport.connect(self._host, self._port, self._connection_class)

    def send(self, connection: http.client.HTTPConnection, request: str) -> Reply:
        try:
            raw = transport.post(connection, _PATH, self._headers, request.encode("ascii"))
        except transport.ResponseTooLargeError:
            return Reply(Outcome.PERMANENT, detail="response too large")
        except (OSError, http.client.HTTPException, ValueError) as exc:
            return Reply(Outcome.TRANSIENT, detail=type(exc).__name__)
        return _reply(raw)


def _reply(raw: transport.RawReply) -> Reply:
    try:
        document = json.loads(raw.body)
    except (ValueError, RecursionError):
        document = None
    # The code is read before the status: a bad key and a bad fingerprint are both 400.
    code = _error_code(document)
    if code in _ERRORS:
        outcome, detail = _ERRORS[code]
        return Reply(outcome, detail=detail)
    match raw.status:
        case 401 | 403:
            return Reply(Outcome.AUTHENTICATION, detail="access")
        case 429 | 503:
            return Reply(Outcome.THROTTLED, detail=f"HTTP {raw.status}")
        case status if status >= 500:
            return Reply(Outcome.TRANSIENT, detail=f"HTTP {status}")
    if code is not None:
        return Reply(Outcome.PERMANENT, detail=f"error {code}")
    if raw.status != 200:
        return Reply(Outcome.PERMANENT, detail=f"HTTP {raw.status}")
    try:
        if document["status"] != "ok":
            raise ValueError("not ok")
        found = _recordings(document["results"])
    except (ValueError, TypeError, KeyError, AttributeError):
        return Reply(Outcome.TRANSIENT, detail="invalid JSON")
    return Reply(Outcome.FOUND if found else Outcome.NO_MATCH, found)


def _error_code(document: Any) -> int | None:
    if not isinstance(document, dict) or document.get("status") != "error":
        return None
    error = document.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, int) else None


def _score(result: dict[str, Any]) -> float:
    score = result.get("score")
    return score if isinstance(score, int | float) else float("-inf")


def _recordings(results: Any) -> list[Recording]:
    """The recordings named, best result first. Only their IDs are used."""
    if not isinstance(results, list):
        raise ValueError("no results")
    ids: dict[str, None] = {}
    for result in sorted(results, key=_score, reverse=True):
        for recording in result.get("recordings") or []:
            try:
                ids.setdefault(str(UUID(recording.get("id"))))
            except (ValueError, TypeError):
                continue
    return [Recording(recording_id=value, title="") for value in list(ids)[:_MAX_RECORDINGS]]
