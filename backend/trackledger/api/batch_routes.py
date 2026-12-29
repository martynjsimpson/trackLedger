"""The execution batch: readiness, assembly, review and confirmation.

The rules are in :mod:`trackledger.planning.batches`. A refusal answers 409 with
``{code, message, correlation_id, ...}``. Nothing here opens a file or queues a job.
"""

from __future__ import annotations

import uuid
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Final

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from trackledger.analysis.mount import identity_of
from trackledger.api.deps import OwnerDep, SessionDep, SettingsDep
from trackledger.api.planning_routes import competing_entries, current_library
from trackledger.logging import get_logger
from trackledger.persistence.catalogue import ScanRun, ScanStatus
from trackledger.persistence.planning import ActionType, Batch, BatchAction
from trackledger.planning import batches
from trackledger.planning.conflicts import CONFLICT_MEANING, ConflictKind, favour_hash_joins

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

__all__ = ["batch_router"]

_logger = get_logger(__name__)

batch_router = APIRouter(tags=["planning"])

_MAX_PAGE_SIZE: Final = 100
_CONFLICTS_SHOWN: Final = 20

_Page = Annotated[int, Query(ge=1)]
_PageSize = Annotated[int, Query(ge=1, le=_MAX_PAGE_SIZE)]


class ConfirmBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The hash of the batch the owner reviewed.
    manifest_hash: str = Field(pattern="^[0-9a-f]{64}$")


def _paged(page: int, page_size: int, total: int) -> dict[str, int]:
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if total else 0,
    }


def _batch(session: Session, batch_id: uuid.UUID) -> Batch:
    library = current_library(session)
    batch = session.scalar(
        select(Batch).where(Batch.id == batch_id, Batch.library_id == library.id)
    )
    if batch is None:
        raise _not_found()
    return batch


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such batch.")


def _batch_body(session: Session, batch: Batch) -> dict[str, Any]:
    mine = BatchAction.batch_id == batch.id
    kind = BatchAction.operation["type"].astext
    by_type: dict[str, int] = dict(
        session.execute(select(kind, func.count()).where(mine).group_by(kind).order_by(kind)).all()
    )
    files, dependencies = session.execute(
        select(
            func.count(func.distinct(BatchAction.operation[("target", "file_id")].astext)),
            func.coalesce(func.sum(func.jsonb_array_length(BatchAction.depends_on)), 0),
        ).where(mine)
    ).one()
    return {
        "id": str(batch.id),
        "state": batches.state_of(batch),
        "created_at": batch.created_at.isoformat(),
        "confirmed_at": batch.confirmed_at.isoformat() if batch.confirmed_at else None,
        "confirmed_by": batch.confirmed_by,
        "closed_at": batch.closed_at.isoformat() if batch.closed_at else None,
        "operation_count": batch.operation_count,
        "files_affected": files,
        "by_type": by_type,
        "dependency_count": int(dependencies),
        "manifest_hash": batch.manifest_hash,
    }


def _left_out(standing: list[batches.Standing]) -> dict[str, Any]:
    """Approvals neither ready nor in a conflict; conflicting ones are listed apart."""
    codes = [row.reason for row in standing if row.reason is not None and not row.conflicting]
    return {"total": len(codes), "reasons": batches.reason_counts(codes)}


def _conflicts_body(
    session: Session, library_id: uuid.UUID, standing: list[batches.Standing]
) -> dict[str, Any]:
    found = batches.approval_conflicts(session, library_id, standing)
    approved = {row.action_id for row in standing}
    action_ids = sorted({ident for _, _, sides in found for ident in sides})
    # Lookups of a few ids from here, where a nested loop is right.
    favour_hash_joins(session, on=False)
    items = []
    for kind, key, sides in found[:_CONFLICTS_SHOWN]:
        this = next(ident for ident in sides if ident in approved)
        items.append(
            {
                "kind": kind,
                "key": key,
                "message": CONFLICT_MEANING[ConflictKind(kind)],
                "competing": competing_entries(
                    session,
                    list(sides),
                    this,
                    {ident for ident, side in sides.items() if side != sides[this]},
                ),
            }
        )
    return {"total": len(found), "action_ids": [str(i) for i in action_ids], "items": items}


