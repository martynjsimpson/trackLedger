"""What a metadata provider is asked and what it answers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from datetime import datetime
    from http.client import HTTPConnection

__all__ = ["Outcome", "Provider", "Recording", "RecordingProvider", "Reply"]


class Outcome(StrEnum):
    FOUND = "found"
    NO_MATCH = "no_match"
    THROTTLED = "throttled"
    TRANSIENT = "transient"
    AUTHENTICATION = "authentication"
    PERMANENT = "permanent"


@dataclass(frozen=True)
class Recording:
    """One recording as the provider describes it. Plain JSON types, so it can be cached."""

    recording_id: str
    title: str
    disambiguation: str | None = None
    video: bool = False
    #: ``{name, artist_id, artist_name, joinphrase}``, in credit order.
    artist_credit: list[dict[str, Any]] = field(default_factory=list)
    length_ms: int | None = None
    isrcs: list[str] = field(default_factory=list)
    #: ``{id, title, date, country, group_id, primary_type, secondary_types}``.
    releases: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class Reply:
    outcome: Outcome
    recordings: list[Recording] = field(default_factory=list)
    #: Seconds the provider asked us to wait.
    retry_after: float | None = None
    #: Our own words, never the response body.
    detail: str = ""
    #: When the answer was received; set for found and no_match.
    fetched_at: datetime | None = None


class RecordingProvider(Protocol):
    def recording(self, recording_id: str) -> Reply: ...
    def by_isrc(self, isrc: str) -> Reply: ...
    def search(self, query: str) -> Reply: ...


class Provider(Protocol):
    """An adapter: how one provider's requests are written, sent and read.

    A request is the path and query, which is also what identifies a cached answer.
    """

    key: str
    name: str

    def recording_request(self, recording_id: str) -> str: ...
    def isrc_request(self, isrc: str) -> str: ...
    def search_request(self, query: str) -> str: ...
    def connect(self) -> HTTPConnection: ...
    def send(self, connection: HTTPConnection, request: str) -> Reply: ...
