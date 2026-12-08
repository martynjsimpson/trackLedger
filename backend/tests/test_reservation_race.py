"""Two workers reaching for one library at the same moment.

The reservation's uniqueness is a partial unique index, and the existing test
proves it with two acquisitions one after the other. That proves the constraint
exists. What it exists to settle is the race, where both callers have checked
that nothing is held before either has inserted.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING
from unittest import mock

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from trackledger.analysis import reservations
from trackledger.analysis.reservations import (
    LibraryBusyError,
    acquire,
    release,
)
from trackledger.persistence.analysis import LibraryOperation, OperationKind
from trackledger.persistence.catalogue import Library

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

pytestmark = pytest.mark.integration

CONTENDERS = 6


def _race(
    factory: sessionmaker[Session], library_id: object, kinds: list[OperationKind]
) -> list[object]:
    """Release every contender at once and collect each one's outcome."""
    barrier = threading.Barrier(len(kinds))
    outcomes: list[object] = [None] * len(kinds)

    def contend(index: int) -> None:
        try:
            with factory() as session, session.begin():
                barrier.wait(timeout=10)
                outcomes[index] = acquire(session, library_id, kinds[index], lease_seconds=300)  # type: ignore[arg-type]
        except LibraryBusyError as busy:
            outcomes[index] = busy
        except Exception as exc:  # reported by the assertion below, not swallowed
            outcomes[index] = exc

    threads = [threading.Thread(target=contend, args=(i,)) for i in range(len(kinds))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return outcomes


@pytest.fixture
def factory(migrated_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(migrated_engine, expire_on_commit=False)


@pytest.fixture
def library_id(factory: sessionmaker[Session]) -> object:
    with factory() as session, session.begin():
        row = Library(
            name="Race",
            root_path="/music",
            quarantine_path="_quarantine",
            previous_quarantine_paths=[],
            exclusions=[],
        )
        session.add(row)
        session.flush()
        return row.id


def test_exactly_one_of_many_simultaneous_callers_wins(
    factory: sessionmaker[Session], library_id: object
) -> None:
    kinds = [OperationKind.SCAN, OperationKind.ANALYSIS] * (CONTENDERS // 2)

    outcomes = _race(factory, library_id, kinds)

    unexpected = [
        o for o in outcomes if not isinstance(o, LibraryBusyError) and not hasattr(o, "id")
    ]
    assert not unexpected, f"neither a reservation nor a refusal: {unexpected!r}"
    winners = [o for o in outcomes if hasattr(o, "id")]
    losers = [o for o in outcomes if isinstance(o, LibraryBusyError)]
    assert len(winners) == 1
    assert len(losers) == CONTENDERS - 1
    with factory() as session:
        held = session.scalar(
            select(func.count())
            .select_from(LibraryOperation)
            .where(
                LibraryOperation.library_id == library_id, LibraryOperation.released_at.is_(None)
            )
        )
    assert held == 1, "the database holds one live reservation, whoever the winner was"


def test_the_library_is_available_again_once_the_winner_lets_go(
    factory: sessionmaker[Session], library_id: object
) -> None:
    outcomes = _race(factory, library_id, [OperationKind.SCAN, OperationKind.ANALYSIS])
    winner = next(o for o in outcomes if hasattr(o, "id"))
    with factory() as session, session.begin():
        release(session, winner)  # type: ignore[arg-type]
    with factory() as session, session.begin():
        again = acquire(session, library_id, OperationKind.ANALYSIS, lease_seconds=300)  # type: ignore[arg-type]
        release(session, again)


def test_forced_lost_insert_raises_busy_and_keeps_the_callers_transaction(
    factory: sessionmaker[Session], library_id: object
) -> None:
    """Force the lost insert the threaded test only sometimes reaches.

    The threaded test above needs its threads to collide, and on some machines
    they never do: it passed on macOS while ``acquire`` was rolling back the
    caller's whole transaction on a unique violation, and only CI, where the
    threads genuinely collide, caught it. This one does not depend on timing.
    The pre-insert check is blinded for its first call, so the insert goes
    ahead against a constraint a winner has already satisfied, and the loss is
    certain. A loser must get ``LibraryBusyError`` and keep a transaction the
    caller can still use, since every caller owns one through ``session.begin()``.
    """
    with factory() as session, session.begin():
        acquire(session, library_id, OperationKind.SCAN, lease_seconds=300)  # type: ignore[arg-type]

    real = reservations.active_operation
    pending_blind = [True]  # the first look finds nothing; every later one is real

    def blinded_once(session: Session, library: object) -> object:
        if pending_blind:
            pending_blind.clear()
            return None
        return real(session, library)  # type: ignore[arg-type]

    with (
        mock.patch.object(reservations, "active_operation", side_effect=blinded_once) as lookup,
        factory() as session,
        session.begin(),
    ):
        with pytest.raises(LibraryBusyError):
            acquire(session, library_id, OperationKind.ANALYSIS, lease_seconds=300)  # type: ignore[arg-type]

        # Two lookups: the blinded pre-insert check, then the one that names
        # the holder after the violation. Fewer means the lost-insert path
        # never ran and this test proved nothing.
        assert lookup.call_count == 2

        session.flush()
        session.flush()
        live = session.scalar(
            select(func.count())
            .select_from(LibraryOperation)
            .where(
                LibraryOperation.library_id == library_id,
                LibraryOperation.released_at.is_(None),
            )
        )
        assert live == 1, "the winner's reservation, and only that, is held"
