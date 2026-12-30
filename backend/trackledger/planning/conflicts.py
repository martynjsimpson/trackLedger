"""Conflicts between current proposals, derived wherever they are needed.

The one definition: the list, the detail, the run counters and any later batch
assembly use it (ADR-0031). Nothing is stored, ranked away or dropped. A
proposal the owner has rejected takes no part (ADR-0035).
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import (
    String,
    Uuid,
    and_,
    any_,
    bindparam,
    cast,
    distinct,
    exists,
    func,
    literal,
    or_,
    select,
    true,
    union_all,
)
from sqlalchemy.dialects.postgresql import ARRAY

from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionStatus,
    ActionType,
    Verdict,
)

if TYPE_CHECKING:
    from collections.abc import Collection
    from uuid import UUID

    from sqlalchemy import Select
    from sqlalchemy.orm import Session
    from sqlalchemy.sql.selectable import Subquery

__all__ = [
    "CONFLICT_MEANING",
    "ConflictKind",
    "conflict_counts",
    "conflict_members",
    "conflicted_ids",
    "favour_hash_joins",
    "is_one_of",
    "opposing_pairs",
]


class ConflictKind(StrEnum):
    COMPETING_VALUES = "competing_values"
    COMPETING_SURVIVORS = "competing_survivors"
    RETAINED_FILE_REMOVED = "retained_file_removed"
    EDIT_TARGET_REMOVED = "edit_target_removed"
    UNRELATED_RELEASE_DETAILS = "unrelated_release_details"


CONFLICT_MEANING: Final[dict[ConflictKind, str]] = {
    ConflictKind.COMPETING_VALUES: "These would set the same thing on one file differently.",
    ConflictKind.COMPETING_SURVIVORS: (
        "These would remove the same file while keeping different copies."
    ),
    ConflictKind.RETAINED_FILE_REMOVED: ("One relies on keeping a file that another would remove."),
    ConflictKind.EDIT_TARGET_REMOVED: "One changes a file that another would remove.",
    ConflictKind.UNRELATED_RELEASE_DETAILS: (
        "These fill different release details, and nothing shows they come from the same "
        "release. Choose one."
    ),
}


def _rejected(action_id: Any) -> Any:
    return exists().where(
        ActionDecision.action_id == action_id,
        ActionDecision.revoked_at.is_(None),
        ActionDecision.verdict == Verdict.REJECTED.value,
    )


def conflict_members(
    library_id: UUID, *, with_rejected: bool = False, file_ids: Collection[UUID] | None = None
) -> Subquery:
    """``(kind, key, action_id, side)``: one row per proposal per conflict it is in.

    Two rows with one ``key`` and different ``side`` oppose each other.
    ``with_rejected`` answers what a rejected proposal would contradict.
    ``file_ids`` narrows it to proposals touching those files, which answers
    exactly only for a proposal whose two files are both among them.

    Window functions rather than joins: straight after a run the planner has no
    statistics for the new rows, and a join chosen on that basis is quadratic.
    """
    statement = select(
        Action.id,
        Action.type,
        Action.facet,
        cast(Action.target_file_id, String).label("target"),
        cast(Action.counterpart_file_id, String).label("counterpart"),
        cast(Action.changes, String).label("changes"),
        Action.changes.label("change_list"),
    ).where(
        Action.library_id == library_id,
        Action.status == ActionStatus.PROPOSED.value,
        # A move contradicts nothing: what is in its way is a matter of validity.
        Action.type != ActionType.MOVE_FILE.value,
    )
    if not with_rejected:
        # NOT EXISTS, not a left join filtered on NULL: the planner reads the latter
        # as leaving one row, and nests loops over the whole library.
        statement = statement.where(~_rejected(Action.id))
    if file_ids is not None:
        touched = list(file_ids)
        statement = statement.where(
            or_(
                is_one_of(Action.target_file_id, touched),
                is_one_of(Action.counterpart_file_id, touched),
            )
        )
    current = statement.cte()
    removal = current.c.type == ActionType.QUARANTINE_FILE.value

    # Targets whose release proposals give some one field two different values.
    change = func.jsonb_array_elements(current.c.change_list).table_valued("value")
    filled = (
        select(
            current.c.target,
            change.c.value.op("->>")("field").label("field"),
            change.c.value.op("->>")("after").label("after"),
        )
        .select_from(current)
        .join(change, true())
        .where(~removal, current.c.facet == "release")
        .subquery()
    )
    contradicting = (
        select(filled.c.target)
        .group_by(filled.c.target, filled.c.field)
        .having(func.min(filled.c.after) != func.max(filled.c.after))
    )
    unrelated = and_(current.c.facet == "release", current.c.target.not_in(contradicting))

    def differing(kind: ConflictKind, column: Any, subject: Any, partition: Any, where: Any) -> Any:
        """Proposals sharing ``partition`` that disagree about ``column``."""
        ranked = (
            select(
                current.c.id.label("action_id"),
                subject.label("subject"),
                column.label("side"),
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
            ranked.c.side,
        ).where(ranked.c.lowest != ranked.c.highest)

    competing_values, unrelated_release = (
        differing(
            kind,
            current.c.changes,
            current.c.target + ":" + current.c.type + ":" + current.c.facet,
            (current.c.target, current.c.type, current.c.facet),
            where,
        )
        for kind, where in (
            (
                ConflictKind.COMPETING_VALUES,
                and_(~removal, or_(current.c.facet != "release", ~unrelated)),
            ),
            (ConflictKind.UNRELATED_RELEASE_DETAILS, and_(~removal, unrelated)),
        )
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
    ).cte()

    def clashing(kind: ConflictKind, other: str, flag: Any) -> Any:
        return select(
            literal(kind.value).label("kind"),
            literal(f"{kind.value}:").concat(roles.c.file).label("key"),
            roles.c.id.label("action_id"),
            roles.c.role.label("side"),
        ).where(roles.c.removed, flag, roles.c.role.in_(("removed", other)))

    return union_all(
        competing_values,
        unrelated_release,
        competing_survivors,
        clashing(ConflictKind.RETAINED_FILE_REMOVED, "relied", roles.c.relied),
        clashing(ConflictKind.EDIT_TARGET_REMOVED, "edited", roles.c.edited),
    ).subquery("conflict_member")


def favour_hash_joins(session: Session, *, on: bool = True) -> None:
    """Turn off nested loops and JIT until this transaction ends, or turn them back on.

    Off for the queries over every proposal; on again for lookups of a few ids,
    where a nested loop is right. Straight after a run or a bulk decision
    the planner believes the new rows number about one, and loops over them
    accordingly: minutes instead of seconds on a large library. JIT goes with
    them (ADR-0040).
    """
    value = "off" if on else "on"
    session.execute(
        select(
            func.set_config("enable_nestloop", value, True),
            func.set_config("jit", value, True),
        )
    )


def conflicted_ids(
    session: Session, library_id: UUID, *, file_ids: Collection[UUID] | None = None
) -> list[UUID]:
    """Every proposal that is in a conflict.

    Fetched rather than joined: the planner guesses badly at the size of the
    conflict query, and a join chosen on that guess is quadratic.
    """
    members = conflict_members(library_id, file_ids=file_ids)
    return list(session.scalars(select(members.c.action_id).distinct()))


def is_one_of(column: Any, ids: list[UUID]) -> Any:
    """``column = ANY(array)``: one bound parameter however many ids there are."""
    return column == any_(bindparam(None, ids, type_=ARRAY(Uuid(as_uuid=True)), unique=True))


def opposing_pairs(
    library_id: UUID, action_ids: Any, *, with_rejected: bool = False
) -> Select[tuple[UUID, UUID]]:
    """``(action_id, other_id)`` for each proposal in ``action_ids`` and each it opposes.

    ``with_rejected`` also answers for rejected members of ``action_ids``; the
    other side is still never one the owner has rejected.
    """
    members = conflict_members(library_id, with_rejected=with_rejected)
    mine, theirs = members.alias(), members.alias()
    statement = (
        select(mine.c.action_id, theirs.c.action_id.label("other_id"))
        .join(theirs, and_(theirs.c.key == mine.c.key, theirs.c.side != mine.c.side))
        .where(mine.c.action_id.in_(action_ids))
        .distinct()
    )
    if with_rejected:
        statement = statement.where(~_rejected(theirs.c.action_id))
    return statement


def conflict_counts(session: Session, library_id: UUID) -> dict[str, int]:
    """Number of distinct conflicts of each kind."""
    favour_hash_joins(session)
    members = conflict_members(library_id)
    rows = session.execute(
        select(members.c.kind, func.count(distinct(members.c.key))).group_by(members.c.kind)
    )
    counted: dict[str, int] = {row[0]: row[1] for row in rows}
    return {kind.value: int(counted.get(kind.value, 0)) for kind in ConflictKind}
