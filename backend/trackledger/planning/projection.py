"""The approved and all-proposed states: proposals laid over observed rows when read.

Nothing here writes, and nothing projected is stored (ADR-0037). Anything that
later acts on the outcome takes its files and tags from here (ADR-0039).
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.orm import aliased

from trackledger.persistence.catalogue import File, FileKind, FileState, FileTags
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionDependency,
    ActionStatus,
    ActionType,
    Verdict,
)
from trackledger.planning.conflicts import conflicted_ids, favour_hash_joins, is_one_of
from trackledger.planning.rules import RECORDING_FIELDS, RELEASE_FIELDS
from trackledger.planning.validity import validity

if TYPE_CHECKING:
    from collections.abc import Collection
    from uuid import UUID

    from sqlalchemy import Select
    from sqlalchemy.orm import Session
    from sqlalchemy.sql.selectable import CTE, Subquery

__all__ = [
    "NORMALISED_FIELDS",
    "TAG_FIELDS",
    "View",
    "applies",
    "applying",
    "applying_once",
    "enrichment_selection",
    "judged",
    "judged_for_files",
    "overlay",
    "projected_tags",
    "waiting",
    "waiting_counts",
    "with_predecessors",
]


class View(StrEnum):
    OBSERVED = "observed"
    APPROVED = "approved"
    ALL_PROPOSED = "all_proposed"


TAG_FIELDS: Final[tuple[str, ...]] = (*RECORDING_FIELDS, *RELEASE_FIELDS)
NORMALISED_FIELDS: Final[tuple[str, ...]] = ("artist", "title", "album")


def _scoped_ids(library_id: UUID, file_ids: list[UUID]) -> Select[UUID]:
    return select(Action.id).where(
        Action.library_id == library_id,
        Action.status == ActionStatus.PROPOSED.value,
        is_one_of(Action.target_file_id, file_ids),
    )


def _neighbourhood(session: Session, library_id: UUID, file_ids: list[UUID]) -> list[UUID]:
    """The files whose conflicts must be read to judge proposals targeting ``file_ids``."""
    others = session.scalars(
        select(Action.counterpart_file_id)
        .where(Action.id.in_(_scoped_ids(library_id, file_ids)))
        .distinct()
    )
    return list({*file_ids, *others})


def judged(
    library_id: UUID, conflicted: list[UUID], action_ids: Any | None = None, *, name: str = "judged"
) -> CTE:
    """Every current proposal in scope with what decides whether it applies.

    ``(action_id, type, facet, target_file_id, changes, code, conflicting,
    approved, rejected)``.
    """
    checked = validity(library_id, action_ids)
    active = aliased(ActionDecision)
    statement = (
        select(
            Action.id.label("action_id"),
            Action.type,
            Action.facet,
            Action.target_file_id,
            Action.changes,
            checked.c.code,
            is_one_of(Action.id, conflicted).label("conflicting"),
            func.coalesce(active.verdict == Verdict.APPROVED.value, False).label("approved"),
            func.coalesce(active.verdict == Verdict.REJECTED.value, False).label("rejected"),
        )
        .join(checked, checked.c.action_id == Action.id)
        .outerjoin(active, and_(active.action_id == Action.id, active.revoked_at.is_(None)))
        .where(Action.library_id == library_id, Action.status == ActionStatus.PROPOSED.value)
    )
    if action_ids is not None:
        statement = statement.where(Action.id.in_(action_ids))
    return statement.cte(name).prefix_with("MATERIALIZED")


def applies(source: CTE, view: View) -> Any:
    """Whether a :func:`judged` row is part of ``view``."""
    conditions = [source.c.code.is_(None), ~source.c.conflicting, ~source.c.rejected]
    if view is View.APPROVED:
        conditions.append(source.c.approved)
    return and_(*conditions)


def applying(
    session: Session,
    library_id: UUID,
    *,
    file_ids: Collection[UUID] | None = None,
    conflicted: list[UUID] | None = None,
) -> CTE:
    """``(action_id, type, target_file_id, changes, approved)`` for what applies.

    Every row is the all-proposed state; rows with ``approved`` are the approved
    one. ``file_ids`` narrows it to proposals targeting those files. Pass
    ``conflicted`` to reuse a library-wide answer.
    """
    action_ids = None
    scope = None
    favour_hash_joins(session)
    if file_ids is not None:
        scope = list(file_ids)
        # A list: a subquery as validity's scope plans as nested loops over everything.
        action_ids = list(session.scalars(_scoped_ids(library_id, scope)))
    if conflicted is None:
        conflicted = conflicted_ids(
            session,
            library_id,
            file_ids=None if scope is None else _neighbourhood(session, library_id, scope),
        )
    source = judged(library_id, conflicted, action_ids)
    return (
        select(
            source.c.action_id,
            source.c.type,
            source.c.target_file_id,
            source.c.changes,
            source.c.approved,
        )
        # A move changes where a file is, not what it holds.
        .where(applies(source, View.ALL_PROPOSED), source.c.type != ActionType.MOVE_FILE.value)
        .cte()
        .prefix_with("MATERIALIZED")
    )


def applying_once(session: Session, library_id: UUID) -> CTE:
    """:func:`applying` evaluated now, for a request that reads it in several statements."""
    source = applying(session, library_id)
    found = session.execute(select(source.c.action_id, source.c.approved)).all()
    return (
        select(
            Action.id.label("action_id"),
            Action.type,
            Action.target_file_id,
            Action.changes,
            is_one_of(Action.id, [row.action_id for row in found if row.approved]).label(
                "approved"
            ),
        )
        .where(is_one_of(Action.id, [row.action_id for row in found]))
        .cte()
        .prefix_with("MATERIALIZED")
    )


def overlay(applied: CTE, view: View, *, normalised: bool = False) -> CTE:
    """One row per changed file: ``file_id``, ``removed``, ``artwork`` and each tag field.

    ``normalised`` adds ``artist_normalised``, ``title_normalised`` and
    ``album_normalised``. At most one applying proposal touches a field of a
    file, so ``max`` only picks the one there is.
    """
    change = func.jsonb_array_elements(applied.c.changes).table_valued("value")
    name = change.c.value.op("->>")("field")
    after = change.c.value.op("->>")("after")
    statement = (
        select(
            applied.c.target_file_id.label("file_id"),
            func.bool_or(applied.c.type == ActionType.QUARANTINE_FILE.value).label("removed"),
            func.max(after).filter(name == "artwork").label("artwork"),
            *(func.max(after).filter(name == field).label(field) for field in TAG_FIELDS),
        )
        .select_from(applied)
        .join(change, true())
        .group_by(applied.c.target_file_id)
    )
    if view is View.APPROVED:
        statement = statement.where(applied.c.approved)
    plain = statement.cte().prefix_with("MATERIALIZED")
    if not normalised:
        return plain

    # The scanner normalises with casefold, which SQL lower() does not match. A
    # proposed value is copied from a stored tag, so its form is usually on a row.
    columns: list[Any] = list(plain.c)
    joins = []
    for field in NORMALISED_FIELDS:
        values = select(plain.c[field].label("value")).where(plain.c[field].is_not(None))
        wanted = values.distinct().subquery()
        stored = getattr(FileTags, field)
        found = (
            select(
                wanted.c.value,
                func.coalesce(
                    func.min(getattr(FileTags, f"{field}_normalised")), func.lower(wanted.c.value)
                ).label("form"),
            )
            .select_from(wanted)
            .outerjoin(FileTags, stored == wanted.c.value)
            .group_by(wanted.c.value)
            .cte()
            .prefix_with("MATERIALIZED")
        )
        columns.append(found.c.form.label(f"{field}_normalised"))
        joins.append((found, found.c.value == plain.c[field]))
    with_forms = select(*columns).select_from(plain)
    for found, on in joins:
        with_forms = with_forms.outerjoin(found, on)
    return with_forms.cte().prefix_with("MATERIALIZED")


def enrichment_selection(
    session: Session, library_id: UUID, *, applied: CTE | None = None
) -> Select[*tuple[Any, ...]]:
    """The only way enrichment may choose files (ADR-0039).

    ``file_id``, ``revision_id``, ``relative_path`` and the tag fields, as they
    stand in the approved state. Execute it in the same transaction. Pass
    ``applied``, from :func:`applying_once`, to reuse an answer already worked out.
    """
    if applied is None:
        applied = applying(session, library_id)
    changed = overlay(applied, View.APPROVED)
    return (
        select(
            File.id.label("file_id"),
            File.current_revision_id.label("revision_id"),
            File.relative_path,
            *(
                func.coalesce(changed.c[field], getattr(FileTags, field)).label(field)
                for field in TAG_FIELDS
            ),
        )
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .outerjoin(changed, changed.c.file_id == File.id)
        .where(
            File.library_id == library_id,
            File.state == FileState.PRESENT.value,
            File.kind == FileKind.AUDIO_SUPPORTED.value,
            or_(changed.c.removed.is_(None), ~changed.c.removed),
        )
    )


def projected_tags(
    session: Session, library_id: UUID, file_id: UUID, view: View
) -> dict[str, str | None]:
    """One file's tag fields in ``view``. ``LookupError`` if there is no such file."""
    row = session.execute(
        select(File.id, *(getattr(FileTags, field) for field in TAG_FIELDS))
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .where(File.id == file_id, File.library_id == library_id)
    ).first()
    if row is None:
        raise LookupError("No such file.")
    tags: dict[str, str | None] = {field: getattr(row, field) for field in TAG_FIELDS}
    if view is View.OBSERVED:
        return tags
    changed = overlay(applying(session, library_id, file_ids=[file_id]), view)
    projected = session.execute(select(changed)).first()
    if projected is not None:
        for field in TAG_FIELDS:
            tags[field] = getattr(projected, field) or tags[field]
    return tags


