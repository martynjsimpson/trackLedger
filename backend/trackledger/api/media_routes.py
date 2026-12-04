"""Audio streaming: a catalogue file's bytes, by internal file ID (ADR-0024).

The byte-range contract is Starlette's ``FileResponse``, not ours: ``Accept-Ranges``,
206 with ``Content-Range``, 416, 400 for a malformed ``Range``, ``If-Range``,
64 KiB chunked reads and HEAD as headers-only are all implemented and tested
there. This module deliberately parses no ranges and does no byte arithmetic.

What it does own is everything ``FileResponse`` would otherwise leave to a
default, each of which is a defect if left:

* ``media_type`` comes from the detected container and codec, not the path;
* ``stat_result`` is the validated descriptor's, so ``Content-Length``
  describes a file that was actually checked;
* ``ETag`` is the revision's content SHA-256 (``FileResponse``'s default is an
  MD5 of mtime and size);
* no ``filename``, because that is the only thing that emits
  ``Content-Disposition``, and nothing here is a download;
* ``methods=["GET", "HEAD"]``, because FastAPI's ``get`` does not add HEAD and
  an undeclared HEAD is a 405.

The response holds a path, a stat and headers: no session, no ORM object. The
body streams after this handler returns, and under ADR-0006 a session that
outlived the handler would pin one of five pooled connections for the length
of a track. The session is therefore closed explicitly before returning rather
than left to the dependency's teardown, which runs after the body.

The one accepted race (ADR-0024): ``FileResponse`` re-opens by path once the
handler has returned. A file replaced in that window is served with the old
``Content-Length``; one deleted in it surfaces as a 500. The library mount is
read-only to every service, so only an external writer can cause either.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from starlette.responses import FileResponse

from trackledger.api.deps import OwnerDep, SessionDep, SettingsDep
from trackledger.logging import get_logger
from trackledger.media.resolution import MediaUnavailable, UnavailableReason, resolve_library_file

__all__ = ["media_router"]

_logger = get_logger(__name__)

media_router = APIRouter(tags=["media"])

#: Failures that are the stated reason's own, with a message that names no path.
_FAILURES: dict[str, tuple[int, str]] = {
    "not_found": (status.HTTP_404_NOT_FOUND, "No such file."),
    "not_audio": (status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "This file is not playable audio."),
    "unsupported_format": (
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        "This file's format is not one the catalogue can serve.",
    ),
    "file_missing": (status.HTTP_404_NOT_FOUND, "The file is missing from the library."),
    "file_quarantined": (
        status.HTTP_403_FORBIDDEN,
        "The file is quarantined and cannot be served.",
    ),
    "path_excluded": (status.HTTP_403_FORBIDDEN, "The file is in an excluded location."),
    "path_escaped": (status.HTTP_403_FORBIDDEN, "The file is not inside the library."),
    "symlink_refused": (status.HTTP_403_FORBIDDEN, "The file is a symbolic link and is refused."),
    "changed_on_disk": (
        status.HTTP_409_CONFLICT,
        "The file has changed on disk since the last scan. Rescan the library.",
    ),
    "no_revision": (status.HTTP_409_CONFLICT, "The file has no scanned revision to serve."),
    "revision_stale": (
        status.HTTP_409_CONFLICT,
        "The requested revision is no longer the file's current revision.",
    ),
}

#: ``private`` is what stops a shared cache retaining audio (criterion 8).
#: ``no-cache`` rather than ``no-store`` is a decision, not laxness: the browser
#: may keep the bytes but must revalidate against the ETag, and ``no-store``
#: would fight range requests and seeking. ``Vary: Cookie`` because the
#: response depends on the session.
_HEADERS = {
    "Cache-Control": "private, no-cache",
    "Vary": "Cookie",
    "X-Content-Type-Options": "nosniff",
}


def _refuse(reason: UnavailableReason | str) -> HTTPException:
    code, message = _FAILURES[reason]
    return HTTPException(status_code=code, detail={"message": message, "reason": reason})


@media_router.api_route(
    "/catalogue/files/{file_id}/audio", methods=["GET", "HEAD"], response_model=None
)
def stream_file(
    file_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    _owner: OwnerDep,
    revision: Annotated[uuid.UUID | None, Query(description="Expected current revision.")] = None,
) -> FileResponse:
    """Stream a catalogued file's bytes, with HTTP range support."""
    try:
        resolved = resolve_library_file(session, file_id=file_id, settings=settings)
    except MediaUnavailable as exc:
        _logger.info("media_refused", file_id=str(file_id), reason=exc.reason)
        raise _refuse(exc.reason) from None
    finally:
        # Release the connection now. The body streams after this returns.
        session.close()

    if revision is not None and revision != resolved.revision_id:
        _logger.info("media_refused", file_id=str(file_id), reason="revision_stale")
        raise _refuse("revision_stale")

    _logger.info(
        "media_serving",
        file_id=str(resolved.file_id),
        revision_id=str(resolved.revision_id),
        method=request.method,
        range=request.headers.get("range"),
    )
    return FileResponse(
        resolved.path,
        media_type=resolved.media_type,
        stat_result=resolved.stat_result,
        headers={**_HEADERS, "ETag": f'"{resolved.sha256}"'},
    )


