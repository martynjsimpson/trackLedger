"""Reading the kernel's mount flags, from recorded ``mountinfo`` text.

``/proc/self/mountinfo`` exists only on Linux, so on a developer's Mac the
read-only case was never observed through the probe. These feed the probe the
lines a Linux kernel writes, which is the only way a macOS run can prove it
tells ``ro`` from ``rw``. Nothing here touches a real library.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from trackledger.jobs.probes import (
    LibraryAccessMode,
    probe_music_mount,
    read_mount_device,
    read_mount_filesystem,
    read_mount_options,
)

MOUNTINFO = Path("/proc/self/mountinfo")

# id parent major:minor root mountpoint options [optional...] - fstype source superoptions
READ_ONLY = "412 380 8:17 /library /music ro,nosuid,nodev,relatime master:7 - ext4 /dev/sdb1 rw\n"
READ_WRITE = "413 380 8:17 /library /music rw,relatime shared:1 master:7 - ext4 /dev/sdb1 rw\n"
NO_OPTIONAL_FIELDS = "414 380 0:55 / /music ro,relatime - nfs4 server:/export rw\n"
OTHER_MOUNT = "100 1 8:1 / / rw,relatime - ext4 /dev/sda1 rw\n"


@pytest.fixture
def mountinfo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):  # type: ignore[no-untyped-def]
    """Serve the given text as ``/proc/self/mountinfo``, leaving every other path alone."""
    real_exists, real_read = Path.exists, Path.read_text

    def install(text: str | None) -> None:
        def exists(self: Path, *args: object, **kwargs: object) -> bool:
            if self == MOUNTINFO:
                return text is not None
            return real_exists(self, *args, **kwargs)  # type: ignore[arg-type]

        def read_text(self: Path, *args: object, **kwargs: object) -> str:
            if self == MOUNTINFO:
                assert text is not None
                return text
            return real_read(self, *args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(Path, "exists", exists)
        monkeypatch.setattr(Path, "read_text", read_text)

    return install


def test_a_read_only_mount_reads_as_read_only(mountinfo, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    mountinfo(OTHER_MOUNT + READ_ONLY)
    assert read_mount_options(Path("/music")) == "ro,nosuid,nodev,relatime"


def test_a_writable_mount_reads_as_read_write(mountinfo) -> None:  # type: ignore[no-untyped-def]
    mountinfo(READ_WRITE)
    assert read_mount_options(Path("/music")) == "rw,relatime"


def test_device_and_filesystem_survive_variable_optional_fields(mountinfo) -> None:  # type: ignore[no-untyped-def]
    """Parsing from the ``-`` separator, not a fixed index, is the only correct way."""
    mountinfo(READ_ONLY)
    assert read_mount_device(Path("/music")) == "8:17"
    assert read_mount_filesystem(Path("/music")) == "ext4"

    mountinfo(NO_OPTIONAL_FIELDS)
    assert read_mount_filesystem(Path("/music")) == "nfs4"


def test_a_path_that_is_not_a_mount_point_is_unknown_not_a_guess(mountinfo) -> None:  # type: ignore[no-untyped-def]
    mountinfo(OTHER_MOUNT)
    assert read_mount_options(Path("/music")) is None
    assert read_mount_device(Path("/music")) is None
    assert read_mount_filesystem(Path("/music")) is None


def test_no_mountinfo_at_all_is_unknown(mountinfo) -> None:  # type: ignore[no-untyped-def]
    mountinfo(None)
    assert read_mount_options(Path("/music")) is None


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (READ_ONLY, LibraryAccessMode.READ_ONLY),
        (READ_WRITE, LibraryAccessMode.READ_WRITE),
        (NO_OPTIONAL_FIELDS, LibraryAccessMode.READ_ONLY),
        (OTHER_MOUNT, LibraryAccessMode.UNKNOWN),
    ],
)
def test_the_probe_reports_the_access_mode_through_the_whole_path(  # type: ignore[no-untyped-def]
    mountinfo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    line: str,
    expected: LibraryAccessMode,
) -> None:
    """End to end through ``probe_music_mount``, on a directory that really exists."""
    target = tmp_path / "music"
    target.mkdir()
    mountinfo(line.replace("/music", str(target)))
    assert probe_music_mount(target).access_mode is expected
