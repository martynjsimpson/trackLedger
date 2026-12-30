"""The approved and all-proposed states: proposals laid over observed rows when read.

Nothing here writes, and nothing projected is stored (ADR-0037). Anything that
later acts on the outcome takes its files and tags from here (ADR-0039).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final
from uuid import NAMESPACE_OID, uuid5

from sqlalchemy import (
    ARRAY,
    Uuid,
    and_,
    bindparam,
    case,
    exists,
    false,
    func,
    literal,
    or_,
    select,
    true,
    union,
    union_all,
)
from sqlalchemy.orm import aliased

from trackledger.persistence.catalogue import File, FileKind, FileState, FileTags
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionDependency,
    ActionMove,
    ActionStatus,
    ActionType,
    Verdict,
)
from trackledger.planning.conflicts import conflicted_ids, favour_hash_joins, is_one_of
from trackledger.planning.rules import RECORDING_FIELDS, RELEASE_FIELDS
from trackledger.planning.validity import in_scope, not_rejected, validity

if TYPE_CHECKING:
    from collections.abc import Collection
    from uuid import UUID

    from sqlalchemy import Select
    from sqlalchemy.orm import Session
    from sqlalchemy.sql.selectable import CTE, Subquery

__all__ = [
    "NORMALISED_FIELDS",
    "TAG_FIELDS",
    "FolderWaits",
    "View",
    "applies",
    "applying",
    "applying_once",
    "enrichment_selection",
    "folder_waits",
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


_MOVE: Final = aliased(Action)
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

    ``(action_id, type, facet, target_file_id, changes, evidence_class, code,
    conflicting, approved, rejected)``.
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
            Action.evidence_class,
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
        statement = statement.where(in_scope(Action.id, action_ids))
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
    """One row per changed file: ``file_id``, ``removed``, ``artwork``, ``artwork_removed``
    (no picture is left) and each tag field.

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
            func.bool_or(
                and_(name == "artwork", after.is_(None), change.c.value.op("->>")("others") == "0")
            ).label("artwork_removed"),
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


@dataclass(frozen=True)
class FolderWaits:
    """Moves waiting for a folder to be respelled, by group (ADR-0093).

    A move into a folder name that files still use in another spelling waits for
    every one of them to leave. Such files wait on each other, so this is worked
    out when read and never stored as dependencies, which must have no loops.
    """

    #: Each waiting move's groups.
    needs: dict[UUID, list[UUID]]
    #: The proposal that would take each file of a group away.
    members: dict[UUID, list[UUID]]


def folder_waits(session: Session, library_id: UUID) -> FolderWaits:
    # Over the whole library, so a nested loop here is quadratic on stale statistics.
    favour_hash_joins(session)
    proposals = session.execute(
        select(
            Action.id,
            Action.type,
            Action.target_file_id,
            File.relative_path,
            File.normalised_path,
            ActionMove.folder_keys,
            ActionMove.folders,
        )
        .join(File, File.id == Action.target_file_id)
        .outerjoin(ActionMove, ActionMove.action_id == Action.id)
        .where(
            Action.library_id == library_id,
            Action.type.in_((ActionType.MOVE_FILE.value, ActionType.QUARANTINE_FILE.value)),
            Action.status == ActionStatus.PROPOSED.value,
            not_rejected(Action.id),
            File.state != FileState.MISSING.value,
            # Nothing waits in a library with no planned move.
            exists(
                select(ActionMove.action_id)
                .join(_MOVE, _MOVE.id == ActionMove.action_id)
                .where(_MOVE.library_id == library_id, _MOVE.status == ActionStatus.PROPOSED.value)
            ),
        )
    ).all()
    #: Folder key to each spelling a move wants, and the moves wanting it.
    wanted: dict[str, dict[str, list[UUID]]] = defaultdict(lambda: defaultdict(list))
    #: A file being removed waits on its removal: its move cannot be valid.
    leaving: dict[UUID, Any] = {}
    for row in proposals:
        for key, spelling in zip(row.folder_keys or (), row.folders or (), strict=True):
            wanted[key][spelling].append(row.id)
        if row.type == ActionType.QUARANTINE_FILE.value or row.target_file_id not in leaving:
            leaving[row.target_file_id] = row
    members: dict[tuple[str, str], list[UUID]] = defaultdict(list)
    for row in leaving.values():
        keys = row.normalised_path.split("/")[:-1]
        parts = row.relative_path.split("/")[:-1]
        for depth in range(1, len(keys) + 1):
            key = "/".join(keys[:depth])
            if key in wanted:
                used = "/".join(parts[:depth])
                for spelling in wanted[key]:
                    if spelling != used:
                        members[key, spelling].append(row.id)
    needs: dict[UUID, list[UUID]] = defaultdict(list)
    found: dict[UUID, list[UUID]] = {}
    for (key, spelling), ids in members.items():
        group = uuid5(NAMESPACE_OID, f"{key}\0{spelling}")
        found[group] = ids
        for move in wanted[key][spelling]:
            needs[move].append(group)
    return FolderWaits(dict(needs), found)


