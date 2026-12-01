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

from trackledger.catalogue.scanner import Scanner
from trackledger.logging import get_logger
from trackledger.persistence.catalogue import ScanMode, ScanStatus

if TYPE_CHECKING:
    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.catalogue.scanner import ScanProgress
    from trackledger.config import Settings
    from trackledger.jobs.handlers import JobContext

__all__ = ["make_scan_handler"]

_logger = get_logger(__name__)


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

        def report(progress: ScanProgress) -> None:
            # Checkpointing renews the lease as well as reporting progress, so a
            # scan that is making progress cannot be reaped as abandoned.
            context.checkpoint(
                current=progress.files_seen,
                stage=(
                    f"{progress.files_seen} files · {progress.files_added} new · "
                    f"{progress.files_unchanged} unchanged"
                ),
            )

        scanner = Scanner(
            factory,
            assets_dir=Path(settings.assets_dir),
            should_stop=context.should_stop,
            on_progress=report,
        )
        result = scanner.scan(UUID(str(library_id)), mode=mode)

        if result.status is ScanStatus.FAILED:
            raise RuntimeError(f"Scan failed: {'; '.join(result.errors) or 'no detail recorded'}")

        return {
            "scan_run_id": str(result.scan_run_id),
            "status": result.status.value,
            "files_seen": result.progress.files_seen,
            "files_added": result.progress.files_added,
            "files_updated": result.progress.files_updated,
            "files_unchanged": result.progress.files_unchanged,
            "files_failed": result.progress.files_failed,
            "files_missing": result.files_missing,
            "artwork_stored": result.progress.artwork_stored,
            "coverage_complete": result.traversal.coverage_complete,
            "duration_seconds": round(result.duration_seconds, 2),
        }

    return library_scan
