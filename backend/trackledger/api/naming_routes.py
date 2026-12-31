"""The naming template and the preview of where it would put every track.

Nothing here opens a file, and nothing renames or moves one.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from typing import Annotated, Any, Final, Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trackledger.api.admission import admission_lock, busy_operations, pending_job
from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.api.planning_routes import current_library
from trackledger.jobs import queue
from trackledger.logging import get_logger
from trackledger.persistence.catalogue import Library
from trackledger.persistence.models import JobKind
from trackledger.persistence.planning import (
    PathPreview,
    PathPreviewClash,
    PathPreviewItem,
    PathStatus,
    PolicyKind,
)
from trackledger.planning import moves, naming, previews
from trackledger.planning.conflicts import favour_hash_joins
from trackledger.planning.policies import TemplateChangedError, current_policies, save_template
from trackledger.planning.rules import default_template, template_rules

__all__ = ["naming_router"]

_logger = get_logger(__name__)

naming_router = APIRouter(tags=["naming"])

_Page = Annotated[int, Query(ge=1)]


class TemplateRequest(BaseModel):
    """The template is checked by the route, so that its problems are reported by field."""

    model_config = ConfigDict(extra="forbid")

    template: dict[str, Any]


class SaveRequest(TemplateRequest):
    expected_version: int


def _checked(
    library: Library, raw: dict[str, Any]
) -> tuple[dict[str, Any] | None, naming.Template | None, list[naming.Problem]]:
    rules, problems = template_rules(raw)
    if rules is None:
        return None, None, problems
    try:
        return rules, naming.Template(rules, previews.reserved_places(library)), []
    except naming.TemplateError as exc:
        return None, None, exc.problems


def _refused(
    request: Request, status_code: int, code: str, message: str, **extra: Any
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "message": message,
            **extra,
            "correlation_id": getattr(request.state, "correlation_id", None),
        },
    )


def _invalid(request: Request, problems: list[naming.Problem]) -> JSONResponse:
    return _refused(
        request,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "invalid_template",
        "This template has problems to fix first.",
        problems=[asdict(problem) for problem in problems],
    )


def _template_body(session: Session, library: Library) -> dict[str, Any]:
    saved = current_policies(session, library.id).get(PolicyKind.PATH_NAMING)
    # Version 1 keeps files where they are; the editor then starts from a default.
    template = saved if saved is not None and saved.rules.get("mode") == "template" else None
    return {
        "version": saved.version if saved is not None else 0,
        "saved_at": template.created_at.isoformat() if template is not None else None,
        "template": template.rules if template is not None else default_template(),
        "folder_presets": [
            {"key": key, "label": label, "pattern": pattern}
            for key, (label, pattern) in naming.FOLDER_PRESETS.items()
        ],
        "filename_presets": [
            {"key": key, "label": label, "pattern": pattern}
            for key, (label, pattern) in naming.FILENAME_PRESETS.items()
        ],
        "fields": [
            {"name": name, "label": label, "needs_brackets": needs}
            for name, (label, needs) in naming.FIELDS.items()
        ],
        "reserved_places": previews.reserved_places(library),
    }


@naming_router.get("/naming/template")
def get_template(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    return _template_body(session, current_library(session))


@naming_router.post("/naming/check")
def check_template(body: TemplateRequest, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """What a template would do to some sample tags. Saves nothing."""
    _rules, template, problems = _checked(current_library(session), body.template)
    examples = []
    if template is not None:
        for number, tags in enumerate(naming.EXAMPLES, start=1):
            current = f"Unsorted/track{number:02}.mp3"
            result = template.render(current, tags)
            examples.append(
                {
                    "tags": tags,
                    "current_path": current,
                    "projected_path": result.path,
                    "status": result.status,
                    "notes": result.notes(),
                }
            )
    return {
        "valid": template is not None,
        "problems": [asdict(problem) for problem in problems],
        "examples": examples,
    }


@naming_router.put("/naming/template", response_model=None)
def put_template(
    body: SaveRequest, request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    """Save a new version of the template. No approval changes (ADR-0049)."""
    library = current_library(session)
    rules, _template, problems = _checked(library, body.template)
    if rules is None:
        return _invalid(request, problems)
    try:
        saved = save_template(session, library.id, rules, body.expected_version)
    except TemplateChangedError:
        session.rollback()
        return _refused(
            request,
            status.HTTP_409_CONFLICT,
            "template_changed",
            "The saved template has changed since you opened it. Load it again.",
        )
    version = saved.version
    session.commit()
    _logger.info("naming_template_saved", version=version)
    return _template_body(session, library)


def _preview_body(session: Session, library: Library, preview: PathPreview) -> dict[str, Any]:
    counts, basis = preview.counts, preview.basis
    return {
        "id": str(preview.id),
        "created_at": preview.created_at.isoformat(),
        "template": preview.template,
        "saved_version": basis["saved_version"],
        "counts": {
            name: counts[name] for name in ("tracks", *(state.value for state in PathStatus))
        },
        "clash_groups": counts["clash_groups"],
        "other_files_staying": counts["other_files_staying"],
        "used": {
            name: basis[name]
            for name in (
                "state",
                "files_with_approved_changes",
                "set_aside",
                "approvals_not_counted",
            )
        },
        "changed_since": previews.changed_since(session, library, preview),
    }


@naming_router.post("/naming/previews", status_code=status.HTTP_201_CREATED, response_model=None)
def create_preview(
    body: TemplateRequest, request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    """Work out where every track would go under a template, saved or not."""
    library = current_library(session)
    rules, _template, problems = _checked(library, body.template)
    if rules is None:
        return _invalid(request, problems)
    try:
        preview = previews.create_preview(session, library, rules)
    except previews.PreviewRefusedError as refusal:
        session.rollback()
        return _refused(request, status.HTTP_409_CONFLICT, refusal.code, refusal.message)
    preview_id, counts = preview.id, preview.counts
    session.commit()
    _logger.info("path_preview_created", preview_id=str(preview_id), tracks=counts["tracks"])
    return _preview_body(session, library, preview)


@naming_router.get("/naming/previews/latest")
def latest_preview(session: SessionDep, _owner: OwnerDep) -> dict[str, Any] | None:
    library = current_library(session)
    preview = previews.latest_preview(session, library.id)
    return None if preview is None else _preview_body(session, library, preview)


def _preview(session: Session, preview_id: uuid.UUID) -> tuple[Library, PathPreview]:
    library = current_library(session)
    preview = session.get(PathPreview, preview_id)
    if preview is None or preview.library_id != library.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This preview has been replaced. Preview again.",
        )
    return library, preview


def _page_of(
    session: Session, model: Any, conditions: list[Any], page: int, page_size: int
) -> tuple[list[Any], dict[str, int]]:
    total = session.scalar(select(func.count()).select_from(model).where(*conditions)) or 0
    rows = session.scalars(
        select(model)
        .where(*conditions)
        .order_by(model.position)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    pages = (total + page_size - 1) // page_size
    return list(rows), {"total": total, "page": page, "page_size": page_size, "pages": pages}


@naming_router.get("/naming/previews/{preview_id}")
def get_preview(preview_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    return _preview_body(session, *_preview(session, preview_id))


@naming_router.get("/naming/previews/{preview_id}/files")
def preview_files(
    preview_id: uuid.UUID,
    session: SessionDep,
    _owner: OwnerDep,
    state: Annotated[PathStatus | None, Query(alias="status")] = None,
    planned: Literal["no"] | None = None,
    search: Annotated[str | None, Query(max_length=256)] = None,
    page: _Page = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    _library, preview = _preview(session, preview_id)
    conditions: list[Any] = [PathPreviewItem.preview_id == preview_id]
    if planned is not None:
        conditions.extend(moves.unplanned(preview))
    if state is not None:
        conditions.append(PathPreviewItem.status == state.value)
    if search:
        conditions.append(previews.search_condition(search))
    rows, paging = _page_of(session, PathPreviewItem, conditions, page, page_size)
    return {
        "files": [
            {
                "file_id": str(row.file_id),
                "current_path": row.current_path,
                "projected_path": row.projected_path,
                "status": row.status,
                "notes": row.notes,
            }
            for row in rows
        ],
        **paging,
    }


_LEFT_SHOWN: Final = 50


class PlanRequest(BaseModel):
    """What the owner was shown, so that planning acts on exactly that."""

    model_config = ConfigDict(extra="forbid")

    search: str = Field(default="", max_length=256)
    expected_count: int = Field(ge=0)
    expected_left: int = Field(ge=0)


def _plan_problems(session: Session, library: Library, preview: PathPreview) -> list[str]:
    """Why planning would be refused now, before anything is counted."""
    found = []
    if pending_job(session, library.id, JobKind.MOVE_PLANNING.value):
        found.append("already_planning")
    if busy_operations(session, library.id):
        found.append("library_busy")
    return found + moves.problems(session, library, preview)


@naming_router.get("/naming/previews/{preview_id}/plan")
def check_plan(
    preview_id: uuid.UUID,
    session: SessionDep,
    _owner: OwnerDep,
    search: Annotated[str, Query(max_length=256)] = "",
) -> dict[str, Any]:
    """What planning the matched tracks would do. Writes nothing."""
    library, preview = _preview(session, preview_id)
    favour_hash_joins(session)
    found = _plan_problems(session, library, preview)
    planned = moves.work_out(session, library.id, preview, search or None)
    if not planned.moves and not planned.ending:
        found.append("nothing_to_plan")
    return {
        "preview_id": str(preview.id),
        "search": search,
        "matched": planned.matched,
        "moves": len(planned.moves),
        "already_planned": planned.already_planned,
        "will_end": len(planned.ending),
        "approvals_ending": sum(ending.approved for ending in planned.ending),
        "left": {
            "total": len(planned.left),
            "reasons": planned.left_reasons(),
            "files": [
                {
                    "file_id": str(item.file_id),
                    "current_path": item.current_path,
                    "projected_path": item.projected_path,
                    "code": why.code,
                    "message": moves.LEFT_MEANING[why.code],
                    "in_the_way": why.in_the_way,
                }
                for item, why in planned.left[:_LEFT_SHOWN]
            ],
        },
        "problems": [{"code": code, "message": moves.REFUSAL_MEANING[code]} for code in found],
    }


@naming_router.post(
    "/naming/previews/{preview_id}/plan",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=None,
)
def start_planning(
    preview_id: uuid.UUID,
    body: PlanRequest,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    """Queue the planning of exactly the moves the owner was shown. Approves nothing."""
    library, preview = _preview(session, preview_id)
    favour_hash_joins(session)
    # Held until commit, so that two requests cannot both see no job waiting.
    admission_lock(session, library.id)
    found = _plan_problems(session, library, preview)
    if not found:
        planned = moves.work_out(session, library.id, preview, body.search or None)
        if (len(planned.moves), len(planned.left)) != (body.expected_count, body.expected_left):
            found = ["count_changed"]
        elif not planned.moves and not planned.ending:
            found = ["nothing_to_plan"]
    if found:
        session.rollback()
        return _refused(
            request, status.HTTP_409_CONFLICT, found[0], moves.REFUSAL_MEANING[found[0]]
        )
    job = queue.enqueue(
        session,
        kind=JobKind.MOVE_PLANNING.value,
        pool="analysis",
        payload={"library_id": str(library.id), "preview_id": str(preview.id), **body.model_dump()},
        max_attempts=1,
    )
    job_id = job.id
    session.commit()
    _logger.info("move_planning_enqueued", job_id=str(job_id), moves=body.expected_count)
    return {"job_id": str(job_id), "state": "queued"}


@naming_router.get("/naming/previews/{preview_id}/clashes")
def preview_clashes(
    preview_id: uuid.UUID,
    session: SessionDep,
    _owner: OwnerDep,
    kind: Literal["same_destination", "occupied", "folder_spelling", "file_and_folder", "swap"]
    | None = None,
    page: _Page = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict[str, Any]:
    _preview(session, preview_id)
    conditions: list[Any] = [PathPreviewClash.preview_id == preview_id]
    if kind is not None:
        conditions.append(PathPreviewClash.kind == kind)
    rows, paging = _page_of(session, PathPreviewClash, conditions, page, page_size)
    return {
        "clashes": [
            {
                "position": row.position,
                "kind": row.kind,
                "differs_by": row.differs_by,
                "place": row.place,
                "message": previews.CLASH_MEANING[row.kind],
                "member_count": row.member_count,
                "members": row.members,
            }
            for row in rows
        ],
        **paging,
    }
