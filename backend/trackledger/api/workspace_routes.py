"""The cleanup workspace: six states, what is left, and one suggested step.

Reads only. Each count is the total of the list its ``opens`` leads to, built
from that list's own filters (ADR-0046).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from fastapi import APIRouter
from sqlalchemy import func, select

from trackledger.api.admission import busy_operations
from trackledger.api.catalogue_routes import (
    COMPARABLE,
    ISSUE_FILTERS,
    projection_counts,
    scan_history,
)
from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.api.duplicate_routes import group_query, pair_query
from trackledger.api.planning_routes import current_library, inputs_changed
from trackledger.persistence.analysis import (
    AnalysisRun,
    AnalysisStatus,
    DuplicateEdge,
    KeeperOutcome,
)
from trackledger.persistence.catalogue import File, FileRevision, FileState, ScanRun, ScanStatus
from trackledger.persistence.models import Job, JobState
from trackledger.persistence.planning import SimulationRun, SimulationStatus
from trackledger.planning.batches import open_batch, state_of
from trackledger.planning.conflicts import favour_hash_joins
from trackledger.planning.previews import scan_changes
from trackledger.planning.stages import Stage
from trackledger.planning.workspace import (
    KEEPERS_TARGET,
    PAIRS_TARGET,
    Facts,
    Target,
    next_step,
    stage_target,
)

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session

__all__ = ["workspace_router"]

workspace_router = APIRouter(tags=["workspace"])

_STATES: Final = (
    ("analyse", "Ready to check"),
    ("processing", "Working now"),
    ("approve", "Ready to approve together"),
    ("review", "Needs your judgement"),
    ("approved", "Approved, not carried out"),
    ("exceptions", "Problems to sort out"),
)

_ISSUES: Final = (
    ("missing_artist", "Missing artist"),
    ("missing_title", "Missing title"),
    ("missing_album", "Missing album"),
    ("no_tags", "No tags at all"),
    ("no_artwork", "No embedded artwork"),
    ("missing_bpm_key", "Missing BPM or key"),
)

_NOT_ANALYSED: Final = {
    "scan": "No scan has finished yet.",
    "analysis": "The library has not been checked for duplicates yet.",
    "simulation": "No simulation has been run yet.",
}

_NOT_AVAILABLE: Final = "This release does not carry out changes."

#: ``(state, stage, label)`` for the figures about moves.
_MOVE_FIGURES: Final = (
    ("approve", Stage.READY_TO_APPROVE, "Moves you can approve"),
    ("approved", Stage.APPROVED_READY, "Approved moves"),
    ("exceptions", Stage.HELD_UP, "Moves that cannot go ahead yet"),
)

_VERIFIED: Final[dict[str, Any]] = {
    "key": "verified_changes",
    "label": "Changes carried out and checked",
    "unit": "change",
    "state": "unavailable",
    "count": None,
    "detail": "TrackLedger cannot carry out changes yet, so there is no progress to show.",
    "opens": None,
}


def _reading(
    count: int, target: Target, *, needs: str, measured: bool, running: bool
) -> dict[str, Any]:
    """A count with its provenance: never a number for work that has not been done."""
    if running:
        state, detail = "in_progress", "This is being worked out now."
    elif measured:
        state, detail = "ok", None
    else:
        state, detail = "not_analysed", _NOT_ANALYSED[needs]
    return {
        "state": state,
        "count": count if measured else None,
        "detail": detail,
        "opens": asdict(target) if measured else None,
    }


def _figure(key: str, label: str, unit: str, reading: dict[str, Any]) -> dict[str, Any]:
    return {"key": key, "label": label, "unit": unit, **reading}


def _file_count(session: Session, predicate: Any) -> int:
    """What the catalogue lists under ``predicate`` with no state asked for."""
    return session.execute(
        select(func.count())
        .select_from(File)
        .join(FileRevision, File.current_revision_id == FileRevision.id)
        .where(File.state.in_((FileState.PRESENT.value, FileState.UNSUPPORTED.value)), predicate)
    ).scalar_one()


def _job_counts(session: Session) -> tuple[int, int]:
    """``(running, queued)`` as the Jobs page's two tables total them."""
    active = (JobState.RUNNING.value, JobState.CANCEL_REQUESTED.value)
    running = session.execute(
        select(func.count()).where(Job.state.in_(active), Job.started_at.is_not(None))
    ).scalar_one()
    # The Jobs page also lists a running scan that has no job.
    jobless = session.execute(
        select(func.count()).where(
            ScanRun.job_id.is_(None), ScanRun.status == ScanStatus.RUNNING.value
        )
    ).scalar_one()
    queued = session.execute(
        select(func.count()).where(Job.state == JobState.QUEUED.value)
    ).scalar_one()
    return running + jobless, queued


