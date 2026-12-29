"""Running a simulation: load facts, evaluate, write drafts, publish.

The library reservation is held throughout and every transaction is bounded
(ADR-0032). Nothing here reads the music mount or starts a process, so no
transaction can span either.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import aliased

from trackledger.analysis import reservations
from trackledger.analysis.keeper import KeeperCandidate
from trackledger.analysis.review import lock_review, pair_group_key
from trackledger.enrichment.matching import credit
from trackledger.logging import get_logger
from trackledger.persistence.analysis import (
    DuplicateGroup,
    DuplicateGroupMember,
    InheritanceIntent,
    InheritanceSuggestion,
    OperationKind,
    PairDecision,
    PairVerdict,
    ReviewDecision,
)
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import (
    Asset,
    File,
    FileArtwork,
    FileKind,
    FileRevision,
    FileState,
    FileTags,
)
from trackledger.persistence.enrichment import MetadataDecision
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionDependency,
    ActionPolicy,
    ActionStatus,
    PolicyKind,
    SimulationRun,
    SimulationStatus,
    StaleReason,
    Verdict,
)
from trackledger.planning import evaluate
from trackledger.planning.answers import Answers, Match, MatchField, Release, answer_proposals
from trackledger.planning.conflicts import conflict_counts, favour_hash_joins, is_one_of
from trackledger.planning.policies import load_current
from trackledger.providers.musicbrainz import release_url

if TYPE_CHECKING:
    from sqlalchemy import Select
    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.config import Settings

__all__ = [
    "ProposalLimitError",
    "SimulationResult",
    "evaluation_units",
    "load_units",
    "run_simulation",
]

_logger = get_logger(__name__)

#: Rows per bulk statement, comfortably under the driver's parameter limit.
_CHUNK = 1000
_EXAMPLES = 20
_TAGS = (
    "artist",
    "title",
    "album",
    "album_artist",
    "genre",
    "year",
    "track_number",
    "disc_number",
    "comment",
    "bpm",
    "musical_key",
)


class ProposalLimitError(RuntimeError):
    """The run would exceed the configured number of proposals."""


@dataclass(slots=True)
class SimulationResult:
    run_id: UUID
    status: SimulationStatus
    counters: dict[str, int] = field(default_factory=dict)


def _chunks(items: Sequence[Any], size: int = _CHUNK) -> Iterator[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


# ---------------------------------------------------------------------------
# Units and facts
# ---------------------------------------------------------------------------


def evaluation_units(session: Session, library_id: UUID) -> list[list[UUID]]:
    """File ids, split so that everything sharing a group or pair is together.

    A batching boundary only: it never means the files are copies of each other.
    """
    parent: dict[UUID, UUID] = {}

    def find(node: UUID) -> UUID:
        while parent.setdefault(node, node) != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def join(a: UUID, b: UUID) -> None:
        parent[find(a)] = find(b)

    first_of_group: dict[UUID, UUID] = {}
    for group_id, file_id in session.execute(
        select(DuplicateGroupMember.group_id, DuplicateGroupMember.file_id)
        .join(DuplicateGroup, DuplicateGroup.id == DuplicateGroupMember.group_id)
        .where(DuplicateGroup.library_id == library_id)
    ):
        join(file_id, first_of_group.setdefault(group_id, file_id))
    for a, b in session.execute(
        select(PairDecision.file_a_id, PairDecision.file_b_id).where(
            PairDecision.library_id == library_id,
            PairDecision.verdict == PairVerdict.EQUIVALENT.value,
            PairDecision.revoked_at.is_(None),
            PairDecision.file_a_id != PairDecision.file_b_id,
        )
    ):
        join(a, b)

    units: dict[UUID, list[UUID]] = {}
    for file_id in sorted(parent):
        units.setdefault(find(file_id), []).append(file_id)
    return sorted(units.values(), key=lambda files: files[0])


def _members(session: Session, revision_ids: list[UUID]) -> dict[UUID, evaluate.Member]:
    artwork: dict[UUID, list[evaluate.Artwork]] = {}
    members: dict[UUID, evaluate.Member] = {}
    for chunk in _chunks(revision_ids, 10_000):
        for row in session.execute(
            select(
                FileArtwork.revision_id,
                Asset.sha256,
                FileArtwork.picture_type,
                FileArtwork.position,
                Asset.width,
                Asset.height,
                Asset.size_bytes,
            )
            .join(Asset, Asset.sha256 == FileArtwork.asset_sha256)
            .where(FileArtwork.revision_id.in_(chunk))
            .order_by(FileArtwork.position)
        ):
            artwork.setdefault(row.revision_id, []).append(
                evaluate.Artwork(
                    sha256=row.sha256,
                    picture_type=row.picture_type,
                    position=row.position,
                    width=row.width,
                    height=row.height,
                    size_bytes=row.size_bytes,
                )
            )

        # Columns, not entities: raw_frames is large and never consulted.
        for found in session.execute(
            select(
                File.id.label("file_id"),
                File.relative_path,
                File.state,
                File.kind,
                File.current_revision_id,
                FileRevision.id.label("revision_id"),
                FileRevision.size_bytes,
                FileRevision.sha256,
                FileRevision.parse_status,
                FileRevision.container,
                FileRevision.audio_codec,
                FileRevision.lossless,
                FileRevision.bit_depth,
                FileRevision.bitrate_bps,
                FileRevision.bitrate_source,
                FileRevision.sample_rate_hz,
                FileRevision.channels,
                FileRevision.duration_seconds,
                *(getattr(FileTags, name) for name in _TAGS),
            )
            .join(File, File.id == FileRevision.file_id)
            .outerjoin(FileTags, FileTags.revision_id == FileRevision.id)
            .where(FileRevision.id.in_(chunk))
        ):
            images = tuple(artwork.get(found.revision_id, ()))
            candidate = KeeperCandidate(
                file_id=found.file_id,
                revision_id=found.revision_id,
                relative_path=found.relative_path,
                size_bytes=found.size_bytes,
                sha256=found.sha256,
                parse_status=found.parse_status,
                container=found.container,
                audio_codec=found.audio_codec,
                lossless=found.lossless,
                bit_depth=found.bit_depth,
                bitrate_bps=found.bitrate_bps,
                bitrate_source=found.bitrate_source,
                sample_rate_hz=found.sample_rate_hz,
                channels=found.channels,
                duration_seconds=found.duration_seconds,
                tags={name: getattr(found, name) for name in _TAGS},
                artwork_count=len(images),
                artwork_pixels=max(((i.width or 0) * (i.height or 0) for i in images), default=0),
                artwork_bytes=max((i.size_bytes for i in images), default=0),
            )
            members[found.revision_id] = evaluate.Member(
                candidate=candidate,
                state=found.state,
                kind=found.kind,
                current_revision_id=found.current_revision_id,
                artwork=images,
            )
    return members


def load_units(
    session: Session, library_id: UUID, units: Sequence[Sequence[UUID]]
) -> list[evaluate.Unit]:
    """The facts for several units, with a fixed number of queries."""
    unit_of = {file_id: index for index, files in enumerate(units) for file_id in files}
    file_ids = list(unit_of)

    groups: list[dict[str, tuple[str, list[tuple[UUID, UUID]]]]] = [{} for _ in units]
    pairs: list[list[evaluate.EquivalentPair]] = [[] for _ in units]
    distinct: list[list[tuple[UUID, UUID]]] = [[] for _ in units]
    decisions: list[list[evaluate.Decision]] = [[] for _ in units]
    suggestions: list[list[evaluate.Suggestion]] = [[] for _ in units]
    revisions: set[UUID] = set()

    for chunk in _chunks(file_ids, 10_000):
        for key, relation, file_id, revision_id in session.execute(
            select(
                DuplicateGroup.group_key,
                DuplicateGroup.relation,
                DuplicateGroupMember.file_id,
                DuplicateGroupMember.revision_id,
            )
            .join(DuplicateGroup, DuplicateGroup.id == DuplicateGroupMember.group_id)
            .where(DuplicateGroup.library_id == library_id, DuplicateGroupMember.file_id.in_(chunk))
            .order_by(DuplicateGroup.group_key, DuplicateGroupMember.file_id)
        ):
            found = groups[unit_of[file_id]].setdefault(key, (relation, []))
            found[1].append((file_id, revision_id))
            revisions.add(revision_id)

        # By file_a only, so a pair is read once even when the files are chunked.
        for row in session.execute(
            select(
                PairDecision.file_a_id,
                PairDecision.revision_a_id,
                PairDecision.file_b_id,
                PairDecision.revision_b_id,
                PairDecision.verdict,
                PairDecision.automatic,
            ).where(
                PairDecision.library_id == library_id,
                PairDecision.revoked_at.is_(None),
                PairDecision.file_a_id != PairDecision.file_b_id,
                PairDecision.file_a_id.in_(chunk),
            )
        ):
            a, revision_a, b, revision_b, verdict, automatic = row
            index = unit_of[a]
            # A pair recorded after the units were drawn may straddle two.
            if unit_of.get(b) != index:
                continue
            if verdict == PairVerdict.DISTINCT.value:
                distinct[index].append((revision_a, revision_b))
                continue
            pairs[index].append(
                evaluate.EquivalentPair(
                    key=pair_group_key(revision_a, revision_b),
                    automatic=bool(automatic),
                    members=((a, revision_a), (b, revision_b)),
                )
            )
            revisions.update((revision_a, revision_b))

        for decision in session.execute(
            select(
                ReviewDecision.group_key,
                ReviewDecision.file_id,
                ReviewDecision.revision_id,
                ReviewDecision.disposition,
                ReviewDecision.source,
            ).where(
                ReviewDecision.library_id == library_id,
                ReviewDecision.revoked_at.is_(None),
                ReviewDecision.file_id.in_(chunk),
            )
        ):
            decisions[unit_of[decision.file_id]].append(evaluate.Decision(*decision))

        for suggestion in session.execute(
            select(
                InheritanceSuggestion.target_file_id,
                InheritanceSuggestion.target_revision_id,
                InheritanceSuggestion.source_file_id,
                InheritanceSuggestion.source_revision_id,
                InheritanceSuggestion.field,
                InheritanceSuggestion.proposed_value,
                InheritanceSuggestion.proposed_asset_sha256,
                InheritanceSuggestion.intent,
            )
            .where(
                InheritanceSuggestion.library_id == library_id,
                InheritanceSuggestion.intent != InheritanceIntent.PROPOSED.value,
                InheritanceSuggestion.target_file_id.in_(chunk),
            )
            .order_by(InheritanceSuggestion.group_key, InheritanceSuggestion.field)
        ):
            suggestions[unit_of[suggestion.target_file_id]].append(evaluate.Suggestion(*suggestion))

    members = _members(session, sorted(revisions))
    answers: list[dict[UUID, Answers]] = [{} for _ in units]
    for file_id, answer in load_answers(session, library_id, file_ids).items():
        answers[unit_of[file_id]][file_id] = answer
    by_unit: list[dict[UUID, evaluate.Member]] = [{} for _ in units]
    for revision_id, member in members.items():
        by_unit[unit_of[member.candidate.file_id]][revision_id] = member

    return [
        evaluate.Unit(
            members=by_unit[index],
            groups=tuple(
                evaluate.EqualityGroup(key, relation, tuple(found))
                for key, (relation, found) in groups[index].items()
            ),
            pairs=tuple(pairs[index]),
            distinct=tuple(distinct[index]),
            decisions=tuple(decisions[index]),
            suggestions=tuple(suggestions[index]),
            answers=answers[index],
        )
        for index in range(len(units))
    ]


# ---------------------------------------------------------------------------
# The owner's answers
# ---------------------------------------------------------------------------


def _answered(library_id: UUID, *columns: Any) -> Select[*tuple[Any, ...]]:
    """Active answers about files a simulation can propose changes to."""
    return (
        select(*columns)
        .select_from(MetadataDecision)
        .join(File, File.id == MetadataDecision.file_id)
        .where(
            MetadataDecision.library_id == library_id,
            MetadataDecision.revoked_at.is_(None),
            File.state == FileState.PRESENT.value,
            File.kind == FileKind.AUDIO_SUPPORTED.value,
        )
    )


def load_answers(session: Session, library_id: UUID, file_ids: list[UUID]) -> dict[UUID, Answers]:
    """What counts now of the owner's answers about ``file_ids``.

    A lock always does; a match or a typed value only while the file is at the
    revision it was given for (ADR-0059).
    """
    decision = MetadataDecision
    current = decision.revision_id == File.current_revision_id
    found: dict[UUID, list[Any]] = {}
    for chunk in _chunks(file_ids, 10_000):
        for row in session.execute(
            _answered(
                library_id,
                decision.file_id,
                decision.kind,
                decision.subject,
                decision.provider,
                decision.recording_id,
                decision.release_id,
                decision.locked,
                decision.value,
                decision.fields,
                decision.snapshot,
                File.current_revision_id,
                File.relative_path,
                *(getattr(FileTags, name) for name in _TAGS),
            )
            .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
            .where(
                decision.file_id.in_(chunk),
                or_(
                    decision.locked,
                    and_(current, decision.value.is_not(None)),
                    and_(current, func.jsonb_array_length(decision.fields) > 0),
                ),
            )
        ):
            found.setdefault(row.file_id, []).append(row)

    answers = {}
    for file_id, rows in found.items():
        first = rows[0]
        match = next(
            (
                Match(
                    provider=row.provider,
                    recording_id=str(row.recording_id),
                    title=row.snapshot["title"],
                    credit=credit(row.snapshot["artist_credit"]),
                    url=row.snapshot["url"],
                    fields=tuple(MatchField(**chosen) for chosen in row.fields),
                )
                for row in rows
                if row.kind == "match"
            ),
            None,
        )
        answers[file_id] = Answers(
            file_id=file_id,
            revision_id=first.current_revision_id,
            relative_path=first.relative_path,
            tags={name: getattr(first, name) for name in _TAGS},
            typed={row.subject: row.value for row in rows if row.value is not None},
            locked=frozenset(row.subject for row in rows if row.locked),
            match=match,
            release=next((_chosen_release(row) for row in rows if row.kind == "album"), None),
        )
    return answers


def _chosen_release(row: Any) -> Release:
    release, recording = row.snapshot, row.snapshot["recording"]
    return Release(
        provider=row.provider,
        recording_id=str(row.recording_id),
        release_id=str(row.release_id),
        title=release["title"],
        credit=release["credit"],
        url=release_url(row.release_id),
        recording_title=recording["title"],
        recording_credit=credit(recording["artist_credit"]),
        recording_url=recording["url"],
        reason=release["reason"],
        fields=tuple(MatchField(**chosen) for chosen in row.fields),
    )


def _files_with_answers(session: Session, library_id: UUID) -> list[UUID]:
    """Every file whose answers may propose something."""
    decision = MetadataDecision
    return list(
        session.scalars(
            _answered(library_id, decision.file_id)
            .where(
                decision.revision_id == File.current_revision_id,
                or_(
                    decision.value.is_not(None),
                    func.jsonb_array_length(decision.fields) > 0,
                ),
            )
            .distinct()
            .order_by(decision.file_id)
        )
    )


def _unused_answers(
    session: Session, library_id: UUID, in_units: list[UUID]
) -> Iterator[tuple[str, str]]:
    """What no unit could count, as ``(reason_code, example)``."""
    decision = MetadataDecision
    for file_id in session.scalars(
        _answered(library_id, decision.file_id)
        .where(
            decision.revision_id != File.current_revision_id,
            or_(decision.value.is_not(None), decision.recording_id.is_not(None)),
            decision.kind != "reject",
        )
        .order_by(decision.file_id)
    ):
        yield "accepted_answer_needs_another_look", f"file:{file_id}"
    suggestion = InheritanceSuggestion
    for row in session.execute(
        select(
            suggestion.target_file_id,
            suggestion.target_revision_id,
            suggestion.source_revision_id,
            suggestion.field,
            suggestion.proposed_value,
            suggestion.proposed_asset_sha256,
            File.current_revision_id,
        )
        .join(File, File.id == suggestion.target_file_id)
        .where(
            suggestion.library_id == library_id,
            suggestion.intent == InheritanceIntent.ACCEPTED.value,
            ~is_one_of(suggestion.target_file_id, in_units),
        )
        .distinct()
        .order_by(suggestion.target_file_id, suggestion.field)
    ):
        changed = row.target_revision_id != row.current_revision_id
        code = "accepted_answer_needs_another_look" if changed else "accepted_suggestion_not_copies"
        yield code, f"file:{row.target_file_id}"


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def _write_drafts(
    session: Session,
    library_id: UUID,
    run_id: UUID,
    actions: list[evaluate.ProposedAction],
) -> int:
    """Insert new proposals as drafts and mark existing ones seen. Returns how many were new."""
    if not actions:
        return 0
    existing: set[UUID] = set()
    for chunk in _chunks([a.id for a in actions]):
        existing.update(session.scalars(select(Action.id).where(Action.id.in_(chunk))))

    for chunk in _chunks(actions):
        statement = pg_insert(Action).values(
            [
                {
                    "id": a.id,
                    "library_id": library_id,
                    "action_key": a.action_key,
                    "type": a.type,
                    "facet": a.facet,
                    "target_file_id": a.target_file_id,
                    "target_revision_id": a.target_revision_id,
                    "counterpart_file_id": a.counterpart_file_id,
                    "counterpart_revision_id": a.counterpart_revision_id,
                    "parameters": a.parameters,
                    "changes": a.changes,
                    "basis": a.basis,
                    "evidence_class": a.evidence_class,
                    "evidence_fingerprint": a.evidence_fingerprint,
                    "evidence": a.evidence,
                    "reasons": a.reasons,
                    "first_run_id": run_id,
                    "last_run_id": run_id,
                }
                for a in chunk
            ]
        )
        session.execute(
            statement.on_conflict_do_update(
                index_elements=["action_key"],
                set_={"last_run_id": statement.excluded.last_run_id},
            )
        )

    new = [a for a in actions if a.id not in existing]
    links = [{"action_id": a.id, "policy_id": p} for a in new for p in a.policy_ids]
    for rows in _chunks(links):
        session.execute(pg_insert(ActionPolicy).values(list(rows)).on_conflict_do_nothing())
    edges = [
        {"successor_id": a.id, "predecessor_id": p, "reason": "metadata_transfer"}
        for a in new
        for p in a.depends_on
    ]
    for rows in _chunks(edges):
        session.execute(pg_insert(ActionDependency).values(list(rows)).on_conflict_do_nothing())
    return len(new)


def _publish(session: Session, library_id: UUID, run_id: UUID) -> dict[str, int]:
    """Make this run's proposals the current ones, all at once."""
    favour_hash_joins(session)
    proposed, stale = ActionStatus.PROPOSED.value, ActionStatus.STALE.value
    now = utc_now()
    session.execute(
        update(Action)
        .where(
            Action.library_id == library_id,
            Action.last_run_id == run_id,
            Action.status != proposed,
        )
        .values(status=proposed, stale_reason=None, status_changed_at=now)
        .execution_options(synchronize_session=False)
    )
    unseen = (
        Action.library_id == library_id,
        Action.status == proposed,
        Action.last_run_id.is_distinct_from(run_id),
    )
    replacement = aliased(Action)
    answered = exists().where(
        replacement.library_id == library_id,
        replacement.target_file_id == Action.target_file_id,
        replacement.type == Action.type,
        replacement.facet == Action.facet,
        replacement.status == proposed,
        replacement.last_run_id == run_id,
    )
    counts = {}
    for name, reason, condition in (
        ("proposals_superseded", StaleReason.SUPERSEDED, (answered,)),
        ("proposals_withdrawn", StaleReason.NO_LONGER_PROPOSED, ()),
    ):
        result = session.execute(
            update(Action)
            .where(*unseen, *condition)
            .values(status=stale, stale_reason=reason.value, status_changed_at=now)
            .execution_options(synchronize_session=False)
        )
        counts[name] = int(getattr(result, "rowcount", 0) or 0)
    # An approval ends with its proposal's currency; a rejection does not (ADR-0033).
    ended = session.execute(
        update(ActionDecision)
        .where(
            ActionDecision.action_id == Action.id,
            ActionDecision.library_id == library_id,
            ActionDecision.verdict == Verdict.APPROVED.value,
            ActionDecision.revoked_at.is_(None),
            Action.status == stale,
        )
        .values(revoked_at=now, revoke_reason=Action.stale_reason)
        .execution_options(synchronize_session=False)
    )
    counts["approvals_ended"] = int(getattr(ended, "rowcount", 0) or 0)
    counts["proposals_current"] = (
        session.scalar(
            select(func.count())
            .select_from(Action)
            .where(Action.library_id == library_id, Action.status == proposed)
        )
        or 0
    )
    counts["conflicts"] = sum(conflict_counts(session, library_id).values())
    return counts


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def _start(session: Session, library_id: UUID, job_id: UUID | None) -> tuple[UUID, evaluate.Rules]:
    session.execute(
        update(SimulationRun)
        .where(
            SimulationRun.library_id == library_id,
            SimulationRun.status == SimulationStatus.RUNNING.value,
        )
        .values(
            status=SimulationStatus.FAILED.value,
            error="worker stopped before finishing",
            finished_at=func.now(),
        )
    )
    session.execute(
        delete(Action).where(
            Action.library_id == library_id, Action.status == ActionStatus.DRAFT.value
        )
    )
    policies = load_current(session, library_id)
    run = SimulationRun(
        library_id=library_id,
        job_id=job_id,
        evaluator_version=evaluate.EVALUATOR_VERSION,
        policies={
            kind.value: {
                "policy_id": str(p.id),
                "version": p.version,
                "rules_hash": p.rules_hash,
            }
            for kind, p in policies.items()
        },
    )
    session.add(run)
    session.flush()
    governing = (
        PolicyKind.DUPLICATE_ELIGIBILITY,
        PolicyKind.KEEPER_RANKING,
        PolicyKind.METADATA_PREFERENCE,
    )
    return run.id, evaluate.Rules(
        library_id=library_id,
        policy_ids=tuple(policies[kind].id for kind in governing),
        eligibility=policies[PolicyKind.DUPLICATE_ELIGIBILITY].rules,
        ranking=policies[PolicyKind.KEEPER_RANKING].rules,
        metadata=policies[PolicyKind.METADATA_PREFERENCE].rules,
    )


