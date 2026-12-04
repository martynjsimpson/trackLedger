"""The library scan job.

Runs a scan on the durable queue built in release 0.1, so it inherits
checkpointing, lease fencing, cancellation at safe boundaries and restart
recovery without any of that being rebuilt.

Scans are long. A 20,000-file library takes minutes at best, so the two
properties that matter are that progress is visible while it runs, and that
stopping it — by cancelling, or by redeploying the stack — leaves the catalogue
consistent rather than half-written. Both come from the queue: the scanner
checkpoints through the job and commits in batches, and it is asked at every
directory boundary whether it should stop.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from trackledger.analysis import reservations
from trackledger.catalogue.scanner import Scanner
from trackledger.logging import get_logger
from trackledger.persistence.analysis import OperationKind
from trackledger.persistence.catalogue import ScanMode, ScanStatus

if TYPE_CHECKING:
    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.catalogue.scanner import ScanProgress
    from trackledger.config import Settings
    from trackledger.jobs.handlers import JobContext

__all__ = ["describe_progress", "make_scan_handler"]

_logger = get_logger(__name__)

#: Outcome counters, in the order they are reported, paired with the words the
#: Jobs page shows. Every file seen lands in exactly one of them, so a reader
#: can add them up and get the number in front of "files".
#:
#: `files_added` and `files_promoted` are deliberately worded differently:
#: "new" means a file that was not in the catalogue, "newly readable" means one
#: that was, unchanged on disk, which this release learned to read.
_OUTCOMES: tuple[tuple[str, str], ...] = (
    ("files_added", "new"),
    ("files_updated", "updated"),
    ("files_promoted", "newly readable"),
    ("files_unchanged", "unchanged"),
    ("files_unsupported", "not analysed"),
    ("files_failed", "failed"),
)


def describe_progress(progress: ScanProgress) -> str:
    """One line of live progress for the Jobs page.

    Only non-zero outcomes are listed, so an ordinary rescan stays short while
    an unusual one explains itself. Before 0.2.5 this reported added and
    unchanged alone, which was complete at the time — those were the only
    outcomes a file could have that anyone could act on.

    It stopped being complete when 0.2.5 added promotion. A scan that read
    1,702 newly supported files reported "0 new", because none of them were
    new and none of them were unchanged. That is precisely the scan the owner
    watches after upgrading, so the one screen showing live progress was the
    one hiding the number the upgrade is about.
    """
    parts = [f"{progress.files_seen:,} files"]
    parts += [
        f"{value:,} {label}"
        for attribute, label in _OUTCOMES
        if (value := getattr(progress, attribute, 0))
    ]
    return " · ".join(parts)


def make_scan_handler(settings: Settings, factory: sessionmaker[Session]) -> Any:
    """Build the scan handler, bound to this worker's settings and sessions.

    A factory rather than a plain function because the handler needs a session
    factory and the assets path, and the handler protocol deliberately gives a
    handler nothing but its payload — so a handler cannot quietly acquire
    capabilities the worker did not mean to grant it.
    """

    def library_scan(context: JobContext) -> dict[str, object]:
        payload = context.payload
        library_id = payload.get("library_id")
        if not library_id:
            raise ValueError("library_scan requires 'library_id' in its payload")

        requested = str(payload.get("mode", ScanMode.INCREMENTAL.value))
        mode = ScanMode.FULL if requested == ScanMode.FULL.value else ScanMode.INCREMENTAL
        resolved_library = UUID(str(library_id))

        # Release 0.3 gives scans the same exclusive reservation analysis takes,
        # so the two cannot run together. A scan replacing revisions underneath
        # a running analysis is how evidence ends up attributed to bytes that
        # are no longer there — and before this, nothing prevented it.
        with factory() as session, session.begin():
            reservation = reservations.acquire(
                session,
                resolved_library,
                OperationKind.SCAN,
                holder="scan worker",
                lease_seconds=settings.job_lease_seconds,
            )

        def report(progress: ScanProgress) -> None:
            # Checkpointing renews the lease as well as reporting progress, so a
            # scan that is making progress cannot be reaped as abandoned. The
            # library reservation is renewed from the same call, so the two
            # leases cannot drift apart.
            with factory() as renewal, renewal.begin():
                reservations.renew(renewal, reservation, lease_seconds=settings.job_lease_seconds)
            context.checkpoint(current=progress.files_seen, stage=describe_progress(progress))

        scanner = Scanner(
            factory,
            assets_dir=Path(settings.assets_dir),
            should_stop=context.should_stop,
            on_progress=report,
        )
        try:
            result = scanner.scan(
                resolved_library,
                mode=mode,
                job_id=UUID(str(payload["job_id"])) if payload.get("job_id") else None,
            )
        finally:
            with factory() as session, session.begin():
                reservations.release(session, reservation)

        if result.status is ScanStatus.FAILED:
            raise RuntimeError(f"Scan failed: {'; '.join(result.errors) or 'no detail recorded'}")

        return {
            "scan_run_id": str(result.scan_run_id),
            "status": result.status.value,
            "files_seen": result.progress.files_seen,
            "files_added": result.progress.files_added,
            "files_updated": result.progress.files_updated,
            "files_unchanged": result.progress.files_unchanged,
            # Recorded alongside the rest so the job's own result reconciles
            # with the scan run's: seen == added + updated + promoted +
            # unchanged + unsupported + failed.
            "files_promoted": result.progress.files_promoted,
            "files_unsupported": result.progress.files_unsupported,
            "files_failed": result.progress.files_failed,
            "files_missing": result.files_missing,
            "artwork_stored": result.progress.artwork_stored,
            "coverage_complete": result.traversal.coverage_complete,
            "duration_seconds": round(result.duration_seconds, 2),
        }

    return library_scan
