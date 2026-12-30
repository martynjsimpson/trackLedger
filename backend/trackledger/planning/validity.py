"""Why a proposal cannot be approved, as one set-based expression.

The one definition: lists, individual approval, bulk preview and bulk
confirmation use it (ADR-0033, ADR-0034). Joins rather than per-row ``EXISTS``,
which matters when a confirmation rechecks a whole library.

Every statement built on :func:`validity` must run after ``favour_hash_joins``,
even for one id: a move is judged against the whole library (ADR-0093).

Known gap: a third copy replaced by another in one analysis, leaving the count
equal, is not noticed until the next simulation (ADR-0038).
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import (
    Integer,
    String,
    Text,
    Uuid,
    and_,
    any_,
    bindparam,
    case,
    cast,
    exists,
    func,
    or_,
    select,
    text,
    true,
    union_all,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import aliased

from trackledger.enrichment.effective import effective_answers
from trackledger.persistence.analysis import (
    DeclinedValue,
    DuplicateGroup,
    DuplicateGroupMember,
    EvidenceMechanism,
    EvidenceStatus,
    FileEvidence,
    InheritanceIntent,
    InheritanceSuggestion,
    PairDecision,
    ReviewDecision,
)
from trackledger.persistence.catalogue import (
    File,
    FileRevision,
    FileState,
    Library,
    ParseStatus,
)
from trackledger.persistence.enrichment import MetadataDecision, MetadataRuleAnswer
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionDependency,
    ActionMove,
    ActionPolicy,
    ActionStatus,
    ActionType,
    ArtistMapping,
    EvidenceClass,
    Policy,
    PolicyKind,
    SimulationRun,
    Verdict,
)
from trackledger.planning.evaluate import EVALUATOR_VERSION

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.sql.selectable import Subquery

__all__ = ["BLOCKED_MEANING", "PROPOSES", "Blocked", "reserved_now", "validity"]


class Blocked(StrEnum):
    """In precedence order, except ``CONFLICTING``, which the conflict query decides."""

    NO_LONGER_CURRENT = "no_longer_current"
    SOURCE_CHANGED = "source_changed"
    RULES_CHANGED = "rules_changed"
    COPIES_CHANGED = "copies_changed"
    DECISION_CHANGED = "decision_changed"
    MOVE_FILE_CHANGED = "move_file_changed"
    TEMPLATE_CHANGED = "template_changed"
    TAGS_CHANGED = "tags_changed"
    MAY_BE_REMOVED = "may_be_removed"
    PLACES_CHANGED = "places_changed"
    DESTINATION_TAKEN = "destination_taken"
    CONFLICTING = "conflicting"


BLOCKED_MEANING: Final[dict[Blocked, str]] = {
    Blocked.NO_LONGER_CURRENT: "This proposal is no longer current.",
    Blocked.SOURCE_CHANGED: (
        "A file this rests on is new, has changed or has gone since the last simulation. "
        "Simulate again."
    ),
    Blocked.RULES_CHANGED: "The rules have changed since this was proposed. Simulate again.",
    Blocked.COPIES_CHANGED: (
        "The copies this rests on are not the ones the last simulation saw. Simulate again."
    ),
    Blocked.DECISION_CHANGED: (
        "You have made or withdrawn a decision about one of these files since the last "
        "simulation. Simulate again."
    ),
    Blocked.MOVE_FILE_CHANGED: (
        "This file has changed or gone since the move was planned. Preview and plan again."
    ),
    Blocked.TEMPLATE_CHANGED: (
        "The saved naming template has changed since this was planned. Preview and plan again."
    ),
    Blocked.TAGS_CHANGED: (
        "The approved tag changes for this file have changed since the move was planned. "
        "Preview and plan again."
    ),
    Blocked.MAY_BE_REMOVED: (
        "This file may be removed. Reject the removal to keep the file, or leave the move."
    ),
    Blocked.PLACES_CHANGED: (
        "The folders TrackLedger leaves alone have changed. Preview and plan again."
    ),
    Blocked.DESTINATION_TAKEN: (
        "Something else has this name, or a name too close to it. Preview and plan again."
    ),
    Blocked.CONFLICTING: (
        "It contradicts another proposal. Reject the other one, or choose this one."
    ),
}


def _declined_audio_changes(library_id: UUID) -> Any:
    """``(file_id, changed_at)``: files whose audio a decline was made or taken back for.

    A decline reaches every set holding its audio, not only the two copies it was
    made from (ADR-0091).
    """
    stamp = func.greatest(DeclinedValue.decided_at, DeclinedValue.revoked_at)
    # Nothing older than the oldest current proposal's simulation can block one,
    # and with nothing newer the joins below read nothing.
    since = (
        select(func.min(SimulationRun.started_at))
        .where(
            SimulationRun.library_id == library_id,
            exists().where(
                Action.last_run_id == SimulationRun.id,
                Action.status == ActionStatus.PROPOSED.value,
            ),
        )
        .scalar_subquery()
    )
    each = (
        select(func.unnest(DeclinedValue.audio).label("key"), stamp.label("changed_at"))
        .where(DeclinedValue.library_id == library_id, stamp > since)
        .subquery()
    )
    changed = (
        select(each.c.key, func.max(each.c.changed_at).label("changed_at"))
        .group_by(each.c.key)
        .cte()
        .prefix_with("MATERIALIZED")
    )
    # The two forms ``analysis.declines.audio_of`` gives a revision.
    heard = (
        select(File.id.label("file_id"), changed.c.changed_at)
        .select_from(changed)
        .join(
            FileEvidence,
            func.concat(
                FileEvidence.mechanism,
                ":",
                FileEvidence.comparison_domain,
                ":",
                FileEvidence.value,
            )
            == changed.c.key,
        )
        .join(File, File.current_revision_id == FileEvidence.revision_id)
        .where(
            FileEvidence.library_id == library_id,
            FileEvidence.status == EvidenceStatus.OK.value,
            FileEvidence.mechanism.in_(
                [EvidenceMechanism.PAYLOAD.value, EvidenceMechanism.DECODED.value]
            ),
        )
    )
    stored = (
        select(File.id.label("file_id"), changed.c.changed_at)
        .select_from(changed)
        .join(FileRevision, func.concat("bytes:sha256:", FileRevision.sha256) == changed.c.key)
        .join(File, File.current_revision_id == FileRevision.id)
        .where(
            File.library_id == library_id,
            FileRevision.parse_status != ParseStatus.UNREADABLE.value,
        )
    )
    return union_all(heard, stored).subquery().select()


def _decision_changes(library_id: UUID) -> Any:
    """``(file_id, changed_at)``: the latest review intent recorded about each file."""

    def latest(model: Any, column: Any, *where: Any) -> Any:
        stamp = model.decided_at
        if hasattr(model, "revoked_at"):
            stamp = func.greatest(model.decided_at, model.revoked_at)
        return select(column.label("file_id"), stamp.label("changed_at")).where(
            model.library_id == library_id, *where
        )

    answered = InheritanceSuggestion.intent != InheritanceIntent.PROPOSED.value
    every = union_all(
        latest(ReviewDecision, ReviewDecision.file_id),
        latest(PairDecision, PairDecision.file_a_id),
        latest(PairDecision, PairDecision.file_b_id),
        latest(InheritanceSuggestion, InheritanceSuggestion.target_file_id, answered),
        latest(InheritanceSuggestion, InheritanceSuggestion.source_file_id, answered),
        _declined_audio_changes(library_id),
    ).subquery()
    return (
        select(every.c.file_id, func.max(every.c.changed_at).label("changed_at"))
        .group_by(every.c.file_id)
        .cte()
    )


#: An answer that says something about what a proposal may hold: a typed value or
#: a lock, or an accepted match with fields chosen from it.
PROPOSES: Final = or_(
    MetadataDecision.kind == "field", func.jsonb_array_length(MetadataDecision.fields) > 0
)


def _answer_changes(library_id: UUID) -> Any:
    """``(file_id, changed_at)``: the latest such answer about each file.

    Only the file's own tag proposals depend on it: joined to every proposal of a
    set it would hold up removals that have nothing to do with tags (ADR-0060).
    """
    stamp = func.greatest(MetadataDecision.decided_at, MetadataDecision.revoked_at)
    ruled = MetadataRuleAnswer
    every = union_all(
        select(MetadataDecision.file_id, stamp.label("changed_at")).where(
            MetadataDecision.library_id == library_id, PROPOSES
        ),
        select(ruled.file_id, ruled.created_at).where(
            ruled.library_id == library_id, func.jsonb_array_length(ruled.fields) > 0
        ),
    ).subquery()
    return (
        select(every.c.file_id, func.max(every.c.changed_at).label("changed_at"))
        .group_by(every.c.file_id)
        .cte()
    )


def _cover_changes(library_id: UUID) -> Any:
    """``(file_id, changed_at)``: the latest answer about each file's cover.

    Only the file's own artwork proposals depend on it.
    """
    stamp = func.greatest(MetadataDecision.decided_at, MetadataDecision.revoked_at)
    return (
        select(MetadataDecision.file_id, func.max(stamp).label("changed_at"))
        .where(MetadataDecision.library_id == library_id, MetadataDecision.kind == "cover")
        .group_by(MetadataDecision.file_id)
        .cte()
    )


def _unaccepted(library_id: UUID, scope: list[Any]) -> Any:
    """Proposals resting on a match or release that is no longer the file's (ADR-0080)."""
    match_of, release_of = Action.evidence["match"], Action.evidence["match"]["release"]
    named = (
        select(
            Action.id.label("action_id"),
            Action.target_file_id.label("file_id"),
            Action.target_revision_id.label("revision_id"),
            match_of["recording_id"].astext.label("recording_id"),
            release_of["release_id"].astext.label("release_id"),
        )
        .where(
            *scope, Action.status == ActionStatus.PROPOSED.value, Action.evidence.has_key("match")
        )
        .cte()
        .prefix_with("MATERIALIZED")
    )
    answers = select(effective_answers(library_id)).cte().prefix_with("MATERIALIZED")
    match, album = answers.alias(), answers.alias()

    def about(source: Any, kind: str) -> Any:
        return and_(
            source.c.file_id == named.c.file_id,
            source.c.revision_id == named.c.revision_id,
            source.c.kind == kind,
        )

    return (
        select(named.c.action_id)
        .outerjoin(match, about(match, "match"))
        .outerjoin(album, about(album, "album"))
        .where(
            or_(
                cast(match.c.recording_id, String).is_distinct_from(named.c.recording_id),
                and_(
                    named.c.release_id.is_not(None),
                    or_(
                        cast(album.c.release_id, String).is_distinct_from(named.c.release_id),
                        album.c.recording_id.is_distinct_from(match.c.recording_id),
                    ),
                ),
            )
        )
        .cte()
    )


