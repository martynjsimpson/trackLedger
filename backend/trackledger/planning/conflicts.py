"""Conflicts between current proposals, derived wherever they are needed.

The one definition: the list, the detail, the run counters and any later batch
assembly use it (ADR-0031). Nothing is stored, ranked away or dropped.
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import String, cast, distinct, func, literal, select, union_all

from trackledger.persistence.planning import Action, ActionStatus, ActionType

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session
    from sqlalchemy.sql.selectable import Subquery

__all__ = ["CONFLICT_MEANING", "ConflictKind", "conflict_counts", "conflict_members"]


class ConflictKind(StrEnum):
    COMPETING_VALUES = "competing_values"
    COMPETING_SURVIVORS = "competing_survivors"
    RETAINED_FILE_REMOVED = "retained_file_removed"
    EDIT_TARGET_REMOVED = "edit_target_removed"


CONFLICT_MEANING: Final[dict[ConflictKind, str]] = {
    ConflictKind.COMPETING_VALUES: "These would set the same thing on one file differently.",
    ConflictKind.COMPETING_SURVIVORS: (
        "These would remove the same file while keeping different copies."
    ),
    ConflictKind.RETAINED_FILE_REMOVED: ("One relies on keeping a file that another would remove."),
    ConflictKind.EDIT_TARGET_REMOVED: "One changes a file that another would remove.",
}


def conflict_members(library_id: UUID) -> Subquery:
    """``(kind, key, action_id)``: one row per proposal per conflict it is in.

    Window functions rather than joins: straight after a run the planner has no
    statistics for the new rows, and a join chosen on that basis is quadratic.
    """
    current = (
        select(
            Action.id,
            Action.type,
            Action.facet,
            cast(Action.target_file_id, String).label("target"),
            cast(Action.counterpart_file_id, String).label("counterpart"),
            cast(Action.changes, String).label("changes"),
        )
        .where(Action.library_id == library_id, Action.status == ActionStatus.PROPOSED.value)
        .cte("current_action")
    )
    removal = current.c.type == ActionType.QUARANTINE_FILE.value

    def differing(kind: ConflictKind, column: Any, subject: Any, partition: Any, where: Any) -> Any:
        """Proposals sharing ``partition`` that disagree about ``column``."""
        ranked = (
            select(
                current.c.id.label("action_id"),
                subject.label("subject"),
                func.min(column).over(partition_by=partition).label("lowest"),
                func.max(column).over(partition_by=partition).label("highest"),
            )
            .where(where)
            .subquery()
        )
        return select(
            literal(kind.value).label("kind"),
            literal(f"{kind.value}:").concat(ranked.c.subject).label("key"),
            ranked.c.action_id,
        ).where(ranked.c.lowest != ranked.c.highest)

    competing_values = differing(
        ConflictKind.COMPETING_VALUES,
        current.c.changes,
        current.c.target + ":" + current.c.type + ":" + current.c.facet,
        (current.c.target, current.c.type, current.c.facet),
        ~removal,
    )
    competing_survivors = differing(
        ConflictKind.COMPETING_SURVIVORS,
        current.c.counterpart,
        current.c.target,
        current.c.target,
        removal,
    )

    # What each proposal does to each file it involves.
    involved = union_all(
        select(
            current.c.id, current.c.target.label("file"), literal("removed").label("role")
        ).where(removal),
        select(current.c.id, current.c.counterpart, literal("relied")).where(removal),
        select(current.c.id, current.c.target, literal("edited")).where(~removal),
    ).subquery()

    def has(role: str) -> Any:
        return func.bool_or(involved.c.role == role).over(partition_by=involved.c.file)

    roles = select(
        involved.c.id,
        involved.c.file,
        involved.c.role,
        has("removed").label("removed"),
        has("relied").label("relied"),
        has("edited").label("edited"),
    ).cte("file_role")

    def clashing(kind: ConflictKind, other: str, flag: Any) -> Any:
        return select(
            literal(kind.value).label("kind"),
            literal(f"{kind.value}:").concat(roles.c.file).label("key"),
            roles.c.id.label("action_id"),
        ).where(roles.c.removed, flag, roles.c.role.in_(("removed", other)))

    return union_all(
        competing_values,
        competing_survivors,
        clashing(ConflictKind.RETAINED_FILE_REMOVED, "relied", roles.c.relied),
        clashing(ConflictKind.EDIT_TARGET_REMOVED, "edited", roles.c.edited),
    ).subquery("conflict_member")


def conflict_counts(session: Session, library_id: UUID) -> dict[str, int]:
    """Number of distinct conflicts of each kind."""
    members = conflict_members(library_id)
    rows = session.execute(
        select(members.c.kind, func.count(distinct(members.c.key))).group_by(members.c.kind)
    )
    counted: dict[str, int] = {row[0]: row[1] for row in rows}
    return {kind.value: int(counted.get(kind.value, 0)) for kind in ConflictKind}
