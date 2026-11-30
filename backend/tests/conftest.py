"""Shared test fixtures.

Two things every test here depends on:

**Environment isolation.** Configuration comes from the environment and from
``.env`` files, so without isolation a developer's local ``.env`` would silently
change test outcomes, and tests would pass on one machine and fail on another.
Every test runs with TrackLedger's variables stripped and ``.env`` loading
disabled.

**Secret-registry isolation.** The redaction registry is process-global by
design. One test's fixture password must not survive into another's assertions,
in either direction: a leftover secret could make a redaction test pass for the
wrong reason.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

import pytest

from trackledger.config import Settings, get_settings, load_settings
from trackledger.redaction import clear_secrets

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

#: Prefixes and exact names owned by TrackLedger's configuration.
_OWNED_PREFIXES = ("TRACKLEDGER_", "DB_")
_OWNED_NAMES = ("DATABASE_URL",)

#: A password containing every character that breaks a naively assembled
#: connection URL. Used throughout so that percent-encoding is exercised by
#: default rather than only in the test that targets it.
AWKWARD_PASSWORD = "p@ss/w:rd?#%&=+ 1"


@pytest.fixture(autouse=True)
def isolate_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Strip TrackLedger configuration from the environment for every test."""
    for name in list(os.environ):
        if name.startswith(_OWNED_PREFIXES) or name in _OWNED_NAMES:
            monkeypatch.delenv(name, raising=False)
    clear_secrets()
    get_settings.cache_clear()
    yield
    clear_secrets()
    get_settings.cache_clear()


@pytest.fixture
def make_settings() -> Callable[..., Settings]:
    """Return a factory building validated settings from keyword overrides.

    ``.env`` discovery is disabled so results do not depend on the working
    directory or on files outside the test.
    """

    def factory(**overrides: Any) -> Settings:
        overrides.setdefault("DB_PASSWORD", AWKWARD_PASSWORD)
        return load_settings(_env_file=None, **overrides)

    return factory


@pytest.fixture
def settings(make_settings: Callable[..., Settings]) -> Settings:
    """Valid default settings, with an awkward password already registered."""
    return make_settings()