def with_predecessors(
    session: Session,
    library_id: UUID,
    action_ids: Collection[UUID],
    folders: FolderWaits | None = None,
) -> list[UUID]:
    """Everything the proposals ``action_ids`` wait for, however far back."""
    folders = folders or folder_waits(session, library_id)
    found: set[UUID] = set()
    done: set[UUID] = set()
    groups: set[UUID] = set()
    frontier = set(action_ids)
    while frontier:
        done |= frontier
        step = set(_depended(session, list(frontier)))
        for ident in frontier | step:
            for group in folders.needs.get(ident, ()):
                if group not in groups:
                    groups.add(group)
                    step.update(folders.members[group])
        found |= step
        frontier = step - done
    return list(found)


def _depended(session: Session, action_ids: list[UUID]) -> list[UUID]:
    """The stored dependencies of ``action_ids``, all the way back."""
    before = (
        select(ActionDependency.predecessor_id)
        .where(is_one_of(ActionDependency.successor_id, action_ids))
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


def _pairs(pairs: list[tuple[UUID, UUID]], name: str) -> Any:
    """``pairs`` as a table of ``(left, right)``, in two array parameters."""
    columns = (
        bindparam(None, [pair[side] for pair in pairs], type_=ARRAY(Uuid), unique=True)
        for side in (0, 1)
    )
    return func.unnest(*columns).table_valued("left", "right").render_derived(name=name)


def waiting_counts(
    session: Session,
    library_id: UUID,
    source: CTE,
    action_ids: Collection[UUID] | None = None,
    folders: FolderWaits | None = None,
) -> Subquery:
    """``(action_id, count)``: what each proposal waits for that is not ready.

    Something in the approved state that itself waits is not ready. What is
    ready is the largest such set, so proposals that wait only on each other do
    not hold each other back. ``source`` is a :func:`judged` covering at least
    everything :func:`with_predecessors` gives for the proposals in question.

    With ``action_ids`` the count is exact; without, only whether there is a row
    means anything.
    """
    folders = folders or folder_waits(session, library_id)
    short = ~applies(source, View.APPROVED)
    links: Any = (
        select(
            ActionDependency.successor_id.label("action_id"),
            ActionDependency.predecessor_id.label("before"),
            short.label("short"),
        )
        .join(source, source.c.action_id == ActionDependency.predecessor_id)
        .where(~source.c.rejected)
    )
    groups = list(folders.members)
    if groups:
        # A group stands between the moves that need it and the files in it.
        into = _pairs([(a, g) for a, needed in folders.needs.items() for g in needed], "into")
        out = _pairs([(g, m) for g, ids in folders.members.items() for m in ids], "out_of")
        links = union_all(
            links,
            select(into.c.left, into.c.right, false()),
            select(out.c.left, out.c.right, short)
            .select_from(out)
            .join(source, source.c.action_id == out.c.right)
            .where(~source.c.rejected),
        )
    links = links.cte().prefix_with("MATERIALIZED")
    held = select(links.c.action_id).where(links.c.short).cte(recursive=True)
    held = held.union(select(links.c.action_id).join(held, held.c.action_id == links.c.before))
    # A join: PostgreSQL will not hash an IN over a recursion it takes to be huge,
    # and then reads all of it for every link.
    flagged = (
        select(links.c.action_id, links.c.before)
        .outerjoin(held, held.c.action_id == links.c.before)
        .where(or_(links.c.short, held.c.action_id.is_not(None)))
        .cte()
        .prefix_with("MATERIALIZED")
    )
    wanted = [] if action_ids is None else [is_one_of(flagged.c.action_id, list(action_ids))]
    if not groups:
        statement = select(flagged.c.action_id, func.count().label("count")).where(*wanted)
        return statement.group_by(flagged.c.action_id).subquery()

    a_group = is_one_of(flagged.c.before, groups)
    plain = select(flagged.c.action_id, flagged.c.before).where(~a_group, *wanted)
    if action_ids is not None:
        through = flagged.alias("through")
        # A union, so that something needed twice over is counted once.
        each = union(
            plain,
            select(flagged.c.action_id, through.c.before)
            .join(through, through.c.action_id == flagged.c.before)
            .where(a_group, through.c.before != flagged.c.action_id, *wanted),
        ).subquery()
        statement = select(each.c.action_id, func.count().label("count"))
        return statement.group_by(each.c.action_id).subquery()

    # Over the whole library, one row per move and group rather than per member.
    sizes = (
        select(flagged.c.action_id.label("group_id"), func.count().label("size"))
        .where(is_one_of(flagged.c.action_id, groups))
        .group_by(flagged.c.action_id)
        .subquery()
    )
    mine = flagged.alias("mine")
    others = sizes.c.size - case((mine.c.action_id.is_(None), 0), else_=1)
    each = union_all(
        select(flagged.c.action_id, literal(1).label("size")).where(~a_group),
        select(flagged.c.action_id, others)
        .join(sizes, sizes.c.group_id == flagged.c.before)
        .outerjoin(
            mine,
            and_(mine.c.action_id == flagged.c.before, mine.c.before == flagged.c.action_id),
        )
        .where(others > 0),
    ).subquery()
    statement = select(each.c.action_id, func.sum(each.c.size).label("count")).where(
        ~is_one_of(each.c.action_id, groups)
    )
    return statement.group_by(each.c.action_id).subquery()


def waiting(session: Session, library_id: UUID, conflicted: list[UUID]) -> Subquery:
    """:func:`waiting_counts` over the library, judging the predecessors here.

    For a few proposals, call :func:`judged` with a list of predecessor ids instead.
    """
    successor = aliased(Action)
    predecessors: Any = (
        select(ActionDependency.predecessor_id)
        .join(successor, successor.id == ActionDependency.successor_id)
        .where(
            successor.library_id == library_id,
            successor.status == ActionStatus.PROPOSED.value,
        )
    )
    folders = folder_waits(session, library_id)
    if folders.members:
        ids = list({ident for found in folders.members.values() for ident in found})
        predecessors = predecessors.union(
            select(func.unnest(bindparam(None, ids, type_=ARRAY(Uuid), unique=True)))
        )
    source = judged(library_id, conflicted, predecessors, name="predecessors")
    return waiting_counts(session, library_id, source)


def judged_for_files(session: Session, library_id: UUID, file_ids: list[UUID]) -> CTE:
    """:func:`judged` over proposals targeting ``file_ids`` and their predecessors."""
    favour_hash_joins(session)
    mine = list(session.scalars(_scoped_ids(library_id, file_ids)))
    ids = list({*mine, *with_predecessors(session, library_id, mine)})
    targets = session.scalars(select(Action.target_file_id).where(Action.id.in_(ids)).distinct())
    neighbourhood = _neighbourhood(session, library_id, list({*file_ids, *targets}))
    conflicted = conflicted_ids(session, library_id, file_ids=neighbourhood)
    return judged(library_id, conflicted, ids)
