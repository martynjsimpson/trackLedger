"""Paged job activity, including historical scans without a queue row."""

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from trackledger import __version__
from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.persistence.library import resolve_library
from trackledger.redaction import public_error

router = APIRouter()

_ROWS = """
    SELECT coalesce(j.id,s.id) AS job_id, coalesce(j.kind,'library_scan') AS kind,
           coalesce(j.state, case when s.status='completed' then 'succeeded' else s.status end) AS state,
           coalesce(s.mode,a.mode,j.payload->>'mode') AS mode,
           case when coalesce(s.finished_at,a.finished_at) is not null
                then coalesce(s.coverage_complete,a.coverage_complete) end AS coverage,
           coalesce(j.started_at,s.started_at) AS started_at,
           case when j.id is null then s.finished_at else j.finished_at end AS finished_at,
           j.progress_stage, j.progress_current, j.progress_total,
           coalesce(j.error,s.error) AS error, s.errors, s.inaccessible_paths,
           case when s.id is not null then format('Found %s · Added %s · Updated %s · Missing %s',
                s.files_seen,s.files_added,s.files_updated,s.files_missing)
                when a.id is not null then format('Examined %s pairs · Recorded %s · Built %s groups',
                a.candidate_pairs_examined,a.pairs_recorded,a.groups_built)
                when j.kind='accept_keepers' then j.progress_stage
                when j.kind='policy_simulation' and event.job_id is not null then format('%s proposals · %s conflicts',
                event.detail->>'proposals_current',event.detail->>'conflicts')
                when j.kind='move_planning' and event.job_id is not null then format('%s moves planned · %s left where they are',
                event.detail->>'planned',event.detail->>'left')
                when j.kind='metadata_lookup' and event.detail ? 'covers_found' then format(
                'Covers found %s, Not found %s',
                event.detail->>'covers_found',event.detail->>'covers_not_found')
                || case when event.detail->>'failed' <> '0' then format(', Failed %s',event.detail->>'failed') else '' end
                when j.kind='metadata_lookup' and event.detail ? 'clear' then format('Clear %s, To review %s, Not found %s',
                event.detail->>'clear',event.detail->>'review',event.detail->>'unresolved')
                || case when event.detail->>'failed' <> '0' then format(', Failed %s',event.detail->>'failed') else '' end
                when j.kind='metadata_lookup' and event.job_id is not null then format('Matched %s, Ambiguous %s, Unmatched %s',
                event.detail->>'matched',event.detail->>'ambiguous',event.detail->>'unmatched')
                || case when event.detail->>'failed' <> '0' then format(', Failed %s',event.detail->>'failed') else '' end
                when j.kind='audio_measurement' and event.job_id is not null then concat_ws(' · ',
                case when event.detail ? 'clear' then format('Clear %s · To check %s · Could not tell %s',
                event.detail->>'clear',event.detail->>'check',event.detail->>'unknown') end,
                case when event.detail ? 'signs' then format('Signs found %s',event.detail->>'signs') end,
                case when event.detail->>'failed' <> '0' then format('Failed %s',event.detail->>'failed') end)
                when j.kind='recording_review' and event.job_id is not null then format('Checked %s pairs', event.detail->>'checked')
                when j.kind='peak_envelope' and event.detail->>'status'='superseded' then 'Superseded'
                when p.status='ok' or (j.kind='peak_envelope' and event.detail->>'status'='ok') then 'Waveform recorded'
                when event.detail ? 'steps_completed' then format('%s steps completed',event.detail->>'steps_completed') end AS result,
           case when j.kind='peak_envelope' then jsonb_build_object(
              'file_id',j.payload->>'file_id','revision_id',j.payload->>'revision_id',
              'path',coalesce(j.payload->>'relative_path',f.relative_path),
              'current_path',j.payload->>'relative_path' is null) end AS subject,
           j.id is not null AS controllable, s.files_seen, j.payload->>'what' AS what
    FROM job j
    FULL JOIN (SELECT DISTINCT ON (coalesce(job_id,id)) * FROM scan_run
               ORDER BY coalesce(job_id,id), started_at DESC,id DESC) s ON s.job_id=j.id
    LEFT JOIN (SELECT DISTINCT ON (job_id) * FROM analysis_run
               ORDER BY job_id,started_at DESC,id DESC) a ON a.job_id=j.id
    LEFT JOIN job_event event ON event.job_id=j.id AND event.event='succeeded'
    LEFT JOIN file_peaks p ON p.job_id=j.id
    LEFT JOIN file f ON j.kind='peak_envelope' AND f.id=cast(j.payload->>'file_id' as uuid)
"""


