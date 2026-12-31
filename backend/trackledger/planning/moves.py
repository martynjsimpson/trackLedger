"""Planning moves from a stored path preview (ADR-0052, ADR-0094).

Reads and writes catalogue rows only: nothing here opens, renames or moves a
file. :func:`work_out` writes nothing; :func:`plan` is for the worker, since the
API role may not write a proposal. Callers own the transaction.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import batched
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID, uuid5

from sqlalchemy import delete, exists, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from trackledger.analysis.review import lock_review
from trackledger.catalogue.traversal import normalise_path
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import File, FileState
from trackledger.persistence.planning import (
    Action,
    ActionBasis,
    ActionDecision,
    ActionDependency,
    ActionMove,
    ActionPolicy,
    ActionStatus,
    ActionType,
    EvidenceClass,
    PathPreview,
    PathPreviewClash,
    PathPreviewItem,
    PathStatus,
    Policy,
    PolicyKind,
    StaleReason,
    Verdict,
)
from trackledger.planning import previews, projection
from trackledger.planning.canonical import digest
from trackledger.planning.conflicts import favour_hash_joins, is_one_of
from trackledger.planning.naming import clashes, swaps
from trackledger.planning.policies import current_policies
from trackledger.planning.proposal import ACTION_NAMESPACE
from trackledger.planning.validity import reserved_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from trackledger.persistence.catalogue import Library

__all__ = [
    "LEFT_MEANING",
    "REFUSAL_MEANING",
    "Ending",
    "Left",
    "PlanRefusedError",
    "Planned",
    "plan",
    "problems",
    "unplanned",
    "work_out",
]

_ROWS_PER_INSERT: Final = 2_000
_IDENTITY_FORMAT: Final = 1

#: Why a matched file is not planned, in the order the reasons are shown.
LEFT_MEANING: Final[dict[str, str]] = {
    **previews.CLASH_MEANING,
    "clash": "The preview shows this track as a clash.",
    "may_be_removed": "This file may be removed.",
    "rejected_before": "You rejected this move before.",
}

REFUSAL_MEANING: Final[dict[str, str]] = {
    "preview_out_of_date": "Something this preview rests on has changed. Preview again.",
    "template_not_saved": (
        "This preview is not for your saved template. Save the template and preview again."
    ),
    "count_changed": "The number of files has changed. Check again.",
    "nothing_to_plan": "None of these files can move.",
    "library_busy": (
        "A scan, check for duplicates or simulation is running. Try again when it finishes."
    ),
    "already_planning": "Moves are already being planned.",
}


class PlanRefusedError(Exception):
    """Nothing was written."""

    def __init__(self, code: str) -> None:
        super().__init__(REFUSAL_MEANING[code])
        self.code = code
        self.message = REFUSAL_MEANING[code]


@dataclass(frozen=True, slots=True)
class Left:
    code: str
    #: The path that stops it, where one does.
    in_the_way: str | None = None


@dataclass(frozen=True, slots=True)
class Ending:
    """A current move that planning would end."""

    action_id: UUID
    target_file_id: UUID
    approved: bool


@dataclass(frozen=True)
class Planned:
    #: How many tracks of the preview the search matched.
    matched: int
    #: Preview items of the files that can move, by file, in preview order.
    moves: dict[UUID, Any]
    #: The files that would stay, in preview order, with their items.
    left: list[tuple[Any, Left]]
    #: Each move's proposal id, by file.
    ids: dict[UUID, UUID]
    #: What each move waits for, by file.
    after_moves: dict[UUID, list[UUID]]
    after_tags: dict[UUID, list[UUID]]
    #: Moves already current under the same identity, whose answers stand.
    already_planned: int
    ending: list[Ending]

    def left_reasons(self) -> list[dict[str, Any]]:
        found = Counter(why.code for _item, why in self.left)
        return [
            {"code": code, "message": message, "count": found[code]}
            for code, message in LEFT_MEANING.items()
            if found[code]
        ]


def _identity(library_id: UUID, item: Any) -> str:
    """The file, its revision and the two paths; nothing the path was worked out from."""
    return digest(
        {
            "identity": _IDENTITY_FORMAT,
            "library_id": str(library_id),
            "type": ActionType.MOVE_FILE.value,
            "facet": "path",
            "target_file_id": str(item.file_id),
            "target_revision_id": str(item.revision_id),
            "parameters": {"from": item.current_path, "to": item.projected_path},
        }
    )


def _folders(path: str) -> list[str]:
    parts = path.split("/")[:-1]
    return ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]


def unplanned(preview: PathPreview) -> tuple[Any, ...]:
    """Conditions on a preview's items: a track that would move and is waiting to be planned.

    Not one with a current move planned from this preview or a later one, nor one
    :func:`work_out` would leave because it may be removed or the move was rejected.
    """
    item = PathPreviewItem
    of_file = (
        Action.library_id == preview.library_id,
        Action.target_file_id == item.file_id,
    )
    move = Action.type == ActionType.MOVE_FILE.value
    current = Action.status == ActionStatus.PROPOSED.value
    rejected = exists().where(
        ActionDecision.action_id == Action.id,
        ActionDecision.revoked_at.is_(None),
        ActionDecision.verdict == Verdict.REJECTED.value,
    )
    planned = exists().where(
        *of_file,
        move,
        current,
        ActionMove.action_id == Action.id,
        ActionMove.based_at >= preview.created_at,
    )
    refused = exists().where(
        *of_file,
        move,
        Action.parameters["from"].astext == item.current_path,
        Action.parameters["to"].astext == item.projected_path,
        rejected,
    )
    may_go = exists().where(
        *of_file, Action.type == ActionType.QUARANTINE_FILE.value, current, ~rejected
    )
    return (
        item.preview_id == preview.id,
        item.status == PathStatus.MOVES.value,
        ~planned,
        ~refused,
        ~may_go,
    )


def problems(session: Session, library: Library, preview: PathPreview) -> list[str]:
    """Why moves may not be planned from ``preview`` at all."""
    saved = current_policies(session, library.id).get(PolicyKind.PATH_NAMING)
    return _problems(session, library, preview, saved)


def _problems(
    session: Session, library: Library, preview: PathPreview, saved: Policy | None
) -> list[str]:
    found = []
    if previews.changed_since(session, library, preview):
        found.append("preview_out_of_date")
    if saved is None or saved.rules_hash != digest(preview.template):
        found.append("template_not_saved")
    return found


def _clash_kinds(session: Session, preview: PathPreview) -> dict[UUID, str]:
    """The kind of clash each file is in, from the members the preview kept.

    A large group keeps only some of its members; the rest stay plain ``clash``.
    """
    found: dict[UUID, str] = {}
    for kind, members in session.execute(
        select(PathPreviewClash.kind, PathPreviewClash.members)
        .where(PathPreviewClash.preview_id == preview.id)
        .order_by(PathPreviewClash.position)
    ):
        for member in members:
            if member["moves"]:
                found.setdefault(UUID(member["file_id"]), kind)
    return found


def work_out(
    session: Session, library_id: UUID, preview: PathPreview, search: str | None
) -> Planned:
    """Which of the matched files can move. Writes nothing."""
    favour_hash_joins(session)
    where = [PathPreviewItem.preview_id == preview.id]
    if search:
        where.append(previews.search_condition(search))
    rows = session.execute(
        select(
            PathPreviewItem.file_id,
            PathPreviewItem.revision_id,
            PathPreviewItem.current_path,
            PathPreviewItem.projected_path,
            PathPreviewItem.status,
        )
        .where(*where)
        .order_by(PathPreviewItem.position)
    ).all()
    items = {row.file_id: row for row in rows}
    clashing = [row.file_id for row in rows if row.status == PathStatus.CLASH.value]
    kinds = _clash_kinds(session, preview) if clashing else {}
    left = {file_id: Left(kinds.get(file_id, "clash")) for file_id in clashing}
    moving: dict[UUID, str] = {
        row.file_id: row.projected_path for row in rows if row.status == PathStatus.MOVES.value
    }

    active = (
        select(ActionDecision.action_id, ActionDecision.verdict)
        .where(ActionDecision.library_id == library_id, ActionDecision.revoked_at.is_(None))
        .subquery()
    )
    proposals = session.execute(
        select(
            Action.id,
            Action.type,
            Action.status,
            Action.target_file_id,
            Action.parameters,
            active.c.verdict,
        )
        .outerjoin(active, active.c.action_id == Action.id)
        .where(
            Action.library_id == library_id,
            Action.type.in_((ActionType.MOVE_FILE.value, ActionType.QUARANTINE_FILE.value)),
            or_(
                Action.status == ActionStatus.PROPOSED.value,
                active.c.verdict == Verdict.REJECTED.value,
            ),
        )
    ).all()
    refused: set[UUID] = set()
    current_moves = []
    may_go: set[UUID] = set()
    for row in proposals:
        if row.type == ActionType.QUARANTINE_FILE.value:
            if row.status == ActionStatus.PROPOSED.value and row.verdict != Verdict.REJECTED.value:
                may_go.add(row.target_file_id)
        elif row.verdict == Verdict.REJECTED.value:
            refused.add(row.id)
        else:
            current_moves.append(row)

    for file_id in list(moving):
        if uuid5(ACTION_NAMESPACE, _identity(library_id, items[file_id])) in refused:
            left[file_id] = Left("rejected_before")
        elif file_id in may_go:
            left[file_id] = Left("may_be_removed")
        else:
            continue
        del moving[file_id]

    applied = projection.applying(session, library_id)
    going: dict[UUID, UUID] = {
        file_id: action_id
        for action_id, file_id in session.execute(
            select(applied.c.action_id, applied.c.target_file_id).where(
                applied.c.approved, applied.c.type == ActionType.QUARANTINE_FILE.value
            )
        )
    }
    now_at: dict[UUID, str] = {}
    held_by: dict[str, list[UUID]] = defaultdict(list)
    used_folders: set[str] = set()
    for file_id, path, normalised in session.execute(
        select(File.id, File.relative_path, File.normalised_path).where(
            File.library_id == library_id, File.state != FileState.MISSING.value
        )
    ):
        now_at[file_id] = path
        held_by[normalised].append(file_id)
        used_folders.update(_folders(normalised))

    # An unfiltered plan ends every other move, so none of them counts as moving.
    others = {
        row.target_file_id: row
        for row in current_moves
        if search and row.target_file_id not in items and row.target_file_id in now_at
    }
    outside: dict[UUID, str] = {file_id: row.parameters["to"] for file_id, row in others.items()}

    keys = {file_id: normalise_path(path) for file_id, path in moving.items()}
    waiting_on: dict[UUID, list[UUID]] = defaultdict(list)
    for file_id, key in keys.items():
        for holder in held_by.get(key, ()):
            if holder != file_id:
                waiting_on[holder].append(file_id)

    def drop(found: dict[UUID, Left]) -> None:
        """Leave these where they are, and whatever wanted one of their places."""
        queue = list(found)
        for file_id in queue:
            if file_id not in moving:
                continue
            del moving[file_id]
            left[file_id] = found[file_id]
            for other in waiting_on.get(file_id, ()):
                if other in moving:
                    found.setdefault(other, Left("occupied", now_at[file_id]))
                    queue.append(other)

    first: dict[UUID, Left] = {}
    for file_id, key in keys.items():
        if file_id not in moving:
            continue
        for holder in held_by.get(key, ()):
            if holder != file_id and not (holder in moving or holder in outside or holder in going):
                first[file_id] = Left("occupied", now_at[holder])
        # Even a folder whose files are all leaving: nothing removes it.
        if key in used_folders or any(folder in held_by for folder in _folders(key)):
            first[file_id] = Left("file_and_folder")
    drop(first)

    while True:
        every = {**outside, **moving}
        staying = [(i, p) for i, p in now_at.items() if i not in every and i not in going]
        current = now_at | {file_id: items[file_id].current_path for file_id in moving}
        found: dict[UUID, Left] = {}
        for clash in clashes(every.items(), staying) + swaps(every, current):
            stays = [path for _ident, path, moves in clash.members if not moves]
            for ident, _path, moves in clash.members:
                if moves and ident in moving:
                    found.setdefault(ident, Left(clash.kind, stays[0] if stays else clash.place))
        if not found:
            break
        drop(found)

    ids = {
        file_id: uuid5(ACTION_NAMESPACE, _identity(library_id, items[file_id]))
        for file_id in moving
    }
    after_moves: dict[UUID, list[UUID]] = {}
    for file_id in moving:
        for holder in held_by.get(keys[file_id], ()):
            if holder == file_id:
                continue
            if holder in ids:
                before = ids[holder]
            else:
                before = others[holder].id if holder in others else going[holder]
            after_moves.setdefault(file_id, []).append(before)
    after_tags: dict[UUID, list[UUID]] = {}
    for file_id, action_id in session.execute(
        select(Action.target_file_id, Action.id)
        .join(active, active.c.action_id == Action.id)
        .where(
            Action.library_id == library_id,
            Action.type == ActionType.SET_TAG_FIELDS.value,
            Action.status == ActionStatus.PROPOSED.value,
            active.c.verdict == Verdict.APPROVED.value,
        )
    ):
        if file_id in moving:
            after_tags.setdefault(file_id, []).append(action_id)

    new = set(ids.values())
    proposed_now = [r for r in current_moves if r.status == ActionStatus.PROPOSED.value]
    return Planned(
        matched=len(rows),
        moves={row.file_id: row for row in rows if row.file_id in moving},
        left=[(row, left[row.file_id]) for row in rows if row.file_id in left],
        ids=ids,
        after_moves=after_moves,
        after_tags=after_tags,
        already_planned=sum(r.id in new for r in proposed_now),
        ending=[
            Ending(r.id, r.target_file_id, r.verdict == Verdict.APPROVED.value)
            for r in proposed_now
            if r.id not in new and (not search or r.target_file_id in items)
        ],
    )


def plan(
    session: Session,
    library: Library,
    preview: PathPreview,
    search: str | None,
    *,
    expected_count: int,
    expected_left: int,
) -> dict[str, int]:
    """Write the moves ``work_out`` finds now. Approves nothing.

    Raises:
        PlanRefusedError: The preview has fallen behind, or a count differs.
    """
    lock_review(session, library.id)
    # Read once, and what is checked is what gets written: a template or folder
    # setting saved while this runs then shows on the moves as a change.
    reserved = session.scalar(select(reserved_now(library.id)))
    saved = current_policies(session, library.id).get(PolicyKind.PATH_NAMING)
    found = _problems(session, library, preview, saved)
    if saved is None or found:
        raise PlanRefusedError(found[0])
    planned = work_out(session, library.id, preview, search)
    if (len(planned.moves), len(planned.left)) != (expected_count, expected_left):
        raise PlanRefusedError("count_changed")
    if not planned.moves and not planned.ending:
        raise PlanRefusedError("nothing_to_plan")

    now = utc_now()
    approvals_ended = _end(session, library.id, planned, now)
    _write(session, library.id, preview, planned, saved, reserved, now)
    return {
        "planned": len(planned.moves),
        "kept": planned.already_planned,
        "left": len(planned.left),
        "ended": len(planned.ending),
        "approvals_ended": approvals_ended,
    }


def _end(session: Session, library_id: UUID, planned: Planned, now: Any) -> int:
    """End the replaced moves and their approvals. Returns the approvals ended."""
    if not planned.ending:
        return 0
    replaced = [e.action_id for e in planned.ending if e.target_file_id in planned.moves]
    every = [e.action_id for e in planned.ending]
    withdrawn = list(set(every) - set(replaced))
    for reason, ids in (
        (StaleReason.SUPERSEDED, replaced),
        (StaleReason.NO_LONGER_PROPOSED, withdrawn),
    ):
        session.execute(
            update(Action)
            .where(is_one_of(Action.id, ids))
            .values(status=ActionStatus.STALE.value, stale_reason=reason.value)
            .values(status_changed_at=now)
            .execution_options(synchronize_session=False)
        )
    result = session.execute(
        update(ActionDecision)
        .where(
            ActionDecision.action_id == Action.id,
            ActionDecision.library_id == library_id,
            ActionDecision.verdict == Verdict.APPROVED.value,
            ActionDecision.revoked_at.is_(None),
            is_one_of(Action.id, every),
        )
        .values(revoked_at=now, revoke_reason=Action.stale_reason)
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)


def _write(
    session: Session,
    library_id: UUID,
    preview: PathPreview,
    planned: Planned,
    policy: Policy,
    reserved: Any,
    now: Any,
) -> None:
    """Upsert each move and replace everything it rests on."""
    ids = list(planned.ids.values())
    session.execute(delete(ActionPolicy).where(is_one_of(ActionPolicy.action_id, ids)))
    session.execute(delete(ActionDependency).where(is_one_of(ActionDependency.successor_id, ids)))

    actions = pg_insert(Action)
    # A current move is left as it is: its content never changes (ADR-0094).
    actions = actions.on_conflict_do_update(
        index_elements=["action_key"],
        set_={
            "status": ActionStatus.PROPOSED.value,
            "stale_reason": None,
            "status_changed_at": now,
        },
        where=Action.status != ActionStatus.PROPOSED.value,
    )
    rests = pg_insert(ActionMove)
    rests = rests.on_conflict_do_update(
        index_elements=["action_id"],
        set_={
            name: rests.excluded[name]
            for name in ("based_at", "place_key", "folder_keys", "folders", "reserved")
        },
    )
    connection = session.connection()
    for chunk in batched(planned.moves.items(), _ROWS_PER_INSERT, strict=False):
        proposals, records = [], []
        for file_id, item in chunk:
            parameters = {"from": item.current_path, "to": item.projected_path}
            folders = _folders(item.projected_path)
            proposals.append(
                {
                    "id": planned.ids[file_id],
                    "library_id": library_id,
                    "action_key": _identity(library_id, item),
                    "type": ActionType.MOVE_FILE.value,
                    "facet": "path",
                    "target_file_id": file_id,
                    "target_revision_id": item.revision_id,
                    "counterpart_file_id": file_id,
                    "counterpart_revision_id": item.revision_id,
                    "parameters": parameters,
                    "changes": [
                        {"field": "path", "before": parameters["from"], "after": parameters["to"]}
                    ],
                    "basis": ActionBasis.POLICY.value,
                    "evidence_class": EvidenceClass.PATH_TEMPLATE.value,
                    "evidence_fingerprint": digest(parameters),
                    "evidence": {},
                    "reasons": [{"code": "template", "message": "Named by your saved template."}],
                    "status": ActionStatus.PROPOSED.value,
                }
            )
            records.append(
                {
                    "action_id": planned.ids[file_id],
                    "based_at": preview.created_at,
                    "place_key": normalise_path(item.projected_path),
                    "folder_keys": [normalise_path(folder) for folder in folders],
                    "folders": folders,
                    "reserved": reserved,
                }
            )
        connection.execute(actions, proposals)
        connection.execute(rests, records)
        connection.execute(
            pg_insert(ActionPolicy),
            [{"action_id": row["id"], "policy_id": policy.id} for row in proposals],
        )
    edges = [
        {"successor_id": planned.ids[file_id], "predecessor_id": before, "reason": reason}
        for reason, after in (
            ("takes_its_place", planned.after_moves),
            ("named_from_its_tags", planned.after_tags),
        )
        for file_id, befores in after.items()
        for before in befores
    ]
    for some in batched(edges, _ROWS_PER_INSERT, strict=False):
        connection.execute(pg_insert(ActionDependency), list(some))
