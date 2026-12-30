"""Consent, the request limit, retries and the cache around a provider.

ADR-0054 to ADR-0056. Every transaction here is short and none is open while a
request is on the wire.
"""

from __future__ import annotations

import hashlib
import random
import time
from dataclasses import asdict, replace
from typing import TYPE_CHECKING, cast

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert

from trackledger.logging import get_logger
from trackledger.persistence.enrichment import ProviderCache, ProviderConsent, ProviderThrottle
from trackledger.providers.contract import Outcome, Recording, Reply

if TYPE_CHECKING:
    from collections.abc import Callable
    from http.client import HTTPConnection

    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.providers.contract import Provider, Sender

__all__ = [
    "Gate",
    "ProviderBusy",
    "ProviderDisabled",
    "ProviderRefused",
    "ProviderUnavailable",
    "Stopped",
    "is_enabled",
    "prune_cache",
]

_logger = get_logger(__name__)

#: Seconds between the starts of two requests. MusicBrainz allows one a second.
INTERVAL = 1.1
#: A claimed slot older than this when we are ready to send is thrown away.
_MAX_CLAIM_AGE = 0.1
#: Slots thrown away in a row before a try counts as failed.
_MAX_STALE_CLAIMS = 10
#: Failures to get an answer at all: a few tries within a few minutes.
_MAX_TRIES = 5
_BUDGET_SECONDS = 300.0
_MAX_BACKOFF_SECONDS = 60.0
#: A provider saying it is busy is waited out for much longer. MusicBrainz can
#: turn most requests away for minutes at a time.
_BUSY_BUDGET_SECONDS = 1800.0
_MAX_BUSY_BACKOFF_SECONDS = 15.0
_SLICE_SECONDS = 1.0
_CHECKPOINT_SECONDS = 10.0
_REQUEST_LIMIT = 1024

_CLAIM = text(
    "UPDATE provider_throttle "
    "SET next_request_at = clock_timestamp() + make_interval(secs => :interval) "
    "WHERE provider = :provider AND next_request_at <= clock_timestamp() "
    "AND EXISTS (SELECT 1 FROM provider_consent WHERE provider = :provider AND enabled)"
)
_DUE = text(
    "SELECT extract(epoch FROM next_request_at - clock_timestamp()) "
    "FROM provider_throttle WHERE provider = :provider"
)
_DELAY = text(
    "UPDATE provider_throttle SET next_request_at = "
    "greatest(next_request_at, clock_timestamp() + make_interval(secs => :delay)) "
    "WHERE provider = :provider"
)


class Stopped(Exception):  # noqa: N818
    """``should_stop`` answered True while waiting to ask."""


class ProviderDisabled(Exception):  # noqa: N818
    pass


class ProviderUnavailable(Exception):  # noqa: N818
    pass


class ProviderBusy(ProviderUnavailable):
    """The provider was still saying it is busy when the longer budget ran out."""


class ProviderRefused(Exception):  # noqa: N818
    pass


def is_enabled(session: Session, provider: str) -> bool:
    return bool(
        session.scalar(select(ProviderConsent.enabled).where(ProviderConsent.provider == provider))
    )


def prune_cache(session: Session) -> int:
    """Delete expired answers, returning how many. Sends nothing."""
    result = session.execute(delete(ProviderCache).where(ProviderCache.expires_at <= func.now()))
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