@media_router.get("/catalogue/cached-peaks")
def cached_peaks(
    session: SessionDep,
    settings: SettingsDep,
    _owner: OwnerDep,
    revisions: Annotated[list[uuid.UUID], Query(min_length=1, max_length=50)],
) -> dict[str, Any]:
    """Read waveform previews for one visible candidate page without starting jobs."""
    from sqlalchemy import select

    from trackledger.media.peaks import (
        ALGORITHM,
        VERSION,
        configuration,
        ready_envelope,
        unavailable,
    )
    from trackledger.media.resolution import playable
    from trackledger.persistence.catalogue import File, FileRevision
    from trackledger.persistence.library import resolve_library
    from trackledger.persistence.models import FilePeaks, Job, JobState

    library = resolve_library(session)
    if library is None:
        return {}
    rows = session.execute(
        select(FilePeaks, File, FileRevision, Job.state)
        .join(File, File.id == FilePeaks.file_id)
        .join(FileRevision, FileRevision.id == File.current_revision_id)
        .outerjoin(Job, Job.id == FilePeaks.job_id)
        .where(
            File.library_id == library.id,
            FilePeaks.revision_id == FileRevision.id,
            FilePeaks.revision_id.in_(revisions),
            FilePeaks.algorithm == ALGORITHM,
            FilePeaks.algorithm_version == VERSION,
            FilePeaks.config_hash == configuration(settings),
        )
    )
    result = {}
    for row, file, revision, job_state in rows:
        if not playable(file, revision, library):
            continue
        key = str(revision.id)
        if row.status == "ok" and not row.truncated:
            result[key] = ready_envelope(row)
        elif row.status == "pending" and job_state and job_state not in JobState.terminal():
            result[key] = {"status": "pending", "retry_after_ms": 2000}
        elif row.status == "failed" and not row.detail.get("retryable"):
            if row.truncated and settings.peaks_max_decoded_seconds > (row.analysed_seconds or 0):
                continue
            result[key] = unavailable(row.detail.get("reason", "decode_failed"))
    return result


@media_router.get("/catalogue/files/{file_id}/peaks")
def peaks(
    file_id: uuid.UUID,
    session: SessionDep,
    settings: SettingsDep,
    _owner: OwnerDep,
    revision: uuid.UUID | None = None,
    poll: bool = False,
) -> dict[str, object]:
    from trackledger.media.peaks import request_peaks, unavailable

    try:
        source = resolve_library_file(session, file_id=file_id, settings=settings)
    except MediaUnavailable as exc:
        if exc.reason == "not_found":
            raise HTTPException(404, "No such file.") from exc
        return dict(file_id=str(file_id), revision_id=None, **unavailable(exc.reason))
    if revision and revision != source.revision_id:
        return dict(
            file_id=str(file_id), revision_id=str(revision), **unavailable("revision_stale")
        )
    result = request_peaks(session, settings, source, poll=poll)
    session.commit()
    return result