def _copies(library_id: UUID, scope: list[Any], changes: Any) -> Any:
    """The whole set each proposal was drawn from, judged once per distinct set.

    ``(run_id, keys, was, changed, moved, decided)``. Pair keys are left to the
    decision check. ``sets`` and ``named`` must stay materialised: expanding the
    keys and joining in one step loops over the whole library.
    """
    keys = Action.evidence["group_keys"]
    sets = (
        select(
            Action.last_run_id.label("run_id"),
            keys.label("keys"),
            cast(Action.evidence["member_count"].astext, Integer).label("was"),
        )
        .where(
            *scope,
            Action.status == ActionStatus.PROPOSED.value,
            Action.evidence.has_key("group_keys"),
        )
        .distinct()
        .cte()
        .prefix_with("MATERIALIZED")
    )
    element = func.jsonb_array_elements_text(sets.c["keys"]).table_valued("value")
    named = (
        select(sets.c.run_id, sets.c["keys"], sets.c.was, element.c.value.label("key"))
        .select_from(sets)
        .join(element, true())
        .where(~element.c.value.startswith("pair:", autoescape=True))
        .cte()
        .prefix_with("MATERIALIZED")
    )
    identity = (named.c.run_id, named.c["keys"], named.c.was)
    found = (
        select(*identity, DuplicateGroup.id.label("group_id"))
        .select_from(named)
        .outerjoin(
            DuplicateGroup,
            and_(DuplicateGroup.library_id == library_id, DuplicateGroup.group_key == named.c.key),
        )
        .cte()
    )
    copies = (
        select(
            found.c.run_id,
            found.c["keys"],
            found.c.was,
            DuplicateGroupMember.file_id,
            DuplicateGroupMember.revision_id,
        )
        .join(DuplicateGroupMember, DuplicateGroupMember.group_id == found.c.group_id)
        .distinct()
        .cte()
        .prefix_with("MATERIALIZED")
    )

    def per_set(source: Any) -> tuple[Any, Any, Any]:
        return source.c.run_id, source.c["keys"], source.c.was

    vanished = select(*per_set(found)).where(found.c.group_id.is_(None))
    miscounted = (
        select(*per_set(copies)).group_by(*per_set(copies)).having(func.count() != copies.c.was)
    )
    # A copy that now also belongs to a group the proposal never named.
    elsewhere = (
        select(*per_set(copies))
        .join(DuplicateGroupMember, DuplicateGroupMember.file_id == copies.c.file_id)
        .join(DuplicateGroup, DuplicateGroup.id == DuplicateGroupMember.group_id)
        .where(
            DuplicateGroup.library_id == library_id,
            ~copies.c["keys"].has_key(DuplicateGroup.group_key),
        )
    )
    changed = union_all(vanished, miscounted, elsewhere).subquery()
    changed_sets = select(*per_set(changed)).distinct().cte()

    states = (
        select(
            *per_set(copies),
            func.bool_or(
                or_(
                    File.state != FileState.PRESENT.value,
                    File.current_revision_id.is_distinct_from(copies.c.revision_id),
                    FileRevision.observed_at > SimulationRun.started_at,
                )
            ).label("moved"),
            func.bool_or(changes.c.changed_at > SimulationRun.started_at).label("decided"),
        )
        .select_from(copies)
        .join(File, File.id == copies.c.file_id)
        .join(FileRevision, FileRevision.id == copies.c.revision_id)
        .join(SimulationRun, SimulationRun.id == copies.c.run_id)
        .outerjoin(changes, changes.c.file_id == copies.c.file_id)
        .group_by(*per_set(copies))
        .cte()
    )

    every = select(*per_set(named)).distinct().cte()

    def matches(other: Any) -> Any:
        return and_(
            other.c.run_id == every.c.run_id,
            other.c["keys"] == every.c["keys"],
            other.c.was == every.c.was,
        )

    return (
        select(
            *per_set(every),
            changed_sets.c.run_id.is_not(None).label("changed"),
            states.c.moved,
            states.c.decided,
        )
        .select_from(every)
        .outerjoin(changed_sets, matches(changed_sets))
        .outerjoin(states, matches(states))
        .cte()
    )


