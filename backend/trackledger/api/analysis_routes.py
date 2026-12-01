"""Analysis control and status.

Two things this module is careful about, both of them about honesty rather than
mechanism.

**Analysis freshness is reported separately from scan status.** They answer
different questions and conflating them is how a dashboard ends up implying a
library is clean when it has merely not been examined. A scan says what exists;
analysis says what has been compared. A library scanned an hour ago and analysed
last week is a normal state, and the interface has to be able to say so.

**Coverage is reported per mechanism, with the reason for every gap.** "No
duplicates found" and "nothing has been analysed" and "FFmpeg is not installed"
are three different answers, and :func:`analysis_status` keeps them apart. Each
mechanism reports how many eligible files have current evidence, how many are
stale, how many the mechanism does not apply to, how many could not be obtained
and why — so the Duplicates page can lead with "this is an incomplete picture,
here is what is missing" instead of a number.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from trackledger.analysis.capabilities import Capability, capability_report
from trackledger.analysis.engine import DEFAULT_MECHANISMS
from trackledger.analysis.payload import PAYLOAD_ALGORITHMS
from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.logging import get_logger
from trackledger.persistence.analysis import (
    AnalysisRun,
    AnalysisStatus,
    EvidenceMechanism,
    EvidenceStatus,
    FileEvidence,
    LibraryOperation,
)
from trackledger.persistence.catalogue import (
    File,
    FileKind,
    FileRevision,
    FileState,
    Library,
    ParseStatus,
    ScanRun,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

__all__ = ["analysis_router"]

_logger = get_logger(__name__)

analysis_router = APIRouter(tags=["analysis"])

#: Human labels for each mechanism, and what it establishes. Served with the
#: status so the interface does not keep its own copy of the semantics — the
#: one thing in this release that must not be stated in two places and drift.
MECHANISM_LABELS: dict[str, dict[str, str]] = {
    EvidenceMechanism.PAYLOAD.value: {
        "label": "Encoded audio",
        "establishes": (
            "The same encoded audio under a documented, versioned rule for that "
            "container and codec. Tags and artwork may differ."
        ),
        "needs": "nothing beyond reading the file",
    },
    EvidenceMechanism.DECODED.value: {
        "label": "Decoded audio",
        "establishes": (
            "An identical decoded sample sequence, at the file's own sample rate and "
            "channel count. Computed for lossless codecs only."
        ),
        "needs": "FFmpeg",
    },
    EvidenceMechanism.FINGERPRINT.value: {
        "label": "Acoustic fingerprint",
        "establishes": (
            "Possibly the same recording. Requires alignment, coverage and duration "
            "to corroborate, and a score is never a probability."
        ),
        "needs": "Chromaprint (fpcalc)",
    },
    EvidenceMechanism.TEXT.value: {
        "label": "Text and duration",
        "establishes": (
            "A candidate worth reviewing. Never establishes that two files hold the same recording."
        ),
        "needs": "nothing beyond the catalogue",
    },
}


class AnalysisRequest(BaseModel):
    """Start an analysis run. Owner-initiated only; nothing analyses on deployment."""

    mode: Annotated[str, Field(pattern="^(incremental|full)$")] = "incremental"
    #: Which mechanisms to run. Empty or absent means all of them, which is the
    #: "run everything" option the brief asks for alongside per-mechanism
    #: selection.
    mechanisms: list[str] = Field(default_factory=list)


def _eligible_count(session: Session, library_id: Any) -> int:
    """Files that may participate in analysis.

    The same predicate the engine uses, so the denominator on the Duplicates
    page is the number the run actually worked through rather than a different
    count that happens to be nearby.
    """
    return int(
        session.execute(
            select(func.count())
            .select_from(File)
            .join(FileRevision, File.current_revision_id == FileRevision.id)
            .where(
                File.library_id == library_id,
                File.state == FileState.PRESENT.value,
                File.kind == FileKind.AUDIO_SUPPORTED.value,
                FileRevision.parse_status != ParseStatus.UNREADABLE.value,
            )
        ).scalar_one()
    )


@analysis_router.get("/analysis/status")
def analysis_status(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Coverage, freshness and capability, per mechanism.

    Deliberately verbose. An owner looking at duplicate counts needs to know
    what those counts are *of*, and the honest answer is usually "most of the
    library, with these gaps" rather than "the library".
    """
    from trackledger.config import get_settings

    settings = get_settings()
    library = session.execute(select(Library).limit(1)).scalar_one_or_none()
    if library is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No library is configured. Set one in Settings first.",
        )

    capabilities = capability_report(settings.ffmpeg_path, settings.fpcalc_path)
    eligible = _eligible_count(session, library.id)

    counted = {
        (mechanism, state): count
        for mechanism, state, count in session.execute(
            select(FileEvidence.mechanism, FileEvidence.status, func.count())
            .where(FileEvidence.library_id == library.id)
            .group_by(FileEvidence.mechanism, FileEvidence.status)
        ).all()
    }

    mechanisms: list[dict[str, Any]] = []
    for mechanism in DEFAULT_MECHANISMS:
        name = mechanism.value
        by_state = {state.value: counted.get((name, state.value), 0) for state in EvidenceStatus}
        current = by_state[EvidenceStatus.OK.value]
        recorded = sum(by_state.values())
        capability = (
            Capability.DECODE_AUDIO
            if mechanism is EvidenceMechanism.DECODED
            else Capability.FINGERPRINT
            if mechanism is EvidenceMechanism.FINGERPRINT
            else None
        )
        available = capability is None or capabilities.available(capability)
        mechanisms.append(
            {
                "mechanism": name,
                **MECHANISM_LABELS[name],
                "available": available,
                "unavailable_reason": (
                    None
                    if available or capability is None
                    else capabilities.reason_unavailable(capability)
                ),
                "eligible_files": eligible,
                "with_evidence": current,
                # Not "eligible minus recorded": a file whose evidence was never
                # attempted and one whose evidence failed are different, and
                # only one of them is fixed by running analysis again.
                "not_yet_analysed": max(eligible - recorded, 0),
                "not_applicable": by_state[EvidenceStatus.UNSUPPORTED.value],
                "unavailable": by_state[EvidenceStatus.UNAVAILABLE.value],
                "failed": by_state[EvidenceStatus.FAILED.value],
                "algorithms": (
                    {
                        container.value: f"{algorithm} {version}"
                        for container, (algorithm, version) in PAYLOAD_ALGORITHMS.items()
                    }
                    if mechanism is EvidenceMechanism.PAYLOAD
                    else None
                ),
            }
        )

    last_run = session.execute(
        select(AnalysisRun)
        .where(AnalysisRun.library_id == library.id)
        .order_by(AnalysisRun.started_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    last_scan = session.execute(
        select(ScanRun)
        .where(ScanRun.library_id == library.id)
        .order_by(ScanRun.started_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    operation = session.execute(
        select(LibraryOperation).where(
            LibraryOperation.library_id == library.id,
            LibraryOperation.released_at.is_(None),
        )
    ).scalar_one_or_none()

    return {
        "library_id": str(library.id),
        "eligible_files": eligible,
        "capabilities": capabilities.as_dict(),
        "mechanisms": mechanisms,
        "last_analysis": _run_summary(last_run),
        # Reported alongside, never merged. "Scanned an hour ago, analysed last
        # week" is a normal state and the interface has to be able to say it.
        "last_scan": (
            None
            if last_scan is None
            else {
                "id": str(last_scan.id),
                "mode": last_scan.mode,
                "status": last_scan.status,
                "finished_at": (
                    last_scan.finished_at.isoformat() if last_scan.finished_at else None
                ),
                "files_seen": last_scan.files_seen,
            }
        ),
        "analysis_is_stale": _is_stale(last_run, last_scan),
        "current_operation": (
            None
            if operation is None
            else {
                "kind": operation.kind,
                "job_id": str(operation.job_id) if operation.job_id else None,
                "acquired_at": operation.acquired_at.isoformat(),
            }
        ),
    }


def _is_stale(last_run: AnalysisRun | None, last_scan: ScanRun | None) -> bool:
    """Whether the catalogue has changed since it was last analysed.

    A scan that finished after the last analysis means files may have been
    added, changed or removed since the evidence was computed. That does not
    make the evidence wrong — it is per revision, and unchanged revisions keep
    theirs — but it does mean the *picture* is incomplete, which is a different
    claim and is the one worth surfacing.
    """
    if last_run is None:
        return last_scan is not None
    if last_scan is None or last_scan.finished_at is None:
        return False
    if last_run.finished_at is None:
        return False
    return last_scan.finished_at > last_run.finished_at


def _run_summary(run: AnalysisRun | None) -> dict[str, Any] | None:
    if run is None:
        return None
    return {
        "id": str(run.id),
        "mode": run.mode,
        "status": run.status,
        "mechanisms": list(run.mechanisms),
        "coverage_complete": run.coverage_complete,
        "files_considered": run.files_considered,
        "evidence_computed": run.evidence_computed,
        "evidence_reused": run.evidence_reused,
        "evidence_unsupported": run.evidence_unsupported,
        "evidence_unavailable": run.evidence_unavailable,
        "evidence_failed": run.evidence_failed,
        "groups_built": run.groups_built,
        "candidate_pairs_examined": run.candidate_pairs_examined,
        "pairs_recorded": run.pairs_recorded,
        # Surfaced rather than buried in detail: a capped run analysed less
        # than the library, and that has to be visible beside its counts.
        "blocks_capped": run.blocks_capped,
        "pairs_capped": run.pairs_capped,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "error": run.error,
        "detail": dict(run.detail),
    }


@analysis_router.post("/analysis/runs", status_code=status.HTTP_202_ACCEPTED)
def start_analysis(body: AnalysisRequest, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Enqueue a duplicate-analysis run.

    Refused while any operation holds the library, scan or analysis alike. The
    reservation is the authority; this check exists so the owner gets a clear
    message instead of a job that fails a second later.
    """
    from trackledger.analysis import reservations
    from trackledger.jobs import queue
    from trackledger.persistence.models import JobKind

    library = session.execute(select(Library).limit(1)).scalar_one_or_none()
    if library is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No library is configured. Set one in Settings first.",
        )

    requested: list[str] = []
    for name in body.mechanisms:
        try:
            requested.append(EvidenceMechanism(name).value)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Unknown mechanism '{name}'. Expected one of: "
                    f"{', '.join(mechanism.value for mechanism in EvidenceMechanism)}."
                ),
            ) from exc

    # Evaluated, not repaired: the API cannot write to `library_operation`, so
    # a reservation left behind by a killed container is reported as not
    # blocking and the worker reclaims it when it next acquires. See
    # `reservations.blocking_operation`.
    held = reservations.blocking_operation(session, library.id)
    if held is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"A {held.kind} is already running on this library. Wait for it to "
                "finish, or cancel it on the Jobs page."
            ),
        )

    job = queue.enqueue(
        session,
        kind=JobKind.DUPLICATE_ANALYSIS.value,
        pool="analysis",
        payload={
            "library_id": str(library.id),
            "mode": body.mode,
            "mechanisms": requested,
        },
        # Resumable by re-running it, not by blind retry — the same reasoning
        # the scan job uses. A half-finished analysis leaves valid evidence
        # behind, and the next run reuses it.
        max_attempts=1,
    )
    job_id = job.id
    session.commit()

    _logger.info(
        "analysis_enqueued",
        job_id=str(job_id),
        mode=body.mode,
        mechanisms=requested or "all",
    )
    return {
        "job_id": str(job_id),
        "mode": body.mode,
        "mechanisms": requested or [mechanism.value for mechanism in DEFAULT_MECHANISMS],
        "state": "queued",
    }


@analysis_router.get("/analysis/runs")
def list_analysis_runs(
    session: SessionDep,
    _owner: OwnerDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> dict[str, Any]:
    """Recent analysis runs, newest first."""
    runs = (
        session.execute(select(AnalysisRun).order_by(AnalysisRun.started_at.desc()).limit(limit))
        .scalars()
        .all()
    )
    return {"runs": [_run_summary(run) for run in runs]}


@analysis_router.post("/analysis/runs/{run_id}/cancel")
def cancel_analysis(run_id: str, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Cancel a running analysis through its job.

    Delegated to the job queue rather than implemented again here: cancellation
    at a safe item boundary is the queue's job and has been since 0.2, and a
    second mechanism would be a second thing to get wrong.
    """
    import uuid

    from trackledger.jobs import queue

    try:
        resolved = uuid.UUID(run_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Not a valid run id."
        ) from exc

    run = session.get(AnalysisRun, resolved)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such analysis run.")
    if run.status != AnalysisStatus.RUNNING.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This run is already {run.status}.",
        )
    if run.job_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("This run has no job to cancel. It will be released when its lease expires."),
        )

    state = queue.cancel(session, run.job_id)
    session.commit()
    return {"run_id": str(run.id), "job_id": str(run.job_id), "job_state": state}
