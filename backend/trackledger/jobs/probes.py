"""Filesystem probes run by workers.

Two mounts, two very different questions.

**Assets** must be *writable*, and the worker is the only process that can prove
it: the API mounts assets read-only by design, so it cannot demonstrate
writability for itself
(``docs/adr/0022-the-worker-proves-the-assets-mount-writable.md``).
The worker writes,
fsyncs, reads back and deletes inside a dedicated subdirectory, and reports the
result with its heartbeat for the API to surface.

**Music** must never be written to. Its access mode is *read*, from the kernel's
own mount flags — see
``docs/adr/0005-read-only-mount-verification.md`` and
``docs/adr/0007-library-access-mode-detection.md``. A probe that wrote in order
to prove it could not write would succeed precisely when the mount was
misconfigured, which is the one case that matters.

Nothing here reads the *contents* of the music library. Release 0.1 does no
scanning.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from trackledger.logging import get_logger

__all__ = [
    "AssetsProbe",
    "LibraryAccessMode",
    "MusicProbe",
    "probe_assets_writable",
    "probe_music_mount",
    "read_mount_device",
    "read_mount_filesystem",
    "read_mount_options",
]

_logger = get_logger(__name__)

#: Subdirectory the write probe uses, so it never creates files directly in the
#: operator's assets directory.
_PROBE_SUBDIR = ".trackledger"

#: Cap on entries counted in the music directory. Only a liveness signal is
#: wanted, and a NAS library can hold tens of thousands of entries.
_MAX_ENTRIES_COUNTED = 1000


class LibraryAccessMode(StrEnum):
    """Effective access mode of the music mount.

    Per [ADR-0007](../../docs/adr/0007-library-access-mode-detection.md) this is
    a detected fact, not a policy judgement. Whether a given mode is *acceptable*
    is decided separately, per release: release 0.1 requires ``READ_ONLY``, and a
    future release will offer ``READ_WRITE`` as an opt-in for execution.
    """

    #: Mount carries the kernel's `ro` flag. The only mode release 0.1 accepts.
    READ_ONLY = "read_only"
    #: Mount is writable. Correct for a future execution deployment; wrong for
    #: release 0.1, which has no execution capability to justify the risk.
    READ_WRITE = "read_write"
    #: Could not be determined. Never treated as a pass, and never as a
    #: confirmed writable mount. "Unknown is a valid answer" (PRD.md §4).
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class MusicProbe:
    """Observed state of the music mount. Safe to expose on a status endpoint.

    Reports the container-internal path only. The host path is deployment
    configuration that belongs to the operator, not in application output.
    """

    path: str
    exists: bool
    is_directory: bool
    readable: bool
    access_mode: LibraryAccessMode
    mount_options: str | None = None
    entry_count: int | None = None
    #: Mount identity and informational free space (CAT-01). All optional:
    #: a bind mount that is not itself a mount point has no mountinfo line,
    #: and "unknown" is a valid answer (PRD §4).
    device: str | None = None
    filesystem: str | None = None
    total_bytes: int | None = None
    free_bytes: int | None = None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class AssetsProbe:
    """Result of the assets write probe. Safe to expose on a status endpoint."""

    path: str
    exists: bool
    is_directory: bool
    readable: bool
    writable: bool
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def read_mount_options(target: Path) -> str | None:
    """Return the kernel's mount options for ``target``, or ``None``.

    Reads ``/proc/self/mountinfo``, where field 6 holds the per-mount options.
    Returns ``None`` when the path is not itself a mount point, or on a system
    with no ``mountinfo`` — which callers must report as unknown rather than
    assuming either answer.

    Verified behaviour (see ADR-0005): a `:ro` bind reports
    ``ro,nosuid,nodev,relatime`` and a `:rw` bind of the same host directory
    reports ``rw,...``.
    """
    fields = _mountinfo_fields(target)
    return fields[5] if fields is not None and len(fields) >= 6 else None


def _mountinfo_fields(target: Path) -> list[str] | None:
    """The ``/proc/self/mountinfo`` line for ``target``, split into fields.

    ``None`` when the path is not itself a mount point, or on a system with no
    ``mountinfo`` — which callers must report as unknown rather than assuming
    either answer.

    Field layout: ``id parent major:minor root mountpoint options
    [optional...] - fstype source superoptions``.
    """
    mountinfo = Path("/proc/self/mountinfo")
    if not mountinfo.exists():
        return None

    wanted = str(target)
    try:
        for line in mountinfo.read_text().splitlines():
            fields = line.split()
            if len(fields) >= 6 and fields[4] == wanted:
                return fields
    except OSError as exc:
        _logger.warning("mountinfo_unreadable", error=str(exc))
        return None
    return None


def read_mount_device(target: Path) -> str | None:
    """Return the mount's device identity (``major:minor``), or ``None``.

    CAT-01 asks Settings to show *mount identity*, and this is the honest form
    of it: the kernel's device number for whatever is mounted there. It changes
    when the mount changes, which is the question an operator is really asking
    — "is this still the share I configured?" — and it answers it without
    disclosing the host-side path, which is the operator's configuration and
    does not belong in application output.
    """
    fields = _mountinfo_fields(target)
    return fields[2] if fields is not None and len(fields) >= 3 else None


def read_mount_filesystem(target: Path) -> str | None:
    """Return the mount's filesystem type, or ``None``.

    In ``mountinfo`` the variable-length optional fields are terminated by a
    lone ``-``, after which the filesystem type comes first. Parsing from the
    separator rather than a fixed index is the only correct way to read it.
    """
    fields = _mountinfo_fields(target)
    if fields is None or "-" not in fields:
        return None
    separator = fields.index("-")
    return fields[separator + 1] if len(fields) > separator + 1 else None


def _free_space(target: Path) -> tuple[int | None, int | None]:
    """Total and available bytes on the filesystem holding ``target``.

    Informational only, per CAT-01 — the library is read-only, so this is
    context for the operator, never an input to a decision. ``f_bavail`` rather
    than ``f_bfree``: the space actually usable, not including the reserve.
    """
    try:
        stats = os.statvfs(target)
    except OSError as exc:
        _logger.debug("statvfs_failed", path=str(target), error=str(exc))
        return None, None
    return stats.f_frsize * stats.f_blocks, stats.f_frsize * stats.f_bavail


def _access_mode_from_options(options: str | None) -> LibraryAccessMode:
    """Map kernel mount options onto an access mode."""
    if options is None:
        return LibraryAccessMode.UNKNOWN
    flags = options.split(",")
    if "ro" in flags:
        return LibraryAccessMode.READ_ONLY
    if "rw" in flags:
        return LibraryAccessMode.READ_WRITE
    return LibraryAccessMode.UNKNOWN


def probe_music_mount(path: Path) -> MusicProbe:
    """Observe the music mount without writing to it.

    **This function never writes to the music library**, in any configuration,
    including one misconfigured as writable. It stats the path, lists a bounded
    number of entries, and reads the kernel's mount flags.
    """
    path_str = str(path)
    try:
        exists = path.exists()
    except OSError as exc:
        return MusicProbe(
            path=path_str,
            exists=False,
            is_directory=False,
            readable=False,
            access_mode=LibraryAccessMode.UNKNOWN,
            error=f"{type(exc).__name__}: {exc.strerror or exc}",
        )

    if not exists:
        return MusicProbe(
            path=path_str,
            exists=False,
            is_directory=False,
            readable=False,
            access_mode=LibraryAccessMode.UNKNOWN,
            error="Mount point does not exist inside the container.",
        )

    is_directory = path.is_dir()
    options = read_mount_options(path)
    access_mode = _access_mode_from_options(options)
    device = read_mount_device(path)
    filesystem = read_mount_filesystem(path)
    total_bytes, free_bytes = _free_space(path)

    readable = False
    entry_count: int | None = None
    error: str | None = None
    if is_directory:
        try:
            readable = os.access(path, os.R_OK)
            if readable:
                count = 0
                with os.scandir(path) as entries:
                    for _ in entries:
                        count += 1
                        if count >= _MAX_ENTRIES_COUNTED:
                            break
                entry_count = count
        except OSError as exc:
            readable = False
            error = f"{type(exc).__name__}: {exc.strerror or exc}"
    else:
        error = "Mount point exists but is not a directory."

    return MusicProbe(
        path=path_str,
        exists=True,
        is_directory=is_directory,
        readable=readable,
        access_mode=access_mode,
        mount_options=options,
        entry_count=entry_count,
        device=device,
        filesystem=filesystem,
        total_bytes=total_bytes,
        free_bytes=free_bytes,
        error=error,
    )


def probe_assets_writable(path: Path) -> AssetsProbe:
    """Verify the assets mount is readable and writable, by actually writing.

    Writing is appropriate here and not for music: this directory is
    TrackLedger's own storage, it holds no irreplaceable data, and writability is
    the property that actually needs proving. The probe writes inside a dedicated
    subdirectory, fsyncs, reads back and removes the file.

    Reports failure rather than raising: it backs a status endpoint.
    """
    path_str = str(path)
    try:
        if not path.exists():
            return AssetsProbe(
                path=path_str,
                exists=False,
                is_directory=False,
                readable=False,
                writable=False,
                error="Mount point does not exist inside the container.",
            )
        if not path.is_dir():
            return AssetsProbe(
                path=path_str,
                exists=True,
                is_directory=False,
                readable=False,
                writable=False,
                error="Mount point exists but is not a directory.",
            )

        readable = os.access(path, os.R_OK)
        probe_dir = path / _PROBE_SUBDIR
        probe_dir.mkdir(parents=True, exist_ok=True)
        probe_file = probe_dir / f"write-probe-{uuid4().hex}"
        expected = b"trackledger write probe"

        try:
            # fsync, so the probe reflects durability rather than only the page
            # cache. A NAS bind mount that accepts writes but cannot flush them
            # is a failure worth catching here.
            with probe_file.open("wb") as handle:
                handle.write(expected)
                handle.flush()
                os.fsync(handle.fileno())
            observed = probe_file.read_bytes()
            if observed != expected:
                return AssetsProbe(
                    path=path_str,
                    exists=True,
                    is_directory=True,
                    readable=readable,
                    writable=False,
                    error="Write succeeded but read-back did not match.",
                )
        finally:
            probe_file.unlink(missing_ok=True)

    except OSError as exc:
        return AssetsProbe(
            path=path_str,
            exists=path.exists(),
            is_directory=path.is_dir() if path.exists() else False,
            readable=False,
            writable=False,
            error=f"{type(exc).__name__}: {exc.strerror or exc}",
        )

    return AssetsProbe(
        path=path_str, exists=True, is_directory=True, readable=readable, writable=True
    )