def _renamed_since(library_id: UUID, scope: list[Any]) -> Any:
    """Proposals of a chosen name whose mapping, or track's match, has changed since."""
    identity = func.jsonb_array_elements_text(Action.evidence["artists"]).table_valued("value")
    # Expanded first, and materialised, as ``sources`` is.
    named = (
        select(
            Action.id.label("action_id"),
            Action.last_run_id.label("run_id"),
            Action.target_file_id.label("file_id"),
            identity.c.value.label("identity"),
        )
        .select_from(Action)
        .join(identity, true())
        .where(*scope, Action.evidence_class == EvidenceClass.ARTIST_MAPPING.value)
        .cte()
        .prefix_with("MATERIALIZED")
    )
    mapped = (
        select(named.c.action_id)
        .join(SimulationRun, SimulationRun.id == named.c.run_id)
        .join(
            ArtistMapping,
            and_(
                ArtistMapping.library_id == library_id,
                func.concat(ArtistMapping.provider, ":", cast(ArtistMapping.artist_id, String))
                == named.c.identity,
            ),
        )
        .where(
            func.greatest(ArtistMapping.decided_at, ArtistMapping.revoked_at)
            > SimulationRun.started_at
        )
    )
    # A match with no fields chosen is still what says who the artist is.
    rematched = (
        select(named.c.action_id)
        .join(SimulationRun, SimulationRun.id == named.c.run_id)
        .join(
            MetadataDecision,
            and_(MetadataDecision.file_id == named.c.file_id, MetadataDecision.kind == "match"),
        )
        .where(
            func.greatest(MetadataDecision.decided_at, MetadataDecision.revoked_at)
            > SimulationRun.started_at
        )
    )
    ruled = (
        select(named.c.action_id)
        .join(SimulationRun, SimulationRun.id == named.c.run_id)
        .join(
            MetadataRuleAnswer,
            and_(MetadataRuleAnswer.file_id == named.c.file_id, MetadataRuleAnswer.kind == "match"),
        )
        .where(MetadataRuleAnswer.created_at > SimulationRun.started_at)
    )
    changed = union_all(mapped, rematched, ruled).subquery()
    return select(changed.c.action_id).distinct().cte()