def _changes_body(
    session: Session, batch: Batch, drift: batches.Drift, page: int, page_size: int
) -> dict[str, Any]:
    last_scan = session.scalar(
        select(func.max(ScanRun.finished_at)).where(
            ScanRun.library_id == batch.library_id,
            ScanRun.status == ScanStatus.COMPLETED.value,
        )
    )
    start = (page - 1) * page_size
    return {
        "batch_id": str(batch.id),
        "still_matches": not drift.items,
        **_paged(page, page_size, len(drift.items)),
        "reasons": batches.reason_counts(item.code for item in drift.items),
        "approved_since": drift.approved_since,
        "last_scan_at": last_scan.isoformat() if last_scan else None,
        "items": [
            {
                "position": item.position,
                "action_id": str(item.action_id),
                "type": item.type,
                "target_path": item.target_path,
                "code": item.code,
                "message": batches.REASON_MEANING[item.code],
            }
            for item in drift.items[start : start + page_size]
        ],
    }


def _refused(
    request: Request,
    session: Session,
    refusal: batches.BatchRefusedError,
    library_id: uuid.UUID,
    batch_id: uuid.UUID | None = None,
) -> JSONResponse:
    extra: dict[str, Any] = {}
    if refusal.batch_id is not None:
        extra["batch_id"] = str(refusal.batch_id)
    if refusal.code == "unresolved_conflicts":
        extra["conflicts"] = _conflicts_body(session, library_id, refusal.standing)
    if refusal.code == "nothing_ready":
        extra["left_out"] = _left_out(refusal.standing)
    if refusal.drift is not None and batch_id is not None:
        batch = session.get_one(Batch, batch_id)
        extra["changes"] = _changes_body(session, batch, refusal.drift, 1, 50)
    session.rollback()
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "code": refusal.code,
            "message": refusal.message,
            "correlation_id": getattr(request.state, "correlation_id", None),
            **extra,
        },
    )


