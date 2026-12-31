"""Is this still the library we analysed?

``library.mount_identity`` has existed since 0.2 and has never been written. The
0.2 progress notes are explicit about the consequence: "Detecting a *replaced*
mount across restarts still needs it, which is 0.3 work." This is that work.

The problem it solves is specific. Paths are stored relative to the library
root, and all of 0.3's evidence is attributed to those paths. If the operator
redeploys with ``MUSIC_PATH`` pointing somewhere else — a different share, a
restored backup, an empty directory while a NAS volume is still mounting — then
every path still resolves and every one resolves to different audio. Analysis
would attribute payload hashes and fingerprints from one collection to the
catalogue of another, and nothing would look wrong.

**What identity is, and what it is not.** The kernel's device number for
whatever is mounted at the root, with the filesystem type. It is deliberately
not the host path, which is the operator's configuration and is never recorded
in application output or in the database. It is also not a fingerprint of the
contents: a library gains and loses files constantly and that is not a replaced
mount.

**Its limits are real and are recorded.** A device number is stable across a
reboot on a NAS, but it is not guaranteed to be: a bind mount that is not itself
a mount point has no `mountinfo` line and yields no identity at all, and devices
can in principle be renumbered. So a mismatch is reported as **a change worth
your attention**, not as proof of tampering — and an absent identity is recorded
as absent rather than as agreement. "Unknown is a valid answer" (PRD §4).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from trackledger.logging import get_logger
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import Library

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.orm import Session

__all__ = ["MountCheck", "MountIdentityChangedError", "check_mount_identity", "identity_of"]

_logger = get_logger(__name__)


class MountIdentityChangedError(Exception):
    """The music mount is not the one previously recorded.

    Raised to stop an analysis run rather than letting it attribute evidence
    from one filesystem to another's catalogue. Recoverable by the operator in
    one of two ways, both of which the message names: restore the original
    mount, or confirm the new one deliberately.
    """


@dataclass(frozen=True, slots=True)
class MountCheck:
    """What the identity check found."""

    #: Identity observed now, or ``None`` when it could not be determined.
    observed: str | None
    #: Identity previously recorded, or ``None`` on first use.
    recorded: str | None
    #: Whether this check wrote the observed identity to the library row.
    stored: bool
    #: Whether the two disagree. Never true when either is ``None``.
    changed: bool

    @property
    def is_known(self) -> bool:
        return self.observed is not None

    def as_dict(self) -> dict[str, object]:
        return {
            "observed": self.observed,
            "recorded": self.recorded,
            "changed": self.changed,
            "known": self.is_known,
        }


def identity_of(path: Path) -> str | None:
    """Observe the mount identity at ``path``, or ``None`` if it cannot be read.

    Reads the kernel's mount table and nothing in the folder, so that asking when
    a batch is confirmed touches no part of the library.

    The probes are imported here rather than at module level, and deliberately.
    ``trackledger.jobs`` imports the worker, the worker imports the analysis
    job handler, and that handler imports the analysis engine — which imports
    this module. A module-level import would close that cycle and leave the
    engine half-initialised. The real fix is that a filesystem probe does not
    belong under ``jobs``; moving it is a refactor for its own change rather
    than one buried in a release.
    """
    from trackledger.jobs.probes import read_mount_device, read_mount_filesystem

    try:
        if not (path.is_dir() and os.access(path, os.R_OK)):
            return None
    except OSError:
        return None
    device = read_mount_device(path)
    if device is None:
        return None
    return f"{device}:{read_mount_filesystem(path) or 'unknown'}"


def check_mount_identity(
    session: Session,
    library_id: object,
    music_dir: Path,
    *,
    store_when_absent: bool = True,
) -> MountCheck:
    """Compare the mount's identity with the one recorded, and record it if new.

    Args:
        session: An open session. The library row is updated in it, not
            committed — the caller owns the transaction boundary.
        library_id: The library to check.
        music_dir: The container-internal mount point.
        store_when_absent: Whether to record the identity when none is stored.
            This is how the dormant column gets its first value, and it is the
            one case where a difference is not a change: there is nothing to
            differ from.

    Raises:
        MountIdentityChangedError: A recorded identity disagrees with the observed
            one.
    """
    library = session.get(Library, library_id)
    if library is None:
        raise ValueError(f"No such library: {library_id}")

    observed = identity_of(music_dir)
    recorded = library.mount_identity

    if observed is None:
        # Not an agreement and not a disagreement. A bind mount that is not
        # itself a mount point genuinely has no identity, and recording
        # "unknown" as a match would make the check pass by accident forever.
        _logger.info(
            "mount_identity_unknown",
            detail=(
                "the mount has no mountinfo entry, so a replaced mount cannot be "
                "detected for this deployment"
            ),
        )
        return MountCheck(observed=None, recorded=recorded, stored=False, changed=False)

    if recorded is None:
        if store_when_absent:
            library.mount_identity = observed
            library.updated_at = utc_now()
            _logger.info("mount_identity_recorded", identity=observed)
            return MountCheck(observed=observed, recorded=None, stored=True, changed=False)
        return MountCheck(observed=observed, recorded=None, stored=False, changed=False)

    if recorded != observed:
        raise MountIdentityChangedError(
            f"the music mount's identity is now {observed}, but this library was "
            f"catalogued against {recorded}. Every stored path would resolve against a "
            "different filesystem, so the check for duplicates has stopped rather than attribute "
            "evidence from one collection to another's catalogue. If the mount was "
            "changed deliberately, run a full verification scan to re-observe the "
            "library; if it was not, restore the original mount and redeploy."
        )

    return MountCheck(observed=observed, recorded=recorded, stored=False, changed=False)
