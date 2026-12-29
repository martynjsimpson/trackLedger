"""Approving, rejecting and withdrawing, one proposal or a previewed selection.

The rules are in :mod:`trackledger.planning.decisions`. A refused decision
answers 409 with ``{code, message, competing}``, and nothing here opens a file.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.api.planning_routes import competing_entries, current_library, decision_body
from trackledger.logging import get_logger
from trackledger.persistence.catalogue import File
from trackledger.persistence.planning import (
    Action,
    ActionBasis,
    ActionDecision,
    ActionDependency,
    ActionStatus,
    ActionType,
    DecisionPreview,
    DecisionPreviewItem,
    DecisionVerb,
    EvidenceClass,
    Verdict,
)
from trackledger.planning import decisions
from trackledger.planning.conflicts import favour_hash_joins
from trackledger.planning.stages import Stage

__all__ = ["decision_router"]

_logger = get_logger(__name__)

decision_router = APIRouter(tags=["planning"])


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Verdict
    note: str | None = Field(default=None, max_length=2000)
    #: The opposing undecided proposals to reject in the same step.
    reject_competing: list[uuid.UUID] | None = None

    @model_validator(mode="after")
    def _only_with_approval(self) -> DecisionRequest:
        if self.reject_competing is not None and self.verdict is not Verdict.APPROVED:
            raise ValueError("reject_competing is only for an approval.")
        return self


class PreviewRequest(BaseModel):
    """Unknown fields are refused: an ignored filter would widen the selection."""

    model_config = ConfigDict(extra="forbid")

    verb: DecisionVerb
    type: ActionType
    evidence_classes: list[EvidenceClass] = Field(min_length=1)
    decision: Verdict | None = None
    facet: str | None = Field(default=None, max_length=32)
    basis: ActionBasis | None = None
    file_id: uuid.UUID | None = None
    policy_id: uuid.UUID | None = None
    has_conflict: bool | None = None
    needs_revalidation: bool | None = None
    approval_ended: bool | None = None
    waiting: bool | None = None
    stage: Stage | None = None

    @model_validator(mode="after")
    def _decision_names_what_to_revoke(self) -> PreviewRequest:
        if (self.verb is DecisionVerb.REVOKE) != (self.decision is not None):
            raise ValueError("decision is required to revoke, and only then.")
        return self


class ConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_count: int = Field(ge=0)


def _refused(
    request: Request, session: Session, refusal: decisions.DecisionRefusedError, this: uuid.UUID
) -> JSONResponse:
    competing = competing_entries(session, refusal.competing, this, set(refusal.competing))
    session.rollback()
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "code": refusal.code,
            "message": refusal.message,
            "competing": competing,
            "correlation_id": getattr(request.state, "correlation_id", None),
        },
    )


def _not_found(exc: LookupError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@decision_router.post("/actions/{action_id}/decision", response_model=None)
def decide_action(
    action_id: uuid.UUID,
    body: DecisionRequest,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    try:
        decision, rejected = decisions.decide(
            session,
            library.id,
            action_id,
            body.verdict,
            note=body.note,
            reject_competing=body.reject_competing,
        )
    except LookupError as exc:
        raise _not_found(exc) from exc
    except decisions.DecisionRefusedError as refusal:
        return _refused(request, session, refusal, action_id)
    result = {
        **decision_body(decision),
        "action_id": str(action_id),
        "rejected_competing": [str(i) for i in rejected],
    }
    session.commit()
    _logger.info("proposal_decided", action_id=str(action_id), verdict=body.verdict.value)
    return result


@decision_router.post("/actions/{action_id}/decision/revoke", response_model=None)
def revoke_action_decision(
    action_id: uuid.UUID, request: Request, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    try:
        decision = decisions.revoke(session, library.id, action_id)
    except LookupError as exc:
        raise _not_found(exc) from exc
    except decisions.DecisionRefusedError as refusal:
        return _refused(request, session, refusal, action_id)
    result = {
        **decision_body(decision),
        "action_id": str(action_id),
        "revoked_at": decision.revoked_at.isoformat() if decision.revoked_at else None,
        "revoke_reason": decision.revoke_reason,
    }
    flagged = decisions.dependents_flagged(session, library.id, [action_id])
    result["dependents_flagged"] = {
        "count": len(flagged),
        "action_ids": [str(i) for i in flagged[:20]],
    }
    session.commit()
    _logger.info("proposal_decision_revoked", action_id=str(action_id))
    return result


# ---------------------------------------------------------------------------
# Previews
# ---------------------------------------------------------------------------


def _code_counts(session: Session, preview_id: uuid.UUID, column: Any) -> list[dict[str, Any]]:
    found: dict[str, int] = dict(
        session.execute(
            select(column, func.count())
            .where(DecisionPreviewItem.preview_id == preview_id, column.is_not(None))
            .group_by(column)
        ).all()
    )
    order = list(decisions.EXCEPTION_MEANING)
    return [
        {"code": code, "message": decisions.EXCEPTION_MEANING[code], "count": found[code]}
        for code in sorted(found, key=order.index)
    ]


def _preview_body(session: Session, preview: DecisionPreview) -> dict[str, Any]:
    favour_hash_joins(session)
    eligible = (
        DecisionPreviewItem.preview_id == preview.id,
        DecisionPreviewItem.exception_code.is_(None),
    )
    files, groups = session.execute(
        select(
            func.count(func.distinct(Action.target_file_id)),
            func.count(func.distinct(Action.evidence["group_keys"])),
        )
        .select_from(DecisionPreviewItem)
        .join(Action, Action.id == DecisionPreviewItem.action_id)
        .where(*eligible)
    ).one()

    notices = []
    if preview.verb == DecisionVerb.APPROVE.value:
        predecessor = aliased(Action)
        flagged = session.scalar(
            select(func.count(func.distinct(DecisionPreviewItem.action_id)))
            .join(ActionDependency, ActionDependency.successor_id == DecisionPreviewItem.action_id)
            .join(predecessor, predecessor.id == ActionDependency.predecessor_id)
            .outerjoin(
                ActionDecision,
                (ActionDecision.action_id == predecessor.id) & ActionDecision.revoked_at.is_(None),
            )
            .where(
                *eligible,
                predecessor.status == ActionStatus.PROPOSED.value,
                ActionDecision.id.is_(None),
            )
        )
        if flagged:
            notices.append(
                {
                    "code": "dependency_undecided",
                    "message": (
                        "Something is to be taken from these copies first, and you have not "
                        "decided about that yet."
                    ),
                    "count": flagged,
                }
            )
    return {
        "id": str(preview.id),
        "verb": preview.verb,
        "type": preview.action_type,
        "evidence_classes": preview.evidence_classes,
        "expires_at": preview.expires_at.isoformat(),
        "matched": preview.matched,
        "eligible": preview.eligible,
        "files_affected": files,
        "groups_affected": groups,
        "exceptions": _code_counts(session, preview.id, DecisionPreviewItem.exception_code),
        "notices": notices,
    }


def _result_body(
    session: Session, preview: DecisionPreview, *, flagged: int | None = None
) -> dict[str, Any]:
    """``flagged`` is counted at confirmation only; a bulk revoke re-read gives ``null``."""
    body = {
        "applied": preview.applied,
        "skipped": preview.skipped,
        "skips": _code_counts(session, preview.id, DecisionPreviewItem.skip_reason),
        "confirmed_at": preview.confirmed_at.isoformat() if preview.confirmed_at else None,
    }
    if preview.verb == DecisionVerb.REVOKE.value:
        body["dependents_flagged"] = flagged
    return body


def _preview(session: Session, preview_id: uuid.UUID) -> DecisionPreview:
    preview = session.get(DecisionPreview, preview_id)
    if preview is None or preview.library_id != current_library(session).id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such preview.")
    return preview


@decision_router.post("/actions/decisions/previews", status_code=status.HTTP_201_CREATED)
def create_preview(body: PreviewRequest, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = current_library(session)
    preview = decisions.create_preview(
        session,
        library.id,
        verb=body.verb,
        action_type=body.type.value,
        evidence_classes=[e.value for e in body.evidence_classes],
        decision=body.decision,
        facet=body.facet,
        basis=body.basis.value if body.basis else None,
        file_id=body.file_id,
        policy_id=body.policy_id,
        has_conflict=body.has_conflict,
        needs_revalidation=body.needs_revalidation,
        approval_ended=body.approval_ended,
        waiting=body.waiting,
        stage=body.stage,
    )
    result = _preview_body(session, preview)
    session.commit()
    _logger.info(
        "decision_preview_created",
        preview_id=result["id"],
        matched=result["matched"],
        eligible=result["eligible"],
    )
    return result


@decision_router.get("/actions/decisions/previews/{preview_id}")
def get_preview(preview_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    preview = _preview(session, preview_id)
    result = None
    if preview.confirmed_at is not None:
        state, result = "confirmed", _result_body(session, preview)
    elif preview.expires_at <= session.execute(select(func.clock_timestamp())).scalar_one():
        state = "expired"
    else:
        state = "open"
    return {**_preview_body(session, preview), "state": state, "result": result}


@decision_router.get("/actions/decisions/previews/{preview_id}/items")
def preview_items(
    preview_id: uuid.UUID,
    session: SessionDep,
    _owner: OwnerDep,
    view: Annotated[str, Query(pattern="^(items|groups|files)$")] = "items",
    section: Annotated[str, Query(pattern="^(eligible|exceptions|skipped)$")] = "eligible",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    favour_hash_joins(session)
    preview = _preview(session, preview_id)
    item = DecisionPreviewItem
    code = item.skip_reason if section == "skipped" else item.exception_code
    where = (
        item.preview_id == preview.id,
        code.is_(None) if section == "eligible" else code.is_not(None),
    )
    target, counterpart = aliased(File), aliased(File)

    def joined(*columns: Any) -> Any:
        return (
            select(*columns)
            .select_from(item)
            .join(Action, Action.id == item.action_id)
            .join(target, target.id == Action.target_file_id)
            .join(counterpart, counterpart.id == Action.counterpart_file_id)
            .where(*where)
        )

    group_keys = Action.evidence["group_keys"]
    if view == "items":
        statement = joined(
            item.action_id,
            target.relative_path.label("target_path"),
            counterpart.relative_path.label("counterpart_path"),
            Action.changes,
            code.label("code"),
        ).order_by(item.position)
    elif view == "files":
        statement = (
            joined(target.relative_path.label("path"), func.count().label("count"))
            .group_by(target.id, target.relative_path)
            .order_by(target.relative_path)
        )
    else:
        statement = (
            joined(
                group_keys.label("group_keys"),
                func.array_agg(target.relative_path).label("targets"),
                func.array_agg(counterpart.relative_path).label("counterparts"),
                func.count().label("count"),
            )
            # A proposal from an answer belongs to no group of copies.
            .where(Action.evidence.has_key("group_keys"))
            .group_by(group_keys)
            .order_by(func.min(item.position))
        )

    total = session.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))
    rows = session.execute(statement.offset((page - 1) * page_size).limit(page_size)).all()
    listed: list[dict[str, Any]]
    if view == "items":
        listed = [
            {
                "action_id": str(r.action_id),
                "target_path": r.target_path,
                "counterpart_path": r.counterpart_path,
                "changes": r.changes,
                "code": r.code,
                "message": decisions.EXCEPTION_MEANING.get(r.code) if r.code else None,
            }
            for r in rows
        ]
    elif view == "files":
        listed = [{"path": r.path, "count": r.count} for r in rows]
    else:
        listed = [
            {
                "group_keys": r.group_keys,
                "paths": sorted({*r.targets, *r.counterparts}),
                "count": r.count,
            }
            for r in rows
        ]
    total = total or 0
    return {
        "view": view,
        "section": section,
        view: listed,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if total else 0,
    }


@decision_router.post("/actions/decisions/previews/{preview_id}/confirm", response_model=None)
def confirm_preview(
    preview_id: uuid.UUID,
    body: ConfirmRequest,
    request: Request,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any] | JSONResponse:
    library = current_library(session)
    already = session.scalar(
        select(DecisionPreview.confirmed_at).where(DecisionPreview.id == preview_id)
    )
    try:
        preview = decisions.confirm_preview(session, library.id, preview_id, body.expected_count)
    except LookupError as exc:
        raise _not_found(exc) from exc
    except decisions.DecisionRefusedError as refusal:
        return _refused(request, session, refusal, preview_id)
    flagged = None
    if preview.verb == DecisionVerb.REVOKE.value and already is None:
        revoked = select(ActionDecision.action_id).where(
            ActionDecision.revoked_preview_id == preview.id
        )
        flagged = len(decisions.dependents_flagged(session, library.id, revoked))
    result = _result_body(session, preview, flagged=flagged)
    session.commit()
    _logger.info(
        "decision_preview_confirmed",
        preview_id=str(preview_id),
        applied=result["applied"],
        skipped=result["skipped"],
    )
    return result
