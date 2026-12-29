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

__all__ = ["MusicBrainz", "recording_url", "release_url"]

_HOST = "musicbrainz.org"
#: Seconds. A longer wait than a day is not one to store.
_MAX_RETRY_AFTER = 86_400.0
_PROJECT_URL = "https://github.com/martynjsimpson/trackLedger"


def recording_url(recording_id: object) -> str:
    """The page a person can open for a recording."""
    return f"https://{_HOST}/recording/{recording_id}"


def release_url(release_id: object) -> str:
    """The page a person can open for a release."""
    return f"https://{_HOST}/release/{release_id}"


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

    def releases_request(self, recording_id: str, offset: int) -> str:
        # Without track lists: a page would otherwise stop at 500 tracks.
        return (
            f"/ws/2/release?recording={UUID(recording_id)}&fmt=json"
            f"&inc=release-groups+artist-credits+media&limit=100&offset={offset}"
        )

    def release_request(self, release_id: str) -> str:
        return (
            f"/ws/2/release/{UUID(release_id)}"
            "?fmt=json&inc=recordings+artist-credits+release-groups+media"
        )

    def connect(self) -> http.client.HTTPConnection:
        return transport.connect(self._host, self._port, self._connection_class)

    def send(self, connection: http.client.HTTPConnection, request: str) -> Reply:
        try:
            raw = transport.get(connection, request, self._headers)
        except transport.ResponseTooLargeError:
            return Reply(Outcome.PERMANENT, detail="response too large")
        except (OSError, http.client.HTTPException, ValueError) as exc:
            return Reply(Outcome.TRANSIENT, detail=type(exc).__name__)
        return _reply(raw, request)


def _reply(raw: transport.RawReply, request: str) -> Reply:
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
    single = request.startswith("/ws/2/recording/")
    try:
        document = json.loads(raw.body)
        if request.startswith("/ws/2/release?"):
            return _page(document)
        if request.startswith("/ws/2/release/"):
            return Reply(Outcome.FOUND, releases=[_track_list(document)])
        items = [document] if single else document["recordings"]
        found = [recording for item in items if (recording := _recording(item)) is not None]
        if single and not found:
            raise ValueError("no recording")
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return Reply(Outcome.TRANSIENT, detail="invalid JSON")
    return Reply(Outcome.FOUND if found else Outcome.NO_MATCH, found)


def _page(document: dict[str, Any]) -> Reply:
    releases = [_release(release) for release in document["releases"]]
    count = document["release-count"]
    if not isinstance(count, int):
        raise ValueError("no release count")
    outcome = Outcome.FOUND if releases else Outcome.NO_MATCH
    return Reply(outcome, releases=releases, release_count=count)


def _track_list(document: dict[str, Any]) -> dict[str, Any]:
    """A release's ``[recording id, disc, track]`` for each track."""
    release_id = _uuid(document.get("id"))
    if release_id is None:
        raise ValueError("no release")
    tracks = [
        [_uuid((track.get("recording") or {}).get("id")), medium.get("position"), track["position"]]
        for medium in document["media"]
        for track in medium.get("tracks") or []
    ]
    return {"id": release_id, "tracks": tracks}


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
    disambiguation = _text(artist.get("disambiguation"))
    return {
        "name": name,
        "artist_id": _uuid(artist.get("id")),
        "artist_name": _text(artist.get("name")) or name,
        # Not _text: the spaces around "feat." are part of it.
        "joinphrase": joinphrase.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
        if isinstance(joinphrase, str)
        else "",
    } | ({"disambiguation": disambiguation} if disambiguation else {})


def _release(release: dict[str, Any]) -> dict[str, Any]:
    group = release.get("release-group") or {}
    credit = [_credit(part) for part in release.get("artist-credit") or []]
    return {
        "id": _uuid(release.get("id")),
        "title": _text(release.get("title")),
        "date": _text(release.get("date")),
        "country": _text(release.get("country")),
        "group_id": _uuid(group.get("id")),
        "primary_type": _text(group.get("primary-type")),
        "secondary_types": [t for v in group.get("secondary-types") or [] if (t := _text(v))],
        # Kept so that choosing an album later rarely needs another request.
        "status": _text(release.get("status")),
        "credit": "".join(part["name"] + part["joinphrase"] for part in credit) or None,
        "artist_ids": [part["artist_id"] for part in credit if part["artist_id"]],
        "group_first_date": _text(group.get("first-release-date")),
        **_position(release.get("media") or []),
    }


def _position(media: list[dict[str, Any]]) -> dict[str, Any]:
    """Where the recording is on a release, if the answer places it exactly once.

    ``number`` is not used: on vinyl it is "A1".
    """
    found: dict[str, Any] = {"disc": None, "track": None, "format": None}
    if len(media) != 1:
        # A page of releases lists every medium.
        formats = {_text(medium.get("format")) for medium in media}
        found["format"] = formats.pop() if len(formats) == 1 else None
        return found
    medium = media[0]
    found["format"] = _text(medium.get("format"))
    # A search says "track" where a lookup says "tracks".
    tracks = medium.get("tracks") or medium.get("track") or []
    disc, offset = medium.get("position"), medium.get("track-offset")
    if len(tracks) == 1 and isinstance(disc, int) and isinstance(offset, int):
        found |= {"disc": disc, "track": offset + 1}
    return found
