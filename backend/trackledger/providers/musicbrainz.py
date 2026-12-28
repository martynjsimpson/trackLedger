"""MusicBrainz: how it is asked, and how its answers are read (``docs/PROVIDERS.md``).

Tags, genres, ratings and annotations are never requested: their licence differs.
"""

from __future__ import annotations

import http.client
import json
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from trackledger.catalogue.text import clean
from trackledger.providers import http as transport
from trackledger.providers.contract import Outcome, Recording, Reply

__all__ = ["MusicBrainz", "recording_url"]

_HOST = "musicbrainz.org"
#: Seconds. A longer wait than a day is not one to store.
_MAX_RETRY_AFTER = 86_400.0
_PROJECT_URL = "https://github.com/martynjsimpson/trackLedger"


def recording_url(recording_id: object) -> str:
    """The page a person can open for a recording."""
    return f"https://{_HOST}/recording/{recording_id}"


class MusicBrainz:
    key = "musicbrainz"
    name = "MusicBrainz"

    def __init__(
        self,
        version: str,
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
        }

    def recording_request(self, recording_id: str) -> str:
        return (
            f"/ws/2/recording/{UUID(recording_id)}"
            "?fmt=json&inc=artist-credits+isrcs+releases+release-groups+media"
        )

    def isrc_request(self, isrc: str) -> str:
        return f"/ws/2/isrc/{isrc}?fmt=json&inc=artist-credits"

    def search_request(self, query: str) -> str:
        return "/ws/2/recording?" + urlencode({"fmt": "json", "limit": 10, "query": query})

    def connect(self) -> http.client.HTTPConnection:
        return transport.connect(self._host, self._port, self._connection_class)

    def send(self, connection: http.client.HTTPConnection, request: str) -> Reply:
        try:
            raw = transport.get(connection, request, self._headers)
        except transport.ResponseTooLargeError:
            return Reply(Outcome.PERMANENT, detail="response too large")
        except (OSError, http.client.HTTPException, ValueError) as exc:
            return Reply(Outcome.TRANSIENT, detail=type(exc).__name__)
        return _reply(raw, single=request.startswith("/ws/2/recording/"))


def _reply(raw: transport.RawReply, *, single: bool) -> Reply:
    detail = f"HTTP {raw.status}"
    match raw.status:
        case 200:
            pass
        case 404:
            return Reply(Outcome.NO_MATCH, detail=detail)
        case 429 | 503:
            return Reply(Outcome.THROTTLED, retry_after=_retry_after(raw), detail=detail)
        case 401 | 403:
            return Reply(Outcome.AUTHENTICATION, detail=detail)
        case status if status >= 500:
            return Reply(Outcome.TRANSIENT, detail=detail)
        case _:
            return Reply(Outcome.PERMANENT, detail=detail)
    try:
        document = json.loads(raw.body)
        items = [document] if single else document["recordings"]
        found = [recording for item in items if (recording := _recording(item)) is not None]
        if single and not found:
            raise ValueError("no recording")
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return Reply(Outcome.TRANSIENT, detail="invalid JSON")
    return Reply(Outcome.FOUND if found else Outcome.NO_MATCH, found)


def _retry_after(raw: transport.RawReply) -> float | None:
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


def _text(value: Any) -> str | None:
    return clean(value) if isinstance(value, str) else None


def _uuid(value: Any) -> str | None:
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        return None


def _recording(item: dict[str, Any]) -> Recording | None:
    recording_id, title = _uuid(item.get("id")), _text(item.get("title"))
    if recording_id is None or title is None:
        return None
    length = item.get("length")
    return Recording(
        recording_id=recording_id,
        title=title,
        disambiguation=_text(item.get("disambiguation")),
        video=item.get("video") is True,
        artist_credit=[_credit(part) for part in item.get("artist-credit") or []],
        length_ms=length if isinstance(length, int) and 0 < length < 2**31 else None,
        isrcs=[isrc for value in item.get("isrcs") or [] if (isrc := _text(value))],
        releases=[_release(release) for release in item.get("releases") or []],
    )


def _credit(part: dict[str, Any]) -> dict[str, Any]:
    artist = part.get("artist") or {}
    name = _text(part.get("name")) or _text(artist.get("name")) or ""
    joinphrase = part.get("joinphrase")
    return {
        "name": name,
        "artist_id": _uuid(artist.get("id")),
        "artist_name": _text(artist.get("name")) or name,
        # Not _text: the spaces around "feat." are part of it.
        "joinphrase": joinphrase.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
        if isinstance(joinphrase, str)
        else "",
    }


def _release(release: dict[str, Any]) -> dict[str, Any]:
    group = release.get("release-group") or {}
    return {
        "id": _uuid(release.get("id")),
        "title": _text(release.get("title")),
        "date": _text(release.get("date")),
        "country": _text(release.get("country")),
        "group_id": _uuid(group.get("id")),
        "primary_type": _text(group.get("primary-type")),
        "secondary_types": [t for v in group.get("secondary-types") or [] if (t := _text(v))],
    }