class Gate:
    """A :class:`~trackledger.providers.contract.RecordingProvider` that behaves."""

    def __init__(
        self,
        provider: Sender,
        factory: sessionmaker[Session],
        *,
        cache_days: int,
        empty_cache_days: int,
        should_stop: Callable[[], bool] = lambda: False,
        checkpoint: Callable[[], None] = lambda: None,
        busy: Callable[[bool], None] = lambda _waiting: None,
        interval: float | None = None,
        busy_budget: float | None = None,
        max_tries: int = _MAX_TRIES,
    ) -> None:
        self._max_tries = max_tries
        self._interval = interval
        self._busy_budget = busy_budget
        self._provider = provider
        self._factory = factory
        self._days = {Outcome.FOUND: cache_days, Outcome.NO_MATCH: empty_cache_days}
        self._should_stop = should_stop
        self._checkpoint = checkpoint
        self._checkpointed = time.monotonic()
        self._busy = busy
        #: True from a "busy" answer until the next answer of any other kind.
        self._turned_away = False
        self._throttle_exists = False

    @property
    def _requests(self) -> Provider:
        """The adapter, for the questions only a provider of recordings is asked."""
        return cast("Provider", self._provider)

    def recording(self, recording_id: str) -> Reply:
        return self.ask(self._requests.recording_request(recording_id))

    def by_isrc(self, isrc: str) -> Reply:
        return self.ask(self._requests.isrc_request(isrc))

    def search(self, query: str) -> Reply:
        return self.ask(self._requests.search_request(query))

    def releases(self, recording_id: str, offset: int) -> Reply:
        return self.ask(self._requests.releases_request(recording_id, offset))

    def release(self, release_id: str) -> Reply:
        return self.ask(self._requests.release_request(release_id))

    def forget_releases(self, recording_id: str, offsets: list[int]) -> None:
        """Drop cached pages that did not add up, so that they are asked for again."""
        requests = [_key(self._requests.releases_request(recording_id, o)) for o in offsets]
        with self._factory.begin() as session:
            session.execute(
                delete(ProviderCache).where(
                    ProviderCache.provider == self._provider.key,
                    ProviderCache.request.in_(requests),
                )
            )

    def held(self, request: str) -> Reply | None:
        """The cached answer, if there is one. Sends nothing."""
        return self._cached(request)

    def clear_refusal(self) -> None:
        """The provider has answered us, so a remembered refusal is out of date."""
        with self._factory.begin() as session:
            self._clear_refusal(session)

    def _clear_refusal(self, session: Session) -> None:
        session.execute(
            update(ProviderThrottle)
            .where(
                ProviderThrottle.provider == self._provider.key,
                ProviderThrottle.refused_at.is_not(None),
            )
            .values(refused_at=None, refused_for=None)
        )

    def ask(self, request: str) -> Reply:
        """The cached answer, or a new one: found, no match or permanent.

        Raises:
            ProviderDisabled: The owner has turned the provider off.
            ProviderUnavailable: The retry budget is spent.
            ProviderBusy: It was spent on a provider that stayed busy.
            ProviderRefused: The provider will not serve us.
            Stopped: ``should_stop`` answered True while waiting.
        """
        cached = self._cached(request)
        if cached is not None:
            return cached
        reply = self.send(request)
        return self._store(request, reply) if reply.outcome in self._days else reply

    def send(self, request: str) -> Reply:
        """:meth:`ask` without the cache: always a request, and nothing is kept.

        For answers the caller keeps itself. It must call :meth:`clear_refusal`
        after one that was found or had no match.
        """
        self._ensure_throttle()
        # Busy answers and failures are counted, and their time budgeted, apart.
        tries = {Outcome.THROTTLED: 0, Outcome.TRANSIENT: 0}
        spent = {Outcome.THROTTLED: 0.0, Outcome.TRANSIENT: 0.0}
        since = None
        while True:
            connection, reply = self._claim()
            # From the first send: waiting for another worker's delay is not ours.
            since = time.monotonic() if since is None else since
            if connection is not None:
                try:
                    reply = self._provider.send(connection, request)
                finally:
                    connection.close()
            assert reply is not None  # noqa: S101

            throttled = reply.outcome is Outcome.THROTTLED
            if not throttled and self._turned_away:
                self._turned_away = False
                self._busy(False)
            if reply.outcome in self._days or reply.outcome is Outcome.PERMANENT:
                return reply
            if reply.outcome is Outcome.AUTHENTICATION:
                self._refused(reply.detail)
                raise ProviderRefused(reply.detail)

            kind = reply.outcome
            tries[kind] += 1
            now = time.monotonic()
            spent[kind] += now - since
            since = now
            longest = _MAX_BUSY_BACKOFF_SECONDS if throttled else _MAX_BACKOFF_SECONDS
            # The exponent is bounded because half an hour is very many tries.
            backoff = min(longest, 2.0 ** min(tries[kind], 10))
            delay = max(reply.retry_after or 0.0, backoff * random.uniform(0.5, 1))  # noqa: S311
            # Every worker waits, and so does the next attempt of this job.
            with self._factory.begin() as session:
                session.execute(_DELAY, {"provider": self._provider.key, "delay": delay})
            if not (throttled and self._turned_away):
                _logger.warning(
                    "provider_request_failed",
                    provider=self._provider.key,
                    outcome=kind.value,
                    detail=reply.detail,
                    delay_seconds=round(delay, 1),
                )
            if throttled:
                budget = _BUSY_BUDGET_SECONDS if self._busy_budget is None else self._busy_budget
                if spent[kind] + delay > budget:
                    raise ProviderBusy(reply.detail)
                if not self._turned_away:
                    self._turned_away = True
                    self._busy(True)
            elif tries[kind] >= self._max_tries or spent[kind] + delay > _BUDGET_SECONDS:
                raise ProviderUnavailable(reply.detail)

    def _claim(self) -> tuple[HTTPConnection | None, Reply | None]:
        """A connection holding the next slot, or the failure to connect."""
        key = self._provider.key
        stale = 0
        while True:
            self._wait()
            try:
                connection = self._provider.connect()
            except OSError as exc:
                return None, Reply(Outcome.TRANSIENT, detail=type(exc).__name__)
            claimed = False
            try:
                began = time.monotonic()
                with self._factory.begin() as session:
                    # Losing this row in a database crash costs one interval, and
                    # waiting on a slow disk here would cost the slot itself.
                    session.execute(text("SET LOCAL synchronous_commit = off"))
                    interval = INTERVAL if self._interval is None else self._interval
                    result = session.execute(_CLAIM, {"provider": key, "interval": interval})
                    claimed = result.rowcount == 1  # type: ignore[attr-defined]
                if claimed and time.monotonic() - began > _MAX_CLAIM_AGE:
                    claimed = False
                    stale += 1
            finally:
                if not claimed:
                    connection.close()
            if claimed:
                return connection, None
            if stale >= _MAX_STALE_CLAIMS:
                return None, Reply(Outcome.TRANSIENT, detail="the database is too slow")

    def _wait(self) -> None:
        """Sleep until a request is due, staying cancellable and keeping the lease."""
        key = self._provider.key
        while True:
            if self._should_stop():
                raise Stopped
            if time.monotonic() - self._checkpointed >= _CHECKPOINT_SECONDS:
                self._checkpoint()
                self._checkpointed = time.monotonic()
            with self._factory() as session:
                if not is_enabled(session, key):
                    raise ProviderDisabled
                due = float(session.execute(_DUE, {"provider": key}).scalar_one())
            if due <= 0:
                return
            time.sleep(min(due, _SLICE_SECONDS))

    def _refused(self, why: str) -> None:
        """Remember a refusal for the owner to see (ADR-0090)."""
        with self._factory.begin() as session:
            session.execute(
                update(ProviderThrottle)
                .where(ProviderThrottle.provider == self._provider.key)
                .values(refused_at=func.clock_timestamp(), refused_for=why[:32])
            )

    def _ensure_throttle(self) -> None:
        if self._throttle_exists:
            return
        with self._factory.begin() as session:
            session.execute(
                insert(ProviderThrottle)
                .values(provider=self._provider.key)
                .on_conflict_do_nothing()
            )
        self._throttle_exists = True

    def _cached(self, request: str) -> Reply | None:
        with self._factory() as session:
            row = session.execute(
                select(ProviderCache).where(
                    ProviderCache.provider == self._provider.key,
                    ProviderCache.request == _key(request),
                    ProviderCache.expires_at > func.now(),
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            return Reply(
                Outcome(row.outcome),
                [Recording(**item) for item in row.recordings],
                fetched_at=row.fetched_at,
                releases=row.releases or [],
                release_count=row.release_count,
            )

    def _store(self, request: str, reply: Reply) -> Reply:
        values = {
            "outcome": reply.outcome.value,
            "recordings": [asdict(recording) for recording in reply.recordings],
            "releases": reply.releases or None,
            "release_count": reply.release_count,
            "fetched_at": func.now(),
            "expires_at": func.now() + func.make_interval(0, 0, 0, self._days[reply.outcome]),
        }
        statement = insert(ProviderCache).values(
            provider=self._provider.key, request=_key(request), **values
        )
        with self._factory.begin() as session:
            fetched_at = session.execute(
                statement.on_conflict_do_update(
                    index_elements=["provider", "request"], set_=values
                ).returning(ProviderCache.fetched_at)
            ).scalar_one()
            self._clear_refusal(session)
        return replace(reply, fetched_at=fetched_at)


def _key(request: str) -> str:
    """The request, or a digest of one too long for the column."""
    if len(request) <= _REQUEST_LIMIT:
        return request
    return "sha256:" + hashlib.sha256(request.encode()).hexdigest()
