"""Paged job activity, including historical scans without a queue row."""

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from sqlalchemy import text

from trackledger.api.deps import OwnerDep, SessionDep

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
                when j.kind='policy_simulation' then format('%s proposals · %s conflicts',
                event.detail->>'proposals_current',event.detail->>'conflicts')
                when j.kind='recording_review' then format('Checked %s pairs', event.detail->>'checked')
                when j.kind='peak_envelope' and event.detail->>'status'='superseded' then 'Superseded'
                when p.status='ok' or (j.kind='peak_envelope' and event.detail->>'status'='ok') then 'Waveform recorded'
                when event.detail ? 'steps_completed' then format('%s steps completed',event.detail->>'steps_completed') end AS result,
           case when j.kind='peak_envelope' then jsonb_build_object(
              'file_id',j.payload->>'file_id','revision_id',j.payload->>'revision_id',
              'path',coalesce(j.payload->>'relative_path',f.relative_path),
              'current_path',j.payload->>'relative_path' is null) end AS subject,
           j.id is not null AS controllable
    FROM job j
    FULL JOIN (SELECT DISTINCT ON (coalesce(job_id,id)) * FROM scan_run
               ORDER BY coalesce(job_id,id), started_at DESC,id DESC) s ON s.job_id=j.id
    LEFT JOIN (SELECT DISTINCT ON (job_id) * FROM analysis_run
               ORDER BY job_id,started_at DESC,id DESC) a ON a.job_id=j.id
    LEFT JOIN job_event event ON event.job_id=j.id AND event.event='succeeded'
    LEFT JOIN file_peaks p ON p.job_id=j.id
    LEFT JOIN file f ON j.kind='peak_envelope' AND f.id=cast(j.payload->>'file_id' as uuid)
"""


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
    return {"total": total, "jobs": [dict(row) for row in rows.mappings()]}
