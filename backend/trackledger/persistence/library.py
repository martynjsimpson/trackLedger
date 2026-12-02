"""Provisioning the library from configuration.

There is no setup UI, and configuration comes from the deployment's
environment, so something has to create the library row. That something is the
migration task: it is the one container guaranteed to run exactly once per
deployment, before anything serves traffic, and the only one holding the owner
role.

This was missed in release 0.2.0 and 0.2.1. Local development always had a row
inserted by hand, so a fresh deployment reached a dead end: the Overview said
"no library configured", Settings said the same, and nothing in the application
could create one. The lesson is that a first-run path has to be exercised from
an empty database, not from whatever state a developer's machine happens to be
in — which is why the smoke test now starts from no library row.

**Changing the quarantine path is the delicate part.** CAT-11 requires that
previous quarantine locations stay excluded, so that renaming the setting does
not silently re-ingest everything quarantined under the old name. That is
handled here rather than at scan time, because the scan only sees the current
configuration.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import or_, select, update

from trackledger.logging import get_logger
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import File, FileState, Library

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session

    from trackledger.config import Settings

__all__ = ["ensure_library", "resolve_library"]

_logger = get_logger(__name__)


def resolve_library(session: Session) -> Library | None:
    """The configured library, resolved the same way by every caller.

    ``SELECT ... LIMIT 1`` with no ``ORDER BY`` has **no defined result** once
    more than one row matches. PostgreSQL may return either, and an ordinary
    ``UPDATE`` is enough to change which: the rewritten tuple moves in the heap,
    and a sequential scan then reaches a different row first.

    Six call sites each made that undefined choice independently, which meant
    they could disagree *within one deployment*. Release 0.3's first write to
    ``library.mount_identity`` is exactly such an UPDATE. The 0.3.0 release gate
    caught the consequence: a deployment holding 45 catalogued files and 134
    pieces of evidence reported an empty catalogue and no duplicate groups,
    because the scan and the analysis had resolved one library and the review
    endpoints another. Zeros presented as a clean result is the specific failure
    this project refuses to ship.

    The order is ``created_at`` then ``id``. ``created_at`` alone is not enough:
    rows inserted in one transaction share it, so ``id`` breaks the tie and
    makes the answer total.

    Returning the oldest row is deliberate — that is the one the migration task
    provisioned from configuration.
    """
    return session.execute(
        select(Library).order_by(Library.created_at, Library.id).limit(1)
    ).scalar_one_or_none()


def ensure_library(session: Session, settings: Settings) -> Library:
    """Create the library from configuration, or reconcile the existing one.

    Idempotent, and safe to run on every deployment. Returns the library.

    On an existing library this updates the name, root path and exclusions to
    match configuration, and — if the quarantine path has changed — retains the
    previous one so its contents stay excluded.
    """
    library = resolve_library(session)
    root_path = str(settings.music_dir)
    quarantine = settings.quarantine_dir.strip().strip("/")
    exclusions = settings.exclusion_list

    if library is None:
        library = Library(
            name=settings.library_name,
            root_path=root_path,
            quarantine_path=quarantine,
            previous_quarantine_paths=[],
            exclusions=exclusions,
        )
        session.add(library)
        session.flush()
        _logger.info(
            "library_provisioned",
            library_id=str(library.id),
            name=library.name,
            root_path=root_path,
            quarantine_path=quarantine,
            exclusions=exclusions,
        )
        return library

    changes: dict[str, object] = {}

    if library.name != settings.library_name:
        changes["name"] = settings.library_name
        library.name = settings.library_name

    if library.root_path != root_path:
        # The mount point is fixed by the Compose file, so this changing means
        # the deployment was reconfigured. Worth logging loudly: every
        # catalogued path is relative to it.
        _logger.warning(
            "library_root_changed",
            previous=library.root_path,
            current=root_path,
            detail=(
                "Catalogued paths are relative to the library root. If the "
                "underlying directory also changed, run a full verification scan."
            ),
        )
        changes["root_path"] = root_path
        library.root_path = root_path

    if library.quarantine_path != quarantine:
        # CAT-11: the old location must stay excluded, or a rename would
        # silently re-ingest everything quarantined under it.
        previous = [str(path) for path in library.previous_quarantine_paths]
        if library.quarantine_path and library.quarantine_path not in previous:
            previous.append(library.quarantine_path)
        changes["quarantine_path"] = quarantine
        changes["previous_quarantine_paths"] = previous
        _logger.warning(
            "quarantine_path_changed",
            previous=library.quarantine_path,
            current=quarantine,
            retained_exclusions=previous,
            detail=(
                "The previous quarantine location stays excluded, so files "
                "quarantined under it are not re-ingested."
            ),
        )
        library.quarantine_path = quarantine
        library.previous_quarantine_paths = previous
        reclassified = _quarantine_existing_files(session, library.id, quarantine)
        if reclassified:
            changes["files_reclassified_as_quarantined"] = reclassified

    if list(library.exclusions) != exclusions:
        changes["exclusions"] = exclusions
        library.exclusions = exclusions

    if changes:
        library.updated_at = utc_now()
        session.flush()
        _logger.info("library_reconciled", library_id=str(library.id), changes=changes)

    return library


def _quarantine_existing_files(session: Session, library_id: UUID, quarantine: str) -> int:
    """Mark files already catalogued under a newly configured quarantine path.

    Without this the next scan prunes that subtree, finds those paths unvisited
    and — having achieved complete coverage — marks them ``missing``, which is
    wrong: they are present, just reserved. ``quarantined`` is a live state, so
    the one-active-row-per-path index still holds.
    """
    prefix = f"{quarantine}/"
    statement = (
        update(File)
        .where(
            File.library_id == library_id,
            File.state != FileState.QUARANTINED.value,
            or_(
                File.relative_path == quarantine,
                # autoescape, because the default quarantine directory is
                # "_quarantine" and an unescaped "_" is a LIKE wildcard that
                # would also match "Xquarantine/...".
                File.relative_path.startswith(prefix, autoescape=True),
            ),
        )
        .values(state=FileState.QUARANTINED.value, updated_at=utc_now())
        .execution_options(synchronize_session=False)
    )
    result = session.execute(statement)
    # Typed as Result, but an UPDATE always yields a CursorResult.
    return int(getattr(result, "rowcount", 0) or 0)
