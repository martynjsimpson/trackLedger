"""The analysis engine's fingerprint cache is bounded.

A library bigger than the cache must not make the run's memory grow with it: the
whole point of the cache is that comparing a million pairs re-reads a bounded
working set. The engine is built without its constructor (which probes for
ffmpeg), with a stand-in session factory that counts reads.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Any
from uuid import UUID, uuid4

import pytest

from trackledger.analysis import engine as engine_module
from trackledger.analysis.engine import AnalysisEngine
from trackledger.analysis.fingerprint import encode_fingerprint

SIZE = 4


class _Result:
    def __init__(self, value: str) -> None:
        self._value = value

    def scalar_one_or_none(self) -> str:
        return self._value


class _Session:
    def __init__(self, reads: list[UUID], value: str) -> None:
        self._reads = reads
        self._value = value

    def __enter__(self) -> _Session:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, _statement: Any) -> _Result:
        self._reads.append(uuid4())
        return _Result(self._value)


@pytest.fixture
def cache_engine(monkeypatch: pytest.MonkeyPatch) -> tuple[AnalysisEngine, list[UUID]]:
    monkeypatch.setattr(engine_module, "_FINGERPRINT_CACHE_SIZE", SIZE)
    reads: list[UUID] = []
    engine = object.__new__(AnalysisEngine)
    engine._fingerprints = OrderedDict()
    engine._factory = lambda: _Session(reads, encode_fingerprint([1, 2, 3]))  # type: ignore[assignment]
    return engine, reads


def test_a_library_larger_than_the_cache_does_not_grow_it(
    cache_engine: tuple[AnalysisEngine, list[UUID]],
) -> None:
    engine, _ = cache_engine
    for _ in range(SIZE * 5):
        assert engine._fingerprint(uuid4()) == (1, 2, 3)
    assert len(engine._fingerprints) == SIZE


def test_a_cached_fingerprint_is_not_read_again(
    cache_engine: tuple[AnalysisEngine, list[UUID]],
) -> None:
    engine, reads = cache_engine
    revision = uuid4()
    engine._fingerprint(revision)
    engine._fingerprint(revision)
    assert len(reads) == 1


def test_the_least_recently_used_entry_is_the_one_dropped(
    cache_engine: tuple[AnalysisEngine, list[UUID]],
) -> None:
    engine, reads = cache_engine
    kept, *others = (uuid4() for _ in range(SIZE))
    engine._fingerprint(kept)
    for other in others:
        engine._fingerprint(other)
    engine._fingerprint(kept)  # touch it: now the most recently used
    engine._fingerprint(uuid4())  # evicts the oldest, which is no longer `kept`
    before = len(reads)
    engine._fingerprint(kept)
    assert len(reads) == before, "the recently used entry was evicted"
