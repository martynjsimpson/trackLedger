"""The assets write probe reports a failure instead of raising.

It backs a status endpoint, so an exception here would turn "the assets mount is
broken" into a 500 that says nothing. The directory used is the test's own
temporary one: this probe writes by design, to TrackLedger's own storage, never
to a music library.
"""

from __future__ import annotations

import os
import stat
from typing import TYPE_CHECKING

import pytest

from trackledger.jobs.probes import probe_assets_writable

if TYPE_CHECKING:
    from pathlib import Path


def test_a_writable_directory_is_reported_writable_and_left_clean(tmp_path: Path) -> None:
    result = probe_assets_writable(tmp_path)
    assert result.writable is True
    assert result.error is None
    assert not any(child.is_file() for child in tmp_path.rglob("*"))


def test_a_path_that_is_a_file_is_reported_not_raised(tmp_path: Path) -> None:
    not_a_directory = tmp_path / "file"
    not_a_directory.write_text("x")
    result = probe_assets_writable(not_a_directory)
    assert result.writable is False
    assert result.is_directory is False
    assert result.error


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_a_directory_that_cannot_be_written_is_reported_not_raised(tmp_path: Path) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        result = probe_assets_writable(locked)
    finally:
        locked.chmod(stat.S_IRWXU)
    assert result.writable is False
    assert result.error
