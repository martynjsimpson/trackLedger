"""The naming template and the preview of where it would put every track.

Nothing here opens a file, and nothing renames or moves one.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from typing import Annotated, Any, Final, Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.api.planning_routes import current_library, scan_changes
from trackledger.logging import get_logger
from trackledger.persistence.analysis import (
    AnalysisRun,
    DeclinedValue,
    InheritanceSuggestion,
    PairDecision,
    ReviewDecision,
)
from trackledger.persistence.catalogue import Library
from trackledger.persistence.planning import (
    ActionDecision,
    PathPreview,
    PathPreviewClash,
    PathPreviewItem,
    PathStatus,
    PolicyKind,
    SimulationRun,
)
from trackledger.planning import naming, previews
from trackledger.planning.policies import TemplateChangedError, current_policies, save_template
from trackledger.planning.rules import default_template, template_rules

__all__ = ["naming_router"]

_logger = get_logger(__name__)

naming_router = APIRouter(tags=["naming"])

_CHANGES: Final = {
    "scan": "A scan has changed the library since.",
    "analysis": "Duplicates have been analysed again since.",
    "reviews": "You have made decisions about duplicates since.",
    "approvals": "You have made decisions about proposals since.",
    "simulation": "A simulation has run since.",
    "reserved_places": "The quarantine folder or the excluded folders have changed since.",
}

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


def _changed_since(
    session: Session, library: Library, preview: PathPreview
) -> list[dict[str, str]]:
    library_id, since = library.id, preview.created_at

    def any_row(*conditions: Any) -> bool:
        return bool(session.scalar(select(select(1).where(*conditions).exists())))

    changed = {
        "scan": any_row(*scan_changes(library_id, since)),
        "analysis": any_row(AnalysisRun.library_id == library_id, AnalysisRun.finished_at > since),
        "reviews": any_row(
            ReviewDecision.library_id == library_id,
            or_(ReviewDecision.decided_at > since, ReviewDecision.revoked_at > since),
        )
        or any_row(
            PairDecision.library_id == library_id,
            or_(PairDecision.decided_at > since, PairDecision.revoked_at > since),
        )
        or any_row(
            InheritanceSuggestion.library_id == library_id,
            InheritanceSuggestion.decided_at > since,
        )
        or any_row(
            DeclinedValue.library_id == library_id,
            or_(DeclinedValue.decided_at > since, DeclinedValue.revoked_at > since),
        ),
        "approvals": any_row(
            ActionDecision.library_id == library_id,
            or_(ActionDecision.decided_at > since, ActionDecision.revoked_at > since),
        ),
        "simulation": any_row(
            SimulationRun.library_id == library_id, SimulationRun.finished_at > since
        ),
        "reserved_places": preview.basis["reserved_places"] != previews.reserved_places(library),
    }
    return [{"code": code, "message": _CHANGES[code]} for code, now in changed.items() if now]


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
        "changed_since": _changed_since(session, library, preview),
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
    search: Annotated[str | None, Query(max_length=256)] = None,
    page: _Page = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    _preview(session, preview_id)
    conditions: list[Any] = [PathPreviewItem.preview_id == preview_id]
    if state is not None:
        conditions.append(PathPreviewItem.status == state.value)
    if search:
        conditions.append(
            or_(
                PathPreviewItem.current_path.icontains(search, autoescape=True),
                PathPreviewItem.projected_path.icontains(search, autoescape=True),
            )
        )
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


@naming_router.get("/naming/previews/{preview_id}/clashes")
def preview_clashes(
    preview_id: uuid.UUID,
    session: SessionDep,
    _owner: OwnerDep,
    kind: Literal["same_destination", "occupied", "folder_spelling", "file_and_folder"]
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