@batch_router.get("/batches/readiness")
def batch_readiness(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = current_library(session)
    standing = batches.standing(session, library.id)
    ready = [row for row in standing if row.reason is None]
    conflicts = _conflicts_body(session, library.id, standing)
    existing = batches.open_batch(session, library.id)
    return {
        "can_assemble": existing is None and not conflicts["action_ids"] and bool(ready),
        "ready": {
            "operations": len(ready),
            "files_affected": len({row.target_file_id for row in ready}),
            "by_type": dict(sorted(Counter(row.type for row in ready).items())),
        },
        "left_out": _left_out(standing),
        "conflicts": conflicts,
        "open_batch": None if existing is None else _batch_body(session, existing),
    }


@batch_router.post("/batches", status_code=status.HTTP_201_CREATED, response_model=None)
def assemble_batch(
    request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    try:
        batch = batches.assemble(session, library.id)
    except batches.BatchRefusedError as refusal:
        return _refused(request, session, refusal, library.id)
    result = _batch_body(session, batch)
    session.commit()
    _logger.info("batch_assembled", batch_id=result["id"], operations=result["operation_count"])
    return result


@batch_router.get("/batches/{batch_id}")
def get_batch(batch_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    return _batch_body(session, _batch(session, batch_id))


@batch_router.get("/batches/{batch_id}/operations")
def batch_operations(
    batch_id: uuid.UUID,
    session: SessionDep,
    _owner: OwnerDep,
    view: Annotated[str, Query(pattern="^(operations|files)$")] = "operations",
    type_: Annotated[ActionType | None, Query(alias="type")] = None,
    page: _Page = 1,
    page_size: _PageSize = 50,
) -> dict[str, Any]:
    batch = _batch(session, batch_id)
    scope = [BatchAction.batch_id == batch.id]
    kind = BatchAction.operation["type"].astext
    if type_ is not None:
        scope.append(kind == type_.value)
    path = BatchAction.operation[("target", "path")].astext
    offset = (page - 1) * page_size

    if view == "files":
        file_id = BatchAction.operation[("target", "file_id")].astext
        total = session.scalar(select(func.count(func.distinct(file_id))).where(*scope)) or 0
        found = session.execute(
            select(
                file_id.label("file_id"),
                func.min(path).label("path"),
                func.count().label("count"),
                func.array_agg(kind).label("types"),
            )
            .where(*scope)
            .group_by(file_id)
            .order_by(func.min(path), file_id)
            .offset(offset)
            .limit(page_size)
        )
        return {
            "view": view,
            "files": [
                {
                    "file_id": row.file_id,
                    "path": row.path,
                    "count": row.count,
                    "types": sorted(set(row.types)),
                }
                for row in found
            ],
            **_paged(page, page_size, total),
        }

    total = session.scalar(select(func.count()).select_from(BatchAction).where(*scope)) or 0
    rows = session.execute(
        select(
            BatchAction.position,
            BatchAction.action_id,
            BatchAction.depends_on,
            BatchAction.operation,
        )
        .where(*scope)
        .order_by(BatchAction.position)
        .offset(offset)
        .limit(page_size)
    ).all()
    wanted = sorted({position for row in rows for position in row.depends_on})
    before = {
        found.position: {
            "position": found.position,
            "type": found.operation["type"],
            "facet": found.operation["facet"],
            "target_path": found.operation["target"]["path"],
        }
        for found in session.execute(
            select(BatchAction.position, BatchAction.operation).where(
                BatchAction.batch_id == batch.id, BatchAction.position.in_(wanted)
            )
        )
    }
    return {
        "view": view,
        "operations": [
            {
                "position": row.position,
                "action_id": str(row.action_id),
                "type": row.operation["type"],
                "facet": row.operation["facet"],
                "target_file_id": row.operation["target"]["file_id"],
                "target_path": row.operation["target"]["path"],
                "counterpart_path": row.operation["counterpart"]["path"],
                "changes": row.operation["changes"],
                "runs_after": [before[position] for position in row.depends_on],
            }
            for row in rows
        ],
        **_paged(page, page_size, total),
    }


@batch_router.get("/batches/{batch_id}/changes", response_model=None)
def batch_changes(
    batch_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
    page: _Page = 1,
    page_size: _PageSize = 50,
) -> dict[str, Any] | JSONResponse:
    batch = _batch(session, batch_id)
    if batch.closed_at is not None:
        refusal = batches.BatchRefusedError("batch_closed")
        return _refused(request, session, refusal, batch.library_id)
    return _changes_body(session, batch, batches.changes(session, batch), page, page_size)


@batch_router.post("/batches/{batch_id}/confirm", response_model=None)
def confirm_batch(
    batch_id: uuid.UUID,
    body: ConfirmBatchRequest,
    request: Request,
    session: SessionDep,
    owner: OwnerDep,
    settings: SettingsDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    # An unknown identity passes, as it does for analysis.
    observed = identity_of(Path(settings.music_dir))
    if None not in (observed, library.mount_identity) and observed != library.mount_identity:
        refusal = batches.BatchRefusedError("library_mount_changed")
        return _refused(request, session, refusal, library.id)
    try:
        batch, made = batches.confirm(
            session, library.id, batch_id, body.manifest_hash, owner.username
        )
    except LookupError as exc:
        raise _not_found() from exc
    except batches.BatchRefusedError as refusal:
        return _refused(request, session, refusal, library.id, batch_id)
    favour_hash_joins(session, on=False)
    result = _batch_body(session, batch)
    session.commit()
    if made:
        _logger.info("batch_confirmed", batch_id=result["id"], operations=result["operation_count"])
    return result


@batch_router.post("/batches/{batch_id}/discard", response_model=None)
def discard_batch(
    batch_id: uuid.UUID, request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    try:
        batch, closed = batches.discard(session, library.id, batch_id)
    except LookupError as exc:
        raise _not_found() from exc
    except batches.BatchRefusedError as refusal:
        return _refused(request, session, refusal, library.id)
    result = _batch_body(session, batch)
    session.commit()
    if closed:
        _logger.info("batch_discarded", batch_id=result["id"], operations=result["operation_count"])
    return result


@batch_router.post("/batches/{batch_id}/withdraw", response_model=None)
def withdraw_batch(
    batch_id: uuid.UUID, request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    try:
        batch, closed = batches.withdraw(session, library.id, batch_id)
    except LookupError as exc:
        raise _not_found() from exc
    except batches.BatchRefusedError as refusal:
        return _refused(request, session, refusal, library.id)
    result = _batch_body(session, batch)
    session.commit()
    if closed:
        _logger.info("batch_withdrawn", batch_id=result["id"], operations=result["operation_count"])
    return result