def not_rejected(action_id: Any) -> Any:
    return ~exists().where(
        ActionDecision.action_id == action_id,
        ActionDecision.revoked_at.is_(None),
        ActionDecision.verdict == Verdict.REJECTED.value,
    )


def _moves(library_id: UUID, scope: list[Any]) -> Any:
    """``(action_id, based_at, template, tags, removed, places, taken)`` per move in scope.

    A rejected move holds nothing. Every CTE but ``asked``, ``used`` and ``now``
    covers the library whatever the scope, since any file can be in the way.
    """
    proposed = ActionStatus.PROPOSED.value
    move, tag = ActionType.MOVE_FILE.value, ActionType.SET_TAG_FIELDS.value
    removal = ActionType.QUARANTINE_FILE.value
    here = (File.library_id == library_id, File.state != FileState.MISSING.value)

    asked = (
        select(Action.id.label("action_id"), Action.target_file_id.label("file_id"))
        .where(*scope, Action.type == move, Action.status == proposed)
        .cte()
        .prefix_with("MATERIALIZED")
    )
    # So that a library with no move in scope reads none of what follows.
    any_move = exists(select(asked.c.action_id))
    planned = (
        select(
            Action.id.label("action_id"),
            Action.target_file_id.label("file_id"),
            ActionMove.place_key,
            ActionMove.folder_keys,
            ActionMove.folders,
        )
        .join(ActionMove, ActionMove.action_id == Action.id)
        .where(
            Action.library_id == library_id,
            Action.type == move,
            Action.status == proposed,
            not_rejected(Action.id),
            any_move,
        )
        .cte()
        .prefix_with("MATERIALIZED")
    )
    #: Moves and removals that would take a file from where it is.
    going = (
        select(Action.id.label("action_id"), Action.target_file_id.label("file_id"), Action.type)
        .where(
            Action.library_id == library_id,
            Action.type.in_((move, removal)),
            Action.status == proposed,
            not_rejected(Action.id),
            any_move,
        )
        .cte()
        .prefix_with("MATERIALIZED")
    )

    held = (
        select(File.id.label("file_id"), File.normalised_path.label("key"))
        .where(*here, any_move)
        .cte()
        .prefix_with("MATERIALIZED")
    )
    present = (
        select(
            func.regexp_replace(File.relative_path, "/?[^/]*$", "").label("spelling"),
            func.regexp_replace(File.normalised_path, "/?[^/]*$", "").label("key"),
            func.bool_or(File.id.not_in(select(going.c.file_id))).label("stays"),
        )
        .where(*here, any_move)
        .group_by(text("1"), text("2"))
        .cte()
        .prefix_with("MATERIALIZED")
    )
    levels = select(
        present,
        func.generate_series(1, func.cardinality(func.string_to_array(present.c.key, "/"))).label(
            "n"
        ),
    ).subquery()

    def upto(column: Any) -> Any:
        parts = func.string_to_array(column, "/", type_=ARRAY(Text))
        return func.array_to_string(parts[1 : levels.c.n], "/")

    wanted = (
        func.unnest(planned.c.folder_keys, planned.c.folders)
        .table_valued("key", "spelling")
        .render_derived(name="wanted")
    )
    # Every folder in use or that a move would make, under its key.
    folder = (
        union_all(
            select(
                upto(levels.c.key).label("key"),
                upto(levels.c.spelling).label("spelling"),
                levels.c.stays,
            ),
            select(wanted.c.key, wanted.c.spelling, true())
            .select_from(planned)
            .join(wanted, true()),
        )
        .cte()
        .prefix_with("MATERIALIZED")
    )
    two_spellings = (
        select(folder.c.key)
        .where(folder.c.stays)
        .group_by(folder.c.key)
        .having(func.min(folder.c.spelling) != func.max(folder.c.spelling))
    )
    folder_keys = select(folder.c.key)
    bad = (
        union_all(
            two_spellings,
            select(held.c.key).where(held.c.key.in_(folder_keys)),
            select(planned.c.place_key).where(planned.c.place_key.in_(folder_keys)),
        )
        .cte()
        .prefix_with("MATERIALIZED")
    )
    mine = select(planned.c.action_id, func.unnest(planned.c.folder_keys).label("key")).subquery()
    # A file in a move's place does not count where the move waits for it to leave.
    emptied = (
        select(ActionDependency.successor_id.label("action_id"), going.c.file_id)
        .join(going, going.c.action_id == ActionDependency.predecessor_id)
        .subquery()
    )
    shared = (
        select(planned.c.place_key)
        .group_by(planned.c.place_key)
        .having(func.count() > 1)
        .subquery()
    )
    taken = union_all(
        select(planned.c.action_id)
        .join(
            held,
            and_(held.c.key == planned.c.place_key, held.c.file_id != planned.c.file_id),
        )
        .outerjoin(
            emptied,
            and_(
                emptied.c.action_id == planned.c.action_id,
                emptied.c.file_id == held.c.file_id,
            ),
        )
        .where(emptied.c.file_id.is_(None)),
        select(planned.c.action_id).join(shared, shared.c.place_key == planned.c.place_key),
        select(planned.c.action_id).join(bad, bad.c.key == planned.c.place_key),
        select(mine.c.action_id).join(bad, bad.c.key == mine.c.key),
    ).cte()

    # The tag approvals each path was worked out from, against those there are now.
    target = aliased(Action)
    used = (
        select(ActionDependency.successor_id.label("action_id"), target.id.label("tag_id"))
        .join(target, target.id == ActionDependency.predecessor_id)
        .join(asked, asked.c.action_id == ActionDependency.successor_id)
        .where(target.type == tag)
        .cte()
        .prefix_with("MATERIALIZED")
    )
    now = (
        select(asked.c.action_id, target.id.label("tag_id"))
        .join(target, target.target_file_id == asked.c.file_id)
        .join(
            ActionDecision,
            and_(
                ActionDecision.action_id == target.id,
                ActionDecision.revoked_at.is_(None),
                ActionDecision.verdict == Verdict.APPROVED.value,
            ),
        )
        .where(target.library_id == library_id, target.type == tag, target.status == proposed)
        .cte()
        .prefix_with("MATERIALIZED")
    )
    differs = (
        select(func.coalesce(used.c.action_id, now.c.action_id).label("action_id"))
        .select_from(used)
        .join(
            now,
            and_(now.c.action_id == used.c.action_id, now.c.tag_id == used.c.tag_id),
            full=True,
        )
        .where(or_(used.c.tag_id.is_(None), now.c.tag_id.is_(None)))
        .distinct()
        .cte()
    )
    newest = (
        select(func.max(Policy.version))
        .where(Policy.library_id == library_id, Policy.kind == PolicyKind.PATH_NAMING.value)
        .scalar_subquery()
    )
    old = (
        select(ActionPolicy.action_id)
        .join(Policy, Policy.id == ActionPolicy.policy_id)
        .join(asked, asked.c.action_id == ActionPolicy.action_id)
        .where(
            Policy.library_id == library_id,
            Policy.kind == PolicyKind.PATH_NAMING.value,
            Policy.version < newest,
        )
        .distinct()
        .cte()
    )
    removals = select(going.c.file_id).where(going.c.type == removal).distinct().cte()
    found = select(taken.c.action_id).distinct().cte()
    return (
        select(
            Action.id.label("action_id"),
            ActionMove.based_at,
            old.c.action_id.is_not(None).label("template"),
            differs.c.action_id.is_not(None).label("tags"),
            removals.c.file_id.is_not(None).label("removed"),
            (ActionMove.reserved != reserved_now(library_id)).label("places"),
            found.c.action_id.is_not(None).label("taken"),
        )
        .join(ActionMove, ActionMove.action_id == Action.id)
        .outerjoin(old, old.c.action_id == Action.id)
        .outerjoin(differs, differs.c.action_id == Action.id)
        .outerjoin(removals, removals.c.file_id == Action.target_file_id)
        .outerjoin(found, found.c.action_id == Action.id)
        .where(*scope, Action.type == move)
        .cte()
    )