def with_predecessors(session: Session, action_ids: Collection[UUID]) -> list[UUID]:
    """Everything the proposals ``action_ids`` wait for, however far back."""
    before = (
        select(ActionDependency.predecessor_id)
        .where(is_one_of(ActionDependency.successor_id, list(action_ids)))
        .cte(recursive=True)
    )
    # Lateral with an offset so each step is an index lookup. PostgreSQL guesses
    # badly at a recursion's size and would otherwise read every dependency at
    # every step of a long chain.
    further = (
        select(ActionDependency.predecessor_id)
        .where(ActionDependency.successor_id == before.c.predecessor_id)
        .offset(0)
        .lateral()
    )
    before = before.union(
        select(further.c.predecessor_id).select_from(before).join(further, true())
    )
    return list(session.scalars(select(before.c.predecessor_id)))


def waiting_counts(source: CTE, action_ids: Collection[UUID] | None = None) -> Subquery:
    """``(action_id, count)``: predecessors not rejected and not ready to be carried out.

    One that is in the approved state but itself waits is not ready, since moves
    wait for each other in chains. ``source`` is a :func:`judged` covering at
    least every predecessor in question, however far back.
    """
    links = (
        select(
            ActionDependency.successor_id.label("action_id"),
            ActionDependency.predecessor_id.label("before"),
            (~applies(source, View.APPROVED)).label("short"),
        )
        .join(source, source.c.action_id == ActionDependency.predecessor_id)
        .where(~source.c.rejected)
        .cte()
        .prefix_with("MATERIALIZED")
    )
    held = select(links.c.action_id).where(links.c.short).cte(recursive=True)
    held = held.union(select(links.c.action_id).join(held, held.c.action_id == links.c.before))
    statement = (
        select(links.c.action_id, func.count().label("count"))
        .where(or_(links.c.short, links.c.before.in_(select(held.c.action_id))))
        .group_by(links.c.action_id)
    )
    if action_ids is not None:
        statement = statement.where(links.c.action_id.in_(action_ids))
    return statement.subquery()


def waiting(library_id: UUID, conflicted: list[UUID]) -> Subquery:
    """:func:`waiting_counts` over the library, judging the predecessors here.

    For a few proposals, call :func:`judged` with a list of predecessor ids instead.
    """
    successor = aliased(Action)
    predecessors = (
        select(ActionDependency.predecessor_id)
        .join(successor, successor.id == ActionDependency.successor_id)
        .where(
            successor.library_id == library_id,
            successor.status == ActionStatus.PROPOSED.value,
        )
    )
    return waiting_counts(judged(library_id, conflicted, predecessors, name="predecessors"))


def judged_for_files(session: Session, library_id: UUID, file_ids: list[UUID]) -> CTE:
    """:func:`judged` over proposals targeting ``file_ids`` and their predecessors."""
    favour_hash_joins(session)
    mine = list(session.scalars(_scoped_ids(library_id, file_ids)))
    ids = list({*mine, *with_predecessors(session, mine)})
    targets = session.scalars(select(Action.target_file_id).where(Action.id.in_(ids)).distinct())
    neighbourhood = _neighbourhood(session, library_id, list({*file_ids, *targets}))
    conflicted = conflicted_ids(session, library_id, file_ids=neighbourhood)
    return judged(library_id, conflicted, ids)
