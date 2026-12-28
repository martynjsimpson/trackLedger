"""The shared limit, retries, cache and consent around a provider (ADR-0054 to ADR-0056)."""

from __future__ import annotations

import multiprocessing
from itertools import pairwise
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from tests.stub_musicbrainz import Answer, found, recording, serve
from trackledger.persistence.engine import create_database_engine
from trackledger.persistence.enrichment import ProviderCache, ProviderConsent
from trackledger.providers import gate as gating
from trackledger.providers.contract import Outcome

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy.engine import Engine

    from tests.stub_musicbrainz import Stub
    from trackledger.config import Settings

pytestmark = pytest.mark.integration


@pytest.fixture
def stub() -> Iterator[Stub]:
    with serve() as server:
        yield server


@pytest.fixture
def factory(migrated_engine: Engine) -> sessionmaker[Session]:
    made = sessionmaker(migrated_engine, expire_on_commit=False)
    with made.begin() as session:
        session.add(ProviderConsent(provider="musicbrainz", enabled=True))
    return made


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """No pacing and no backoff, so only what the provider asked for is waited."""
    monkeypatch.setattr(gating, "INTERVAL", 0.01)
    monkeypatch.setattr(gating, "_MAX_BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(gating, "_MAX_BUSY_BACKOFF_SECONDS", 0.0)


def gate_for(stub: Stub, factory: sessionmaker[Session], **kwargs: Any) -> gating.Gate:
    return gating.Gate(stub.provider(), factory, cache_days=90, empty_cache_days=14, **kwargs)


def cached(factory: sessionmaker[Session]) -> int:
    with factory() as session:
        return session.scalar(select(func.count()).select_from(ProviderCache)) or 0


def _ask_from_another_process(settings: Settings, port: int, name: str, start: Any) -> None:
    from tests.stub_musicbrainz import Stub

    engine = create_database_engine(settings)
    try:
        gate = gate_for(Stub(port), sessionmaker(engine))
        start.wait(60)
        for number in range(2):
            gate.search(f"recording:{name}{number}")
    finally:
        engine.dispose()


def test_several_processes_and_a_later_one_never_send_within_a_second(
    stub: Stub, factory: sessionmaker[Session], integration_settings: Settings
) -> None:
    # The real interval: this is the promise made to MusicBrainz.
    gate_for(stub, factory).search("recording:before")
    context = multiprocessing.get_context("spawn")
    start = context.Barrier(3)
    workers = [
        context.Process(
            target=_ask_from_another_process,
            args=(integration_settings, stub.port, name, start),
        )
        for name in "abc"
    ]

    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)

    assert [worker.exitcode for worker in workers] == [0, 0, 0]
    arrived = sorted(request.at for request in stub.requests)
    assert len(arrived) == 7
    assert min(later - earlier for earlier, later in pairwise(arrived)) >= 1.0


@pytest.mark.usefixtures("quick")
def test_retry_after_is_waited_out_before_asking_again(
    stub: Stub, factory: sessionmaker[Session]
) -> None:
    replies = iter([Answer(429, headers={"Retry-After": "1"}), found(recording("T", "A"))])
    stub.answer = lambda _request: next(replies)

    reply = gate_for(stub, factory).search("recording:t")

    first, second = stub.requests
    assert reply.outcome is Outcome.FOUND
    assert second.at - first.at >= 1.0


@pytest.mark.usefixtures("quick")
def test_a_busy_provider_is_asked_far_more_often_than_a_failing_one(
    stub: Stub, factory: sessionmaker[Session]
) -> None:
    replies = iter([Answer(503)] * 8 + [found(recording("T", "A"))])
    stub.answer = lambda _request: next(replies)
    waiting: list[bool] = []

    reply = gate_for(stub, factory, busy=waiting.append).search("recording:t")

    assert (reply.outcome, len(stub.requests), waiting) == (Outcome.FOUND, 9, [True, False])


@pytest.mark.usefixtures("quick")
def test_busy_answers_do_not_use_up_the_tries_for_failures(
    stub: Stub, factory: sessionmaker[Session]
) -> None:
    replies = iter([Answer(503)] * 6 + [Answer(502)] * 5)
    stub.answer = lambda _request: next(replies)

    with pytest.raises(gating.ProviderUnavailable) as raised:
        gate_for(stub, factory).search("recording:t")

    assert not isinstance(raised.value, gating.ProviderBusy)
    assert (len(stub.requests), cached(factory)) == (11, 0)


@pytest.mark.usefixtures("quick")
def test_a_wait_beyond_the_busy_budget_is_not_waited(
    stub: Stub, factory: sessionmaker[Session]
) -> None:
    stub.answer = lambda _request: Answer(503, headers={"Retry-After": "3600"})

    with pytest.raises(gating.ProviderBusy):
        gate_for(stub, factory).search("recording:t")

    assert (len(stub.requests), cached(factory)) == (1, 0)


@pytest.mark.usefixtures("quick")
def test_an_answer_is_reused_until_it_expires(stub: Stub, factory: sessionmaker[Session]) -> None:
    gate = gate_for(stub, factory)

    assert gate.search("recording:t").outcome is Outcome.NO_MATCH
    assert gate.search("recording:t").outcome is Outcome.NO_MATCH
    assert len(stub.requests) == 1
    with factory.begin() as session:
        # An empty answer lives for the shorter time.
        days = session.scalar(select(ProviderCache.expires_at - ProviderCache.fetched_at))
        assert days is not None
        assert days.days == 14
        session.execute(text("UPDATE provider_cache SET expires_at = now()"))
        assert gating.prune_cache(session) == 1
    stub.answer = lambda _request: found(recording("T", "A"))

    assert gate.search("recording:t").outcome is Outcome.FOUND
    with factory.begin() as session:
        session.execute(text("UPDATE provider_cache SET expires_at = now()"))
    assert gate.search("recording:t").outcome is Outcome.FOUND

    assert len(stub.requests) == 3


@pytest.mark.usefixtures("quick")
def test_withdrawing_consent_stops_the_next_request(
    stub: Stub, factory: sessionmaker[Session]
) -> None:
    gate = gate_for(stub, factory)
    gate.search("recording:before")
    with factory.begin() as session:
        session.get_one(ProviderConsent, "musicbrainz").enabled = False

    with pytest.raises(gating.ProviderDisabled):
        gate.search("recording:after")

    assert len(stub.requests) == 1


@pytest.mark.usefixtures("quick")
def test_consent_withdrawn_while_waiting_to_retry_sends_nothing_more(
    stub: Stub, factory: sessionmaker[Session]
) -> None:
    def refuse_and_turn_off(_request: object) -> Answer:
        with factory.begin() as session:
            session.get_one(ProviderConsent, "musicbrainz").enabled = False
        return Answer(503)

    stub.answer = refuse_and_turn_off

    with pytest.raises(gating.ProviderDisabled):
        gate_for(stub, factory).search("recording:t")

    assert len(stub.requests) == 1


@pytest.mark.usefixtures("quick")
def test_a_database_too_slow_to_claim_a_slot_gives_up_without_sending(
    stub: Stub, factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every claim is already too old by the time it has committed.
    monkeypatch.setattr(gating, "_MAX_CLAIM_AGE", -1.0)

    with pytest.raises(gating.ProviderUnavailable, match="too slow"):
        gate_for(stub, factory).search("recording:t")

    assert stub.requests == []