def reserved_now(library_id: UUID) -> Any:
    """The library's reserved places, as stored beside a move."""
    return (
        select(
            func.jsonb_build_object(
                "quarantine",
                Library.quarantine_path,
                "previous",
                Library.previous_quarantine_paths,
                "exclusions",
                Library.exclusions,
            )
        )
        .where(Library.id == library_id)
        .scalar_subquery()
    )


def in_scope(column: Any, action_ids: Any) -> Any:
    """``column`` among ``action_ids``: one array parameter for a list, however long."""
    if isinstance(action_ids, (list, set, tuple)):
        return column == any_(
            bindparam(None, list(action_ids), type_=ARRAY(Uuid(as_uuid=True)), unique=True)
        )
    return column.in_(action_ids)


def validity(library_id: UUID, action_ids: Any | None = None) -> Subquery:
    """``(action_id, code)`` for published proposals; ``code`` is NULL when approvable.

    ``action_ids`` narrows it: a short list, or a ``select`` of ids for a long one,
    which a list of bound parameters could not carry.
    """
    scope = [Action.library_id == library_id, Action.status != ActionStatus.DRAFT.value]
    if action_ids is not None:
        scope.append(in_scope(Action.id, action_ids))

    # Every copy a tag or artwork proposal drew from, not only its counterpart.
    source = func.jsonb_each_text(Action.evidence["source_revisions"]).table_valued("key", "value")
    # Expanded first, and materialised: joined in one step it loops over everything.
    sources = (
        select(
            Action.id.label("action_id"),
            Action.last_run_id.label("run_id"),
            cast(source.c.key, Uuid).label("file_id"),
            cast(source.c.value, Uuid).label("revision_id"),
        )
        .select_from(Action)
        .join(source, true())
        .where(
            *scope,
            Action.type != ActionType.QUARANTINE_FILE.value,
            Action.evidence.has_key("source_revisions"),
        )
        .cte()
        .prefix_with("MATERIALIZED")
    )
    source_file, source_revision = aliased(File), aliased(FileRevision)
    moved_source = (
        select(sources.c.action_id)
        .join(SimulationRun, SimulationRun.id == sources.c.run_id)
        .join(source_file, source_file.id == sources.c.file_id)
        .join(source_revision, source_revision.id == sources.c.revision_id)
        .where(
            or_(
                source_file.state != FileState.PRESENT.value,
                source_file.current_revision_id.is_distinct_from(source_revision.id),
                source_revision.observed_at > SimulationRun.started_at,
            ),
        )
        .distinct()
        .cte()
    )

    highest = (
        select(Policy.kind, func.max(Policy.version).label("version"))
        .where(Policy.library_id == library_id)
        .group_by(Policy.kind)
        .subquery()
    )
    old_rules = (
        select(ActionPolicy.action_id)
        .join(Policy, Policy.id == ActionPolicy.policy_id)
        .join(highest, highest.c.kind == Policy.kind)
        .join(Action, Action.id == ActionPolicy.action_id)
        .where(*scope, Policy.version < highest.c.version)
        .distinct()
        .cte()
    )

    changes = _decision_changes(library_id)
    target_change, counterpart_change = changes.alias(), changes.alias()
    target, counterpart = aliased(File), aliased(File)
    target_revision, counterpart_revision = aliased(FileRevision), aliased(FileRevision)
    present = FileState.PRESENT.value
    copies = _copies(library_id, scope, changes)
    answers = _answer_changes(library_id)
    covers = _cover_changes(library_id)
    renamed = _renamed_since(library_id, scope)
    unaccepted = _unaccepted(library_id, scope)
    moves = _moves(library_id, scope)

    code = case(
        (Action.status != ActionStatus.PROPOSED.value, Blocked.NO_LONGER_CURRENT.value),
        # A move rests on none of what follows, so no later branch may judge it.
        (
            Action.type == ActionType.MOVE_FILE.value,
            case(
                (
                    or_(
                        moves.c.action_id.is_(None),
                        target.state != present,
                        target.current_revision_id.is_distinct_from(Action.target_revision_id),
                        target_revision.observed_at > moves.c.based_at,
                    ),
                    Blocked.MOVE_FILE_CHANGED.value,
                ),
                (moves.c.template, Blocked.TEMPLATE_CHANGED.value),
                (moves.c.tags, Blocked.TAGS_CHANGED.value),
                (moves.c.removed, Blocked.MAY_BE_REMOVED.value),
                (moves.c.places, Blocked.PLACES_CHANGED.value),
                (moves.c.taken, Blocked.DESTINATION_TAKEN.value),
            ),
        ),
        (
            or_(
                target.state != present,
                counterpart.state != present,
                target.current_revision_id.is_distinct_from(Action.target_revision_id),
                counterpart.current_revision_id.is_distinct_from(Action.counterpart_revision_id),
                target_revision.observed_at > SimulationRun.started_at,
                counterpart_revision.observed_at > SimulationRun.started_at,
                moved_source.c.action_id.is_not(None),
                copies.c.moved,
            ),
            Blocked.SOURCE_CHANGED.value,
        ),
        (
            or_(
                old_rules.c.action_id.is_not(None),
                SimulationRun.evaluator_version != EVALUATOR_VERSION,
            ),
            Blocked.RULES_CHANGED.value,
        ),
        (copies.c.changed, Blocked.COPIES_CHANGED.value),
        (
            or_(
                target_change.c.changed_at > SimulationRun.started_at,
                counterpart_change.c.changed_at > SimulationRun.started_at,
                copies.c.decided,
                answers.c.changed_at > SimulationRun.started_at,
                covers.c.changed_at > SimulationRun.started_at,
                renamed.c.action_id.is_not(None),
                unaccepted.c.action_id.is_not(None),
            ),
            Blocked.DECISION_CHANGED.value,
        ),
    )
    return (
        select(Action.id.label("action_id"), code.label("code"))
        .select_from(Action)
        .outerjoin(SimulationRun, SimulationRun.id == Action.last_run_id)
        .join(target, target.id == Action.target_file_id)
        .join(counterpart, counterpart.id == Action.counterpart_file_id)
        .join(target_revision, target_revision.id == Action.target_revision_id)
        .join(counterpart_revision, counterpart_revision.id == Action.counterpart_revision_id)
        .outerjoin(moved_source, moved_source.c.action_id == Action.id)
        .outerjoin(old_rules, old_rules.c.action_id == Action.id)
        .outerjoin(moves, moves.c.action_id == Action.id)
        .outerjoin(renamed, renamed.c.action_id == Action.id)
        .outerjoin(unaccepted, unaccepted.c.action_id == Action.id)
        .outerjoin(target_change, target_change.c.file_id == Action.target_file_id)
        .outerjoin(counterpart_change, counterpart_change.c.file_id == Action.counterpart_file_id)
        .outerjoin(
            answers,
            and_(
                answers.c.file_id == Action.target_file_id,
                Action.type == ActionType.SET_TAG_FIELDS.value,
            ),
        )
        .outerjoin(
            covers,
            and_(
                covers.c.file_id == Action.target_file_id,
                Action.type == ActionType.SET_ARTWORK.value,
            ),
        )
        .outerjoin(
            copies,
            and_(
                copies.c.run_id == Action.last_run_id,
                copies.c["keys"] == Action.evidence["group_keys"],
                copies.c.was == cast(Action.evidence["member_count"].astext, Integer),
            ),
        )
        .where(*scope)
        .subquery("validity")
    )
