"""Assembling, checking and confirming an execution batch (ADR-0041 to ADR-0045).

Nothing here opens a file or queues a job. Callers own the transaction, and each
write on an open batch takes the review lock first.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import uuid4

from sqlalchemy import Table, and_, delete, func, insert, select, update

from trackledger.analysis.review import lock_review
from trackledger.persistence.catalogue import File, FileRevision
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionDependency,
    ActionType,
    Batch,
    BatchAction,
)
from trackledger.planning.canonical import canonical_json
from trackledger.planning.conflicts import (
    conflict_members,
    conflicted_ids,
    favour_hash_joins,
    is_one_of,
)
from trackledger.planning.projection import judged, waiting_counts
from trackledger.planning.validity import BLOCKED_MEANING, Blocked

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from uuid import UUID

    from sqlalchemy.orm import Session

__all__ = [
    "APPROVAL_ENDED",
    "REASON_MEANING",
    "REFUSAL_MEANING",
    "WAITING",
    "BatchRefusedError",
    "Changed",
    "Drift",
    "Standing",
    "approval_conflicts",
    "assemble",
    "changes",
    "confirm",
    "discard",
    "open_batch",
    "prune_discarded",
    "reason_counts",
    "standing",
    "state_of",
    "withdraw",
]

APPROVAL_ENDED: Final = "approval_ended"
WAITING: Final = "waiting"

#: Why an approval is not ready, or a frozen operation no longer holds. In
#: precedence order.
REASON_MEANING: Final[dict[str, str]] = {
    APPROVAL_ENDED: "This approval was withdrawn or ended after the batch was put together.",
    **{code.value: message for code, message in BLOCKED_MEANING.items()},
    WAITING: "Another change has to go first, and that one is not settled.",
}

REFUSAL_MEANING: Final[dict[str, str]] = {
    "library_mount_changed": (
        "The music folder is not the one that was scanned. Restore it, or run a full scan."
    ),
    "batch_open": (
        "A batch is already open. Discard or withdraw it before putting together another."
    ),
    "unresolved_conflicts": ("Some proposals you approved contradict others. Settle these first."),
    "nothing_ready": "Nothing you have approved is ready for a batch.",
    "batch_closed": "This batch is closed.",
    "manifest_mismatch": "This is not the batch you reviewed. Load it again.",
    "manifest_damaged": (
        "The stored batch no longer matches its own record. Close it and put together a new one."
    ),
    "batch_changed": "Some of this batch no longer holds. Discard it and put together a new one.",
    "not_draft": "This batch is confirmed. Withdraw it instead.",
    "not_confirmed": "This batch has not been confirmed. Discard it instead.",
}

_MANIFEST_FORMAT: Final = 1

_BATCH: Final = cast("Table", Batch.__table__)
_BATCH_ACTION: Final = cast("Table", BatchAction.__table__)

#: Edits come before the removals that depend on them, and both before moves.
_PHASE: Final[dict[str, int]] = {
    ActionType.SET_TAG_FIELDS.value: 0,
    ActionType.SET_ARTWORK.value: 0,
    ActionType.QUARANTINE_FILE.value: 1,
    ActionType.MOVE_FILE.value: 2,
}


@dataclass(frozen=True, slots=True)
class Standing:
    """One approved current proposal, and what stands between it and a batch."""

    action_id: UUID
    type: str
    target_file_id: UUID
    decision_id: UUID
    code: str | None
    conflicting: bool
    waiting: bool

    @property
    def reason(self) -> str | None:
        """``None`` when ready."""
        if self.code is not None:
            return self.code
        if self.conflicting:
            return Blocked.CONFLICTING.value
        return WAITING if self.waiting else None


@dataclass(frozen=True, slots=True)
class Changed:
    position: int
    action_id: UUID
    type: str
    target_path: str
    code: str


@dataclass(frozen=True, slots=True)
class Drift:
    """How a frozen batch differs from what holds now."""

    items: list[Changed]
    approved_since: int


class BatchRefusedError(Exception):
    """Nothing was written."""

    def __init__(
        self,
        code: str,
        *,
        batch_id: UUID | None = None,
        standing: Sequence[Standing] = (),
        drift: Drift | None = None,
    ) -> None:
        super().__init__(REFUSAL_MEANING[code])
        self.code = code
        self.message = REFUSAL_MEANING[code]
        self.batch_id = batch_id
        self.standing = list(standing)
        self.drift = drift


def state_of(batch: Batch) -> str:
    if batch.closed_at is None:
        return "draft" if batch.confirmed_at is None else "confirmed"
    return "discarded" if batch.confirmed_at is None else "withdrawn"


def open_batch(session: Session, library_id: UUID) -> Batch | None:
    return session.scalar(
        select(Batch).where(Batch.library_id == library_id, Batch.closed_at.is_(None))
    )


def standing(session: Session, library_id: UUID) -> list[Standing]:
    """Every approved current proposal in the library."""
    favour_hash_joins(session)
    source = judged(library_id, conflicted_ids(session, library_id))
    waits = waiting_counts(session, library_id, source)
    rows = session.execute(
        select(
            source.c.action_id,
            source.c.type,
            source.c.target_file_id,
            ActionDecision.id.label("decision_id"),
            source.c.code,
            source.c.conflicting,
            waits.c.count.is_not(None).label("waiting"),
        )
        .join(
            ActionDecision,
            and_(
                ActionDecision.action_id == source.c.action_id,
                ActionDecision.revoked_at.is_(None),
            ),
        )
        .outerjoin(waits, waits.c.action_id == source.c.action_id)
        .where(source.c.approved)
    )
    return [Standing(*row) for row in rows]


def approval_conflicts(
    session: Session, library_id: UUID, approved: Iterable[Standing]
) -> list[tuple[str, str, dict[UUID, str]]]:
    """``(kind, key, {action_id: side})`` for each conflict an approval is in.

    The members include proposals nobody has approved.
    """
    wanted = {row.action_id for row in approved if row.conflicting}
    if not wanted:
        return []
    favour_hash_joins(session)
    members = conflict_members(library_id)
    rows = session.execute(
        select(members.c.kind, members.c.key, members.c.action_id, members.c.side).order_by(
            members.c.kind, members.c.key, members.c.action_id
        )
    )
    found: dict[tuple[str, str], dict[UUID, str]] = {}
    for kind, key, action_id, side in rows:
        found.setdefault((kind, key), {})[action_id] = side
    return [(kind, key, sides) for (kind, key), sides in found.items() if wanted & sides.keys()]


def _manifest_hash(
    batch_id: UUID, library_id: UUID, rows: Iterable[tuple[int, UUID, UUID, list[Any], Any]]
) -> str:
    """The one hash, for freezing and for checking the stored rows (ADR-0042).

    ``rows`` are ``(position, action_id, decision_id, depends_on, operation)`` in
    position order.
    """
    header = {
        "format": _MANIFEST_FORMAT,
        "batch_id": str(batch_id),
        "library_id": str(library_id),
    }
    digest = hashlib.sha256(canonical_json(header).encode("utf-8"))
    for position, action_id, decision_id, depends_on, operation in rows:
        piece = [position, str(action_id), str(decision_id), depends_on, operation]
        digest.update(b"\n")
        digest.update(canonical_json(piece).encode("utf-8"))
    return digest.hexdigest()


def _stored_hash(session: Session, batch: Batch) -> str:
    rows = session.execute(
        select(
            BatchAction.position,
            BatchAction.action_id,
            BatchAction.decision_id,
            BatchAction.depends_on,
            BatchAction.operation,
        )
        .where(BatchAction.batch_id == batch.id)
        .order_by(BatchAction.position)
        .execution_options(yield_per=5000)
    )
    return _manifest_hash(batch.id, batch.library_id, (tuple(row) for row in rows))


def _depths(session: Session, moves: list[UUID]) -> dict[UUID, int]:
    """How many moves must come before each move, along its longest chain."""
    after: dict[UUID, list[UUID]] = {}
    left: Counter[UUID] = Counter()
    for successor, predecessor in session.execute(
        select(ActionDependency.successor_id, ActionDependency.predecessor_id).where(
            is_one_of(ActionDependency.successor_id, moves),
            is_one_of(ActionDependency.predecessor_id, moves),
        )
    ):
        after.setdefault(predecessor, []).append(successor)
        left[successor] += 1
    depth = dict.fromkeys((move for move in moves if not left[move]), 0)
    queue = list(depth)
    for ident in queue:
        for successor in after.get(ident, ()):
            left[successor] -= 1
            if not left[successor]:
                # The last predecessor taken off the queue is the deepest.
                depth[successor] = depth[ident] + 1
                queue.append(successor)
    if len(depth) != len(moves):
        raise RuntimeError("Some moves wait for each other; nothing was written.")
    return depth


def _operations(session: Session, ids: list[UUID]) -> list[tuple[UUID, dict[str, Any]]]:
    """``(action_id, operation)`` for ``ids``, in the order to be carried out."""
    target, counterpart = File.__table__.alias("target"), File.__table__.alias("counterpart")
    target_revision = FileRevision.__table__.alias("target_revision")
    counterpart_revision = FileRevision.__table__.alias("counterpart_revision")
    rows = session.execute(
        select(
            Action.id,
            Action.action_key,
            Action.type,
            Action.schema_version,
            Action.facet,
            Action.parameters,
            Action.changes,
            Action.target_file_id,
            target.c.relative_path.label("target_path"),
            Action.target_revision_id,
            target_revision.c.sha256.label("target_sha256"),
            target_revision.c.size_bytes.label("target_size"),
            Action.counterpart_file_id,
            counterpart.c.relative_path.label("counterpart_path"),
            Action.counterpart_revision_id,
            counterpart_revision.c.sha256.label("counterpart_sha256"),
            counterpart_revision.c.size_bytes.label("counterpart_size"),
        )
        .join(target, target.c.id == Action.target_file_id)
        .join(target_revision, target_revision.c.id == Action.target_revision_id)
        .join(counterpart, counterpart.c.id == Action.counterpart_file_id)
        .join(counterpart_revision, counterpart_revision.c.id == Action.counterpart_revision_id)
        .where(is_one_of(Action.id, ids))
    ).all()
    depth = _depths(session, [r.id for r in rows if r.type == ActionType.MOVE_FILE.value])
    ordered = sorted(
        rows, key=lambda r: (_PHASE[r.type], depth.get(r.id, 0), r.target_path, r.facet, r.id)
    )
    return [
        (
            r.id,
            {
                "action_key": r.action_key,
                "type": r.type,
                "schema_version": r.schema_version,
                "facet": r.facet,
                "parameters": r.parameters,
                "changes": r.changes,
                "target": {
                    "file_id": str(r.target_file_id),
                    "path": r.target_path,
                    "revision_id": str(r.target_revision_id),
                    "sha256": r.target_sha256,
                    "size_bytes": r.target_size,
                },
                "counterpart": {
                    "file_id": str(r.counterpart_file_id),
                    "path": r.counterpart_path,
                    "revision_id": str(r.counterpart_revision_id),
                    "sha256": r.counterpart_sha256,
                    "size_bytes": r.counterpart_size,
                },
            },
        )
        for r in ordered
    ]


def _dependencies(session: Session, positions: dict[UUID, int]) -> dict[UUID, list[int]]:
    """``{successor: sorted predecessor positions}`` where both ends are members."""
    ids = list(positions)
    pairs = session.execute(
        select(ActionDependency.successor_id, ActionDependency.predecessor_id).where(
            is_one_of(ActionDependency.successor_id, ids),
            is_one_of(ActionDependency.predecessor_id, ids),
        )
    )
    found: dict[UUID, list[int]] = {}
    for successor, predecessor in pairs:
        if positions[predecessor] >= positions[successor]:
            raise RuntimeError(
                f"Operation {predecessor} must come before {successor} and does not."
            )
        found.setdefault(successor, []).append(positions[predecessor])
    return {ident: sorted(before) for ident, before in found.items()}


def assemble(session: Session, library_id: UUID) -> Batch:
    """Freeze everything approved and ready into a new draft.

    Raises:
        BatchRefusedError: ``batch_open``, ``unresolved_conflicts`` or ``nothing_ready``.
    """
    lock_review(session, library_id)
    existing = open_batch(session, library_id)
    if existing is not None:
        raise BatchRefusedError("batch_open", batch_id=existing.id)
    approved = standing(session, library_id)
    if any(row.conflicting for row in approved):
        raise BatchRefusedError("unresolved_conflicts", standing=approved)
    decisions = {row.action_id: row.decision_id for row in approved if row.reason is None}
    if not decisions:
        raise BatchRefusedError("nothing_ready", standing=approved)

    operations = _operations(session, list(decisions))
    positions = {ident: position for position, (ident, _) in enumerate(operations, start=1)}
    before = _dependencies(session, positions)
    batch_id = uuid4()
    frozen = [
        (position, ident, decisions[ident], before.get(ident, []), operation)
        for position, (ident, operation) in enumerate(operations, start=1)
    ]
    manifest_hash = _manifest_hash(batch_id, library_id, frozen)
    # Core, naming exactly the columns the API role may insert (ADR-0045).
    session.execute(
        insert(_BATCH).values(
            id=batch_id,
            library_id=library_id,
            operation_count=len(frozen),
            manifest_hash=manifest_hash,
        )
    )
    columns = ("position", "action_id", "decision_id", "depends_on", "operation")
    session.execute(
        insert(_BATCH_ACTION),
        [{"batch_id": batch_id, **dict(zip(columns, row, strict=True))} for row in frozen],
    )
    return session.get_one(Batch, batch_id)


def changes(session: Session, batch: Batch) -> Drift:
    """Which operations no longer hold, worked out now and stored nowhere (ADR-0043)."""
    now = {row.action_id: row for row in standing(session, batch.library_id)}
    members = session.execute(
        select(
            BatchAction.position,
            BatchAction.action_id,
            BatchAction.decision_id,
            BatchAction.operation["type"].astext.label("type"),
            BatchAction.operation[("target", "path")].astext.label("target_path"),
        )
        .where(BatchAction.batch_id == batch.id)
        .order_by(BatchAction.position)
    ).all()
    items = []
    for member in members:
        current = now.pop(member.action_id, None)
        if current is None or current.decision_id != member.decision_id:
            code: str | None = APPROVAL_ENDED
        else:
            code = current.reason
        if code is not None:
            items.append(
                Changed(member.position, member.action_id, member.type, member.target_path, code)
            )
    return Drift(items, sum(row.reason is None for row in now.values()))


def reason_counts(codes: Iterable[str]) -> list[dict[str, Any]]:
    """``[{code, message, count}]`` in precedence order."""
    found = Counter(codes)
    return [
        {"code": code, "message": message, "count": found[code]}
        for code, message in REASON_MEANING.items()
        if found[code]
    ]


def _locked(session: Session, library_id: UUID, batch_id: UUID) -> Batch:
    lock_review(session, library_id)
    batch = session.scalar(
        select(Batch)
        .where(Batch.id == batch_id, Batch.library_id == library_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if batch is None:
        raise LookupError("No such batch.")
    return batch


def _stamp(session: Session, batch: Batch, **values: Any) -> Batch:
    session.execute(update(_BATCH).where(Batch.id == batch.id).values(**values))
    session.refresh(batch)
    return batch


def confirm(
    session: Session, library_id: UUID, batch_id: UUID, manifest_hash: str, username: str
) -> tuple[Batch, bool]:
    """Record the owner's confirmation. Returns the batch and whether this call made it.

    Only an owner's request may call this (ADR-0045), and it starts nothing.

    Raises:
        LookupError: No such batch.
        BatchRefusedError: ``batch_closed``, ``manifest_mismatch``,
            ``manifest_damaged`` or ``batch_changed``.
    """
    batch = _locked(session, library_id, batch_id)
    if batch.closed_at is not None:
        raise BatchRefusedError("batch_closed")
    if manifest_hash != batch.manifest_hash:
        raise BatchRefusedError("manifest_mismatch")
    if batch.confirmed_at is not None:
        return batch, False
    if _stored_hash(session, batch) != batch.manifest_hash:
        raise BatchRefusedError("manifest_damaged")
    drift = changes(session, batch)
    if drift.items:
        raise BatchRefusedError("batch_changed", drift=drift)
    return _stamp(session, batch, confirmed_at=func.clock_timestamp(), confirmed_by=username), True


def discard(session: Session, library_id: UUID, batch_id: UUID) -> tuple[Batch, bool]:
    """Close a draft. Returns the batch and whether this call closed it."""
    batch = _locked(session, library_id, batch_id)
    if batch.confirmed_at is not None:
        raise BatchRefusedError("not_draft")
    if batch.closed_at is not None:
        return batch, False
    return _stamp(session, batch, closed_at=func.clock_timestamp()), True


def withdraw(session: Session, library_id: UUID, batch_id: UUID) -> tuple[Batch, bool]:
    """Close a confirmed batch. Returns the batch and whether this call closed it."""
    batch = _locked(session, library_id, batch_id)
    if batch.confirmed_at is None:
        raise BatchRefusedError("not_confirmed")
    if batch.closed_at is not None:
        return batch, False
    return _stamp(session, batch, closed_at=func.clock_timestamp()), True


def prune_discarded(session: Session) -> int:
    """Delete discarded drafts in every library; returns how many.

    Withdrawn batches are kept. Needs no review lock: nothing reopens a batch.
    """
    removed = session.scalars(
        delete(Batch)
        .where(Batch.closed_at.is_not(None), Batch.confirmed_at.is_(None))
        .returning(Batch.id)
        .execution_options(synchronize_session=False)
    ).all()
    return len(removed)
