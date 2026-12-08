"""The music mount's identity guards a catalogue against a replaced filesystem.

Every stored path is relative to the mount, so analysing against a different
filesystem would attribute evidence from one collection to another's catalogue.
The identity itself is read from mount flags, which only exist on Linux, so the
reading is replaced here and what is tested is the decision made from it.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from trackledger.analysis import mount as mount_module
from trackledger.analysis.mount import MountIdentityChangedError, check_mount_identity
from trackledger.persistence.catalogue import Library

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

pytestmark = pytest.mark.integration

MUSIC = Path("/music")


@pytest.fixture
def library(db_session: Session) -> Library:
    row = Library(
        name="Test library",
        root_path="/music",
        quarantine_path="_quarantine",
        previous_quarantine_paths=[],
        exclusions=[],
    )
    db_session.add(row)
    db_session.flush()
    return row


def _observing(monkeypatch: pytest.MonkeyPatch, identity: str | None) -> None:
    monkeypatch.setattr(mount_module, "identity_of", lambda _path: identity)


def test_the_first_check_records_the_identity(
    db_session: Session, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    _observing(monkeypatch, "8:1:ext4")
    check = check_mount_identity(db_session, library.id, MUSIC)
    assert check.stored is True
    assert check.changed is False
    assert library.mount_identity == "8:1:ext4"


def test_the_same_identity_again_passes_and_writes_nothing(
    db_session: Session, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    library.mount_identity = "8:1:ext4"
    _observing(monkeypatch, "8:1:ext4")
    check = check_mount_identity(db_session, library.id, MUSIC)
    assert check.stored is False
    assert check.changed is False


def test_a_different_identity_stops_the_run_and_names_both(
    db_session: Session, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    library.mount_identity = "8:1:ext4"
    _observing(monkeypatch, "9:7:nfs")
    with pytest.raises(MountIdentityChangedError) as excinfo:
        check_mount_identity(db_session, library.id, MUSIC)
    message = str(excinfo.value)
    assert "8:1:ext4" in message
    assert "9:7:nfs" in message
    assert "full verification scan" in message, "it says how to recover"
    assert library.mount_identity == "8:1:ext4", "the recorded identity is not overwritten"


def test_an_identity_that_cannot_be_read_is_neither_a_match_nor_a_change(
    db_session: Session, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recording "unknown" as a match would make the check pass by accident for ever."""
    library.mount_identity = "8:1:ext4"
    _observing(monkeypatch, None)
    check = check_mount_identity(db_session, library.id, MUSIC)
    assert check.changed is False
    assert check.stored is False
    assert check.is_known is False
    assert library.mount_identity == "8:1:ext4"


def test_an_unreadable_identity_is_not_recorded_on_first_use(
    db_session: Session, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    _observing(monkeypatch, None)
    check_mount_identity(db_session, library.id, MUSIC)
    assert library.mount_identity is None


def test_recording_can_be_declined(
    db_session: Session, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    _observing(monkeypatch, "8:1:ext4")
    check = check_mount_identity(db_session, library.id, MUSIC, store_when_absent=False)
    assert check.stored is False
    assert library.mount_identity is None


def test_an_unknown_library_is_an_error_not_a_pass(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uuid import uuid4

    _observing(monkeypatch, "8:1:ext4")
    with pytest.raises(ValueError, match="No such library"):
        check_mount_identity(db_session, uuid4(), MUSIC)