#: Job kind to (name, what a job of that kind works on).
_TASKS = {
    "library_scan": ("Library scan", "the whole library"),
    "duplicate_analysis": ("Check for duplicates", "the whole library"),
    "policy_simulation": ("Policy simulation", "the whole library"),
    "move_planning": ("Plan moves", "the previewed tracks"),
    "metadata_lookup": ("Metadata lookup", "the chosen tracks"),
    "recording_review": ("Recording review", "candidate pairs"),
    "audio_measurement": ("Measure audio", "tracks that need it"),
    "accept_keepers": ("Accept suggested keepers", "the previewed duplicate groups"),
    "peak_envelope": ("Waveform", "one file"),
    "synthetic_noop": ("Test job", "no files"),
}


def library_root(session: Session) -> str:
    library = resolve_library(session)
    return library.root_path if library is not None else "/music"


def shown_error(session: Session, error: str | None) -> str | None:
    """A stored error as the API may return it: no secrets, no paths outside the library."""
    return public_error(error, library_root(session)) if error else None


def describe_failure(
    *,
    job_id: object,
    kind: str,
    error: str | None,
    failed_at: datetime | None,
    stage: str | None,
    current: int | None,
    total: int | None,
    path: str | None = None,
    mode: str | None = None,
    files_read: int | None = None,
    what: str | None = None,
) -> dict[str, Any]:
    """What the owner is shown, and copies, for a failed job.

    ``error`` must already have been through :func:`public_error`.
    """
    name, working_on = _TASKS.get(kind, (kind, "not recorded"))
    if what == "tagged":
        working_on = "tracks that have a BPM or key, compared with your tags"
    working_on = path or (f"{working_on} ({mode} run)" if mode else working_on)
    reached = stage
    # An analysis's stage line carries its own counts.
    if reached and total and current is not None and kind != "duplicate_analysis":
        reached = f"{reached} ({current:,} of {total:,})"
    if not reached and files_read:
        reached = f"{files_read:,} files read"
    message = error or "No error message was recorded."
    when = failed_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC") if failed_at else None
    lines = (
        "TrackLedger job failed",
        f"Task: {name} ({kind})",
        f"Working on: {working_on}",
        f"Reached: {reached or 'nothing; it failed before reporting any progress'}",
        f"Error: {message}",
        f"Failed at: {when or 'not recorded'}",
        f"Job ID: {job_id}",
        f"TrackLedger version: {__version__}",
    )
    return {
        "working_on": working_on,
        "reached": reached,
        "error": message,
        "text": "\n".join(lines),
    }


@router.get("/job-activity")
def activity(
    session: SessionDep,
    _owner: OwnerDep,
    pane: Literal["running", "history", "queued"],
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 25,
    task: str = "",
    mode: str = "",
    state: str = "",
    coverage: bool | None = None,
    since: date | None = None,
    sort: Literal[
        "kind", "mode", "state", "coverage", "started_at", "finished_at", "duration"
    ] = "started_at",
    descending: bool = True,
) -> dict[str, Any]:
    conditions = [
        {
            "running": "state in ('running','cancel_requested') and started_at is not null",
            "history": "state in ('succeeded','failed','cancelled') and finished_at is not null",
            "queued": "state='queued'",
        }[pane]
    ]
    params: dict[str, Any] = {"size": size, "offset": (page - 1) * size}
    for key, value in (("kind", task), ("mode", mode), ("state", state), ("coverage", coverage)):
        if value is not None and value != "":
            conditions.append(f"{key} = :{key}")
            params[key] = value
    if since:
        conditions.append("finished_at >= :since")
        params["since"] = since
    source = f" FROM ({_ROWS}) rows WHERE " + " AND ".join(conditions)
    order: str = "coalesce(finished_at,now()) - started_at" if sort == "duration" else sort
    order += " DESC" if descending else " ASC"
    total = session.scalar(text("SELECT count(*)" + source), params)
    rows = session.execute(
        text(
            "SELECT *" + source + f" ORDER BY {order} NULLS LAST,job_id LIMIT :size OFFSET :offset"
        ),
        params,
    )
    root = library_root(session)
    jobs = []
    for row in rows.mappings():
        job = dict(row)
        files_read = job.pop("files_seen")
        what = job.pop("what")
        if job["error"]:
            job["error"] = public_error(job["error"], root)
        job["failure"] = None
        if job["state"] == "failed":
            subject = job["subject"] or {}
            job["failure"] = describe_failure(
                job_id=job["job_id"],
                kind=job["kind"],
                error=job["error"],
                failed_at=job["finished_at"],
                stage=job["progress_stage"],
                current=job["progress_current"],
                total=job["progress_total"],
                path=subject.get("path"),
                mode=job["mode"],
                files_read=files_read,
                what=what,
            )
            job["result"] = f"Failed: {job['failure']['error']}"
        jobs.append(job)
    return {"total": total, "jobs": jobs}
