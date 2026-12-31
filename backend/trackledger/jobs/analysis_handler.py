"""The duplicate-analysis job.

Runs on the durable queue release 0.1 built, so it inherits checkpointing, lease
fencing, cancellation at safe boundaries and restart recovery without any of
that being rebuilt — exactly as the scan job does.

Analysis is long: on a 45,000-file library the first run reads every file twice
over, once to hash its payload and once to fingerprint it. So the two properties
that matter are the ones the scan job already established. Progress has to be
visible while it runs, and stopping it — by cancelling, or by redeploying the
stack — has to leave the database consistent rather than half-written. Both come
from the queue: the engine checkpoints through the job, commits in bounded
batches, and is asked at every item boundary whether it should stop.

One addition over the scan job: the engine takes an **exclusive reservation** on
the library for the duration, and the reservation's lease is renewed from the
same checkpoint that renews the job's. A reservation that expired while its
analysis was still running would let a scan start underneath it, which is the
precise hazard the reservation exists to prevent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from uuid import UUID

from trackledger.analysis.engine import AnalysisEngine, describe_progress
from trackledger.logging import get_logger
from trackledger.persistence.analysis import AnalysisStatus, EvidenceMechanism

if TYPE_CHECKING:
    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.analysis.engine import AnalysisProgress
    from trackledger.config import Settings
    from trackledger.jobs.handlers import JobContext

__all__ = ["make_analysis_handler", "parse_mechanisms"]

_logger = get_logger(__name__)


def parse_mechanisms(raw: object) -> tuple[EvidenceMechanism, ...] | None:
    """Read the requested mechanisms from an untrusted payload.

    Payloads arrive over HTTP and are stored as JSONB, so nothing about their
    shape can be assumed. An unrecognised name is dropped rather than failing
    the job: the API validates the request, so a bad value here means a payload
    written by an older or newer version, and running the mechanisms that *are*
    recognised is more useful than refusing the lot.

    ``None`` means "everything", which is what an absent or empty list means.
    """
    if not isinstance(raw, list):
        return None
    wanted: list[EvidenceMechanism] = []
    for entry in raw:
        try:
            wanted.append(EvidenceMechanism(str(entry)))
        except ValueError:
            _logger.warning(
                "analysis_mechanism_unknown",
                requested=str(entry),
                detail="ignored; the rest of the requested mechanisms will run",
            )
    return tuple(wanted) or None


def make_analysis_handler(settings: Settings, factory: sessionmaker[Session]) -> Any:
    """Build the analysis handler, bound to this worker's settings and sessions.

    A factory rather than a plain function for the same reason the scan handler
    is one: the handler needs a session factory, and the handler protocol
    deliberately gives a handler nothing but its payload, so it cannot quietly
    acquire capabilities the worker did not mean to grant it.
    """

    def duplicate_analysis(context: JobContext) -> dict[str, object]:
        payload = context.payload
        library_id = payload.get("library_id")
        if not library_id:
            raise ValueError("duplicate_analysis requires 'library_id' in its payload")

        requested = str(payload.get("mode", "incremental"))
        mode = "full" if requested == "full" else "incremental"
        mechanisms = parse_mechanisms(payload.get("mechanisms"))

        def report(progress: AnalysisProgress) -> None:
            # Checkpointing renews the job's lease as well as reporting
            # progress, so an analysis that is making progress cannot be reaped
            # as abandoned. The engine renews its library reservation from the
            # same call.
            context.checkpoint(
                current=progress.current,
                # 0, not None, so a stage with no total drops the previous one.
                total=progress.total or 0,
                stage=describe_progress(progress),
            )

        engine = AnalysisEngine(
            factory,
            settings,
            should_stop=context.should_stop,
            on_progress=report,
        )
        result = engine.run(
            UUID(str(library_id)),
            mode=mode,
            mechanisms=mechanisms,
            job_id=None if payload.get("job_id") is None else UUID(str(payload["job_id"])),
        )

        if result.status is AnalysisStatus.FAILED:
            raise RuntimeError(
                f"Check for duplicates failed: {'; '.join(result.errors) or 'no detail recorded'}"
            )

        from trackledger.jobs.queue import enqueue
        from trackledger.persistence.analysis import RecordingPolicy

        with factory.begin() as session:
            policy = session.get(RecordingPolicy, UUID(str(library_id)))
            if (
                result.status is not AnalysisStatus.CANCELLED
                and policy
                and (policy.rules.get("tags") or policy.rules.get("audio"))
            ):
                enqueue(
                    session,
                    kind="recording_review",
                    pool="analysis",
                    payload={"library_id": str(library_id)},
                    idempotency_key=f"recording-review:{result.analysis_run_id}",
                )
        return {
            "analysis_run_id": str(result.analysis_run_id),
            "status": result.status.value,
            "mode": mode,
            "mechanisms": [mechanism.value for mechanism in result.mechanisms],
            "files_considered": result.progress.files_considered,
            "evidence_computed": result.progress.evidence_computed,
            "evidence_reused": result.progress.evidence_reused,
            "evidence_unsupported": result.progress.evidence_unsupported,
            "evidence_unavailable": result.progress.evidence_unavailable,
            "evidence_failed": result.progress.evidence_failed,
            "groups_built": result.progress.groups_built,
            "candidate_pairs_examined": result.progress.candidate_pairs_examined,
            "pairs_recorded": result.progress.pairs_recorded,
            "blocks_capped": result.progress.blocks_capped,
            "pairs_capped": result.progress.pairs_capped,
            "recommendations": result.progress.recommendations,
            "inheritance_suggestions": result.progress.suggestions,
            # Reported with the rest rather than inferred by a reader: a run
            # that hit a cap or could not compute a mechanism analysed less
            # than the library, and that is not a detail to leave out.
            "coverage_complete": result.coverage_complete,
            "duration_seconds": round(result.duration_seconds, 2),
        }

    return duplicate_analysis