def _review_counts(session: Session, library_id: UUID) -> tuple[int, int]:
    """``(undecided pairs, undecided groups with no clear keeper)``."""
    pairs = pair_query(library_id, classification=None, method=None, decision="undecided")
    distinct_pairs = pairs.with_only_columns(
        DuplicateEdge.revision_a_id, DuplicateEdge.revision_b_id
    ).distinct()
    groups = group_query(
        library_id,
        relation=None,
        decision_status="undecided",
        recommendation=KeeperOutcome.UNRESOLVED.value,
        min_members=None,
    )
    return (
        session.execute(select(func.count()).select_from(distinct_pairs.subquery())).scalar_one(),
        session.execute(select(func.count()).select_from(groups.subquery())).scalar_one(),
    )


@workspace_router.get("/workspace")
def get_workspace(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = current_library(session)
    # Before every query: without statistics the pair and proposal joins do not finish.
    favour_hash_joins(session)
    busy = busy_operations(session, library.id)
    _last, scanned, scan_running = scan_history(session)

    analysed_at = session.scalar(
        select(func.max(AnalysisRun.started_at)).where(
            AnalysisRun.library_id == library.id,
            AnalysisRun.status == AnalysisStatus.COMPLETED.value,
        )
    )
    analysed = analysed_at is not None
    simulation = session.scalar(
        select(SimulationRun)
        .where(
            SimulationRun.library_id == library.id,
            SimulationRun.status == SimulationStatus.COMPLETED.value,
        )
        .order_by(SimulationRun.started_at.desc())
        .limit(1)
    )
    simulated = simulation is not None

    running_jobs, queued_jobs = _job_counts(session)
    not_compared = _file_count(session, ISSUE_FILTERS["not_compared"])
    unreadable = _file_count(session, ISSUE_FILTERS["unreadable"])
    pairs, keepers = _review_counts(session, library.id)
    projected = projection_counts(session, library.id)
    totals = projected._mapping

    scanning = "scan" in busy or scan_running

    def from_scan(count: int, target: Target, *, also: bool = False) -> dict[str, Any]:
        return _reading(count, target, needs="scan", measured=scanned, running=scanning or also)

    def from_analysis(count: int, target: Target) -> dict[str, Any]:
        return _reading(
            count, target, needs="analysis", measured=analysed, running="analysis" in busy
        )

    def from_simulation(count: int, target: Target) -> dict[str, Any]:
        return _reading(
            count, target, needs="simulation", measured=simulated, running="simulation" in busy
        )

    def job_reading(count: int) -> dict[str, Any]:
        return {"state": "ok", "count": count, "detail": None, "opens": asdict(Target("jobs"))}

    def stage(value: Stage, label: str) -> dict[str, Any]:
        reading = from_simulation(totals[value.value], stage_target(value))
        return _figure(value.value, label, "proposal", reading)

    def files(issue: str) -> Target:
        return Target("catalogue", {"issue": issue})

    figures = {
        "analyse": [
            _figure(
                "not_compared",
                "Not yet checked for duplicates",
                "file",
                from_scan(not_compared, files("not_compared"), also="analysis" in busy),
            )
        ],
        "processing": [
            _figure("running", "Running", "job", job_reading(running_jobs)),
            _figure("queued", "Waiting to start", "job", job_reading(queued_jobs)),
        ],
        "approve": [stage(Stage.READY_TO_APPROVE, "Proposals nothing stands in the way of")],
        "review": [
            _figure(
                "pairs",
                "Possible duplicates to compare",
                "pair",
                from_analysis(pairs, PAIRS_TARGET),
            ),
            _figure(
                "keepers",
                "Copies with no clear best one",
                "group",
                from_analysis(keepers, KEEPERS_TARGET),
            ),
            stage(Stage.NEEDS_CHOICE, "Proposals that contradict each other"),
            stage(Stage.TO_CHECK, "Measured values to check"),
        ],
        "approved": [stage(Stage.APPROVED_READY, "Approved changes")],
        "exceptions": [
            stage(Stage.HELD_UP, "Cannot go ahead yet"),
            _figure(
                "unreadable",
                "Files that could not be read properly",
                "file",
                from_scan(unreadable, files("unreadable")),
            ),
        ],
    }
    if totals["moves"]:
        # A move comes from a path preview, so these wait for no simulation.
        for state, at, label in _MOVE_FIGURES:
            reading = {
                "state": "ok",
                "count": totals[f"moves_{at.value}"],
                "detail": None,
                "opens": asdict(Target("proposals", {"stage": at.value, "type": "move_file"})),
            }
            figures[state].append(_figure(f"moves_{at.value}", label, "proposal", reading))
    issues = [
        {
            "key": key,
            "label": label,
            "now": from_scan(totals[f"{key}__observed"], files(key)),
            "projected": from_simulation(
                totals[f"{key}__approved"],
                Target("catalogue", {"issue": key, "view": "approved"}),
            ),
        }
        for key, label in _ISSUES
    ]

    batch = open_batch(session, library.id)
    scan_completed = session.scalar(
        select(ScanRun.id)
        .where(ScanRun.library_id == library.id, ScanRun.status == ScanStatus.COMPLETED.value)
        .limit(1)
    )
    scan_since = analysed_at is not None and session.scalar(
        select(ScanRun.id).where(*scan_changes(library.id, analysed_at)).limit(1)
    )
    step = next_step(
        Facts(
            busy=busy,
            scan_completed=scan_completed is not None,
            eligible_files=_file_count(session, COMPARABLE),
            analysed=analysed,
            not_compared=not_compared,
            scan_changed_since_analysis=bool(scan_since),
            simulated=simulated,
            changed=()
            if simulation is None
            else tuple(inputs_changed(session, library.id, simulation)),
            approved_conflicting=totals["approved_conflicting"],
            ready_to_approve=totals[Stage.READY_TO_APPROVE.value],
            needs_choice=totals[Stage.NEEDS_CHOICE.value],
            keepers=keepers,
            pairs=pairs,
            to_check=totals[Stage.TO_CHECK.value],
            lapsed=totals["out_of_date"],
            approved_ready=totals[Stage.APPROVED_READY.value],
            moves_lapsed=totals["moves_out_of_date"],
            moves_ready=totals[f"moves_{Stage.READY_TO_APPROVE.value}"],
            moves_approved_ready=totals[f"moves_{Stage.APPROVED_READY.value}"],
            open_batch=None if batch is None else state_of(batch),
            batch_operations=0 if batch is None else batch.operation_count,
        )
    )

    return {
        "computed_at": datetime.now(UTC).isoformat(),
        "next_step": asdict(step),
        "not_available": _NOT_AVAILABLE,
        "states": [{"key": key, "label": label, "figures": figures[key]} for key, label in _STATES],
        "issues": issues,
        "approved_in_projection": totals["approved_applied"] if simulated else None,
        "verified": _VERIFIED,
    }