def _record_failure(
    factory: sessionmaker[Session],
    library_id: UUID,
    job_id: UUID | None,
    run_id: UUID | None,
    status: SimulationStatus,
    error: str | None,
) -> None:
    with factory.begin() as session:
        values: dict[str, Any] = {"status": status.value, "error": error}
        if run_id is None:
            # Refused before it started, for instance over an altered rule set.
            session.add(
                SimulationRun(
                    library_id=library_id,
                    job_id=job_id,
                    evaluator_version=evaluate.EVALUATOR_VERSION,
                    finished_at=utc_now(),
                    **values,
                )
            )
        else:
            session.execute(
                update(SimulationRun)
                .where(SimulationRun.id == run_id)
                .values(finished_at=func.now(), **values)
            )


def run_simulation(
    factory: sessionmaker[Session],
    settings: Settings,
    library_id: UUID,
    *,
    job_id: UUID | None = None,
    should_stop: Callable[[], bool] = lambda: False,
    on_progress: Callable[[int, int], None] | None = None,
) -> SimulationResult:
    """Simulate the current rules against the catalogue and publish the result.

    A run that is stopped, fails or exceeds its limit publishes nothing.

    Raises:
        LibraryBusyError: Another operation holds the library.
        PolicyError: A rule set is missing or altered.
        ProposalLimitError: More proposals than the configured maximum.
    """
    lease = settings.job_lease_seconds
    with factory.begin() as session:
        reservation = reservations.acquire(
            session, library_id, OperationKind.SIMULATION, job_id=job_id, lease_seconds=lease
        )

    run_id: UUID | None = None
    reason = "failed"
    try:
        with factory.begin() as session:
            run_id, rules = _start(session, library_id, job_id)
        with factory() as session:
            units = evaluation_units(session, library_id)
        total = sum(len(unit) for unit in units)

        counters = dict.fromkeys(
            ("sets_considered", "sets_held", "proposals_created", "proposals_reused"), 0
        )
        held: dict[str, dict[str, Any]] = {}
        done = proposals_so_far = 0

        def stopped(run_id: UUID) -> SimulationResult:
            _record_failure(factory, library_id, job_id, run_id, SimulationStatus.CANCELLED, None)
            return SimulationResult(run_id, SimulationStatus.CANCELLED, counters)

        def count_held(code: str, example: str) -> None:
            entry = held.setdefault(code, {"count": 0, "examples": []})
            entry["count"] += 1
            if len(entry["examples"]) < _EXAMPLES:
                entry["examples"].append(example)

        with factory.begin() as session:
            # Waits for an answer still being saved. Its time is before this run, so
            # nothing would later say that the run had missed it.
            lock_review(session, library_id)
            in_units = [file_id for unit in units for file_id in unit]
            alone = sorted(set(_files_with_answers(session, library_id)) - set(in_units))
        total += len(alone)
        # A file in no group is not a unit of one: each unit costs its own queries.
        work: list[tuple[Sequence[Sequence[UUID]], Sequence[UUID]]] = [
            (batch, ())
            for batch in itertools.batched(units, settings.simulation_batch_size, strict=False)
        ]
        work += [((), chunk) for chunk in _chunks(alone)]

        for batch, files in work:
            if on_progress is not None:
                on_progress(done, total)
            if should_stop():
                reason = "cancelled"
                return stopped(run_id)
            with factory.begin() as session:
                lock_review(session, library_id)
                if not reservations.renew(session, reservation, lease_seconds=lease):
                    raise RuntimeError("The library reservation was reclaimed; stopping.")
                actions: list[evaluate.ProposedAction] = []
                for unit in load_units(session, library_id, batch) if batch else ():
                    outcome = evaluate.evaluate_unit(unit, rules)
                    actions += outcome.actions
                    counters["sets_considered"] += outcome.sets_considered
                    counters["sets_held"] += outcome.sets_held
                    for code, example in outcome.held:
                        count_held(code, example)
                for file_id, answers in load_answers(session, library_id, list(files)).items():
                    proposals, codes = answer_proposals(
                        answers, library_id=library_id, policy_id=rules.policy_ids[-1]
                    )
                    actions += proposals
                    for code in codes:
                        count_held(code, f"file:{file_id}")
                proposals_so_far += len(actions)
                if proposals_so_far > settings.simulation_max_proposals:
                    raise ProposalLimitError(
                        f"This simulation produces more than "
                        f"{settings.simulation_max_proposals} proposals, so nothing was "
                        "published. Raise TRACKLEDGER_SIMULATION_MAX_PROPOSALS and run it again."
                    )
                created = _write_drafts(session, library_id, run_id, actions)
                counters["proposals_created"] += created
                counters["proposals_reused"] += len(actions) - created
                session.execute(
                    update(SimulationRun)
                    .where(SimulationRun.id == run_id)
                    .values(held=held, **counters)
                )
            done += len(files) + sum(len(unit) for unit in batch)

        if on_progress is not None:
            on_progress(done, total)
        if should_stop():
            reason = "cancelled"
            return stopped(run_id)
        with factory.begin() as session:
            lock_review(session, library_id)
            if not reservations.renew(session, reservation, lease_seconds=lease):
                raise RuntimeError("The library reservation was reclaimed; nothing was published.")
            for code, example in _unused_answers(session, library_id, in_units):
                count_held(code, example)
            counters |= _publish(session, library_id, run_id)
            session.execute(
                update(SimulationRun)
                .where(SimulationRun.id == run_id)
                .values(
                    status=SimulationStatus.COMPLETED.value,
                    finished_at=func.clock_timestamp(),
                    held=held,
                    **counters,
                )
            )
        reason = "released"
        _logger.info("simulation_completed", run_id=str(run_id), **counters)
        return SimulationResult(run_id, SimulationStatus.COMPLETED, counters)
    except BaseException as exc:
        cancelled = should_stop()
        _record_failure(
            factory,
            library_id,
            job_id,
            run_id,
            SimulationStatus.CANCELLED if cancelled else SimulationStatus.FAILED,
            None if cancelled else f"{type(exc).__name__}: {exc}"[:2000],
        )
        raise
    finally:
        with factory.begin() as session:
            reservations.release(session, reservation, reason=reason)
