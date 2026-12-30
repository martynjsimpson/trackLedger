"""The one stage each current proposal is at, worked out when read (ADR-0046).

The workspace counts and the ``stage`` filter of the proposal list, its groups
and the bulk preview all come from here.
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import and_, case, null, or_, select

from trackledger.persistence.planning import EvidenceClass
from trackledger.planning.conflicts import conflicted_ids, favour_hash_joins
from trackledger.planning.projection import judged, waiting_counts

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session
    from sqlalchemy.sql.selectable import CTE, Subquery

__all__ = ["Stage", "stage_ids", "stage_of"]


class Stage(StrEnum):
    READY_TO_APPROVE = "ready_to_approve"
    NEEDS_CHOICE = "needs_choice"
    APPROVED_READY = "approved_ready"
    HELD_UP = "held_up"
    #: A measured value that is approved one at a time (ADR-0106).
    TO_CHECK = "to_check"


def stage_of(source: CTE, waits: Subquery) -> Any:
    """The stage of a ``judged`` row outer-joined to its ``waiting_counts``.

    NULL for a rejected proposal. The order of the branches matters.
    """
    return case(
        (source.c.rejected, null()),
        (source.c.code.is_not(None), Stage.HELD_UP.value),
        (
            and_(source.c.approved, or_(source.c.conflicting, waits.c.count.is_not(None))),
            Stage.HELD_UP.value,
        ),
        (source.c.approved, Stage.APPROVED_READY.value),
        (source.c.conflicting, Stage.NEEDS_CHOICE.value),
        (source.c.evidence_class == EvidenceClass.MEASURED_CHECK.value, Stage.TO_CHECK.value),
        else_=Stage.READY_TO_APPROVE.value,
    )


def stage_ids(session: Session, library_id: UUID, stage: Stage) -> list[UUID]:
    """Every current proposal at ``stage``."""
    favour_hash_joins(session)
    source = judged(library_id, conflicted_ids(session, library_id))
    waits = waiting_counts(session, library_id, source)
    return list(
        session.scalars(
            select(source.c.action_id)
            .outerjoin(waits, waits.c.action_id == source.c.action_id)
            .where(stage_of(source, waits) == stage.value)
        )
    )
