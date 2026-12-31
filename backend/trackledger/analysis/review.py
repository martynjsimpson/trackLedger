"""Review groups, decisions, and the protections that make them safe.

This module is where 0.3 stops being analysis and becomes the thing the owner
actually uses. It answers three questions:

- **What is in a review group?** Equality groups have members in a table. A pair
  the owner has confirmed equivalent is also a review group, of exactly two, and
  is addressed by a key derived from the pair. Both resolve through
  :func:`group_members`, so everything downstream — comparison, recommendation,
  decisions, inheritance — works the same way for both.

- **What has the owner decided, and is it still valid?** A decision is recorded
  against the revision it was made on. When a file's bytes change, that decision
  was about something that no longer exists, so it becomes *stale*: still
  recorded, still visible, excluded from active intent, and asked about again.
  DUP-04 requires that prior intent survive, so a withdrawal is a timestamp and
  never a ``DELETE``.

- **What must never be allowed?** One thing above all: a decision set that leaves
  a group with no valid copy. DUP-06 requires "at least one valid retained file"
  and detection of "conflicting keeper decisions across overlapping groups", and
  overlapping is the part that makes it hard. A file is routinely in several
  groups at once — byte-identical to one copy, payload-identical to another,
  acoustically matched to a third — and marking it unwanted in the group you are
  looking at can empty a group you are not. :func:`apply_decisions` checks every
  group of the affected audio, and refuses with the files named (ADR-0109,
  ADR-0110).

**Everything here is intent.** "Unwanted" means the owner does not want to keep
that copy. It quarantines nothing, moves nothing, deletes nothing and proposes
nothing: 0.4 builds proposals from this, and no release ever permanently deletes
music.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import and_, exists, func, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from trackledger.analysis.keeper import KeeperCandidate
from trackledger.logging import get_logger
from trackledger.persistence.analysis import (
    DuplicateEdge,
    DuplicateGroup,
    DuplicateGroupMember,
    GroupRelation,
    KeeperOutcome,
    KeeperRecommendation,
    PairDecision,
    PairVerdict,
    ReviewDecision,
    ReviewDisposition,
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
    ParseStatus,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from uuid import UUID

    from sqlalchemy import ColumnElement, Select
    from sqlalchemy.orm import Session

    from trackledger.analysis.keeper import KeeperDecision
    from trackledger.config import Settings

__all__ = [
    "PAIR_KEY_PREFIX",
    "DecisionRefusedError",
    "GroupState",
    "apply_decisions",
    "audio_is_identical_for",
    "bulk_acceptable",
    "candidates_for_group",
    "current_candidate_pair",
    "decide_pair",
    "group_members",
    "group_state",
    "groups_containing",
    "is_bulk_eligible",
    "pair_group_key",
    "parse_pair_group_key",
    "recommendation_for",
    "revoke_decision",
    "settling_groups",
    "store_recommendation",
    "waiting_for_decision",
]

_logger = get_logger(__name__)

#: Group keys for owner-confirmed pairs. Distinguishable from an equality
#: group's key by construction, so one key space addresses both.
PAIR_KEY_PREFIX = "pair"

#: The source recorded by both bulk routes. Any other value is a decision made
#: by hand (ADR-0110).
_BULK_SOURCE = "bulk_accept"
_UNWANTED = ReviewDisposition.UNWANTED.value
_NARROW_LIMIT = 500
#: How many paths a refusal message spells out; the conflicts carry them all.
_NAMED_PATHS = 5

#: Tag columns a candidate's metadata completeness is measured over. Named here
#: rather than read from the model so that adding a column to ``file_tags``
#: cannot silently change what a keeper recommendation means.
_TAG_FIELDS = (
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


def current_candidate_pair(library_id: UUID) -> ColumnElement[bool]:
    """Both endpoints must still identify distinct, eligible catalogue files."""
    current = (
        select(File.id, File.current_revision_id)
        .join(FileRevision, FileRevision.id == File.current_revision_id)
        .where(
            File.library_id == library_id,
            File.state == FileState.PRESENT.value,
            File.kind == FileKind.AUDIO_SUPPORTED.value,
            FileRevision.parse_status != ParseStatus.UNREADABLE.value,
        )
    )
    return and_(
        DuplicateEdge.library_id == library_id,
        DuplicateEdge.file_a_id != DuplicateEdge.file_b_id,
        tuple_(DuplicateEdge.file_a_id, DuplicateEdge.revision_a_id).in_(current),
        tuple_(DuplicateEdge.file_b_id, DuplicateEdge.revision_b_id).in_(current),
    )


class DecisionRefusedError(Exception):
    """A decision set was refused, with the reason and the groups involved."""

    def __init__(self, message: str, *, conflicts: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.conflicts = conflicts or []


def pair_group_key(revision_a: UUID, revision_b: UUID) -> str:
    """The review-group key for a confirmed pair, in canonical order."""
    first, second = sorted((str(revision_a), str(revision_b)))
    return f"{PAIR_KEY_PREFIX}:{first}:{second}"


def parse_pair_group_key(group_key: str) -> tuple[str, str] | None:
    """The two revision ids in a pair key, or ``None`` if it is not one."""
    parts = group_key.split(":")
    if len(parts) != 3 or parts[0] != PAIR_KEY_PREFIX:
        return None
    return parts[1], parts[2]


def _live_rows(library_id: UUID) -> Select[str, UUID, str]:
    """Active decisions made against the revision the file still has."""
    return (
        select(ReviewDecision.group_key, ReviewDecision.file_id, ReviewDecision.disposition)
        .join(
            File,
            and_(
                File.id == ReviewDecision.file_id,
                File.current_revision_id == ReviewDecision.revision_id,
            ),
        )
        .where(ReviewDecision.library_id == library_id, ReviewDecision.revoked_at.is_(None))
    )


def _covered_groups(library_id: UUID, group_keys: Sequence[str] | None = None) -> Select[Any]:
    """``(group_key, covering_key, covering_size)`` for groups another one answers.

    Another equality group contains every member, has a live decision on each of
    them, and keeps at least one of its copies. Whether the group also has
    answers of its own is the caller's question. ``group_keys`` narrows the work
    to those groups, for callers that ask one group at a time.
    """
    live = _live_rows(library_id)
    narrowed: list[ColumnElement[bool]] = []
    nearby: list[ColumnElement[bool]] = []
    if group_keys is not None:
        own_files = (
            select(DuplicateGroupMember.file_id)
            .join(DuplicateGroup, DuplicateGroup.id == DuplicateGroupMember.group_id)
            .where(
                DuplicateGroup.library_id == library_id,
                DuplicateGroup.group_key.in_(group_keys),
            )
        )
        wide_ids = select(DuplicateGroupMember.group_id).where(
            DuplicateGroupMember.file_id.in_(own_files)
        )
        live = live.where(
            ReviewDecision.file_id.in_(
                select(DuplicateGroupMember.file_id).where(
                    DuplicateGroupMember.group_id.in_(wide_ids)
                )
            )
        )
        narrowed = [DuplicateGroup.group_key.in_(group_keys)]
        nearby = [DuplicateGroup.id.in_(wide_ids)]

    decided = live.cte().prefix_with("MATERIALIZED")
    wide = (
        select(
            DuplicateGroup.id.label("group_id"),
            DuplicateGroup.group_key,
            DuplicateGroup.member_count,
            DuplicateGroupMember.file_id,
            func.bool_or(decided.c.disposition != ReviewDisposition.UNWANTED.value)
            .over(partition_by=DuplicateGroup.id)
            .label("kept"),
        )
        .join(DuplicateGroupMember, DuplicateGroupMember.group_id == DuplicateGroup.id)
        .join(
            decided,
            and_(
                decided.c.group_key == DuplicateGroup.group_key,
                decided.c.file_id == DuplicateGroupMember.file_id,
            ),
        )
        .where(DuplicateGroup.library_id == library_id, *nearby)
        .cte()
        .prefix_with("MATERIALIZED")
    )
    return (
        select(
            DuplicateGroup.group_key,
            wide.c.group_key.label("covering_key"),
            wide.c.member_count.label("covering_size"),
        )
        .join(DuplicateGroupMember, DuplicateGroupMember.group_id == DuplicateGroup.id)
        .join(
            wide,
            and_(
                wide.c.file_id == DuplicateGroupMember.file_id,
                wide.c.group_id != DuplicateGroup.id,
                wide.c.kept,
            ),
        )
        .where(DuplicateGroup.library_id == library_id, *narrowed)
        .group_by(
            DuplicateGroup.id,
            DuplicateGroup.group_key,
            DuplicateGroup.member_count,
            wide.c.group_id,
            wide.c.group_key,
            wide.c.member_count,
        )
        .having(func.count() == DuplicateGroup.member_count)
    )


def waiting_for_decision(library_id: UUID) -> ColumnElement[bool]:
    """Whether a ``DuplicateGroup`` row still needs an answer from the owner.

    True when the group has no live decision of its own (a stale one does not
    count) and no wider group's answers settle it. Use it in a query over
    ``DuplicateGroup`` already restricted to ``library_id``; its negation is
    "decided or settled". On a whole library, call ``favour_hash_joins`` first.
    """
    own = _live_rows(library_id).where(ReviewDecision.group_key == DuplicateGroup.group_key)
    covered = _covered_groups(library_id).cte().prefix_with("MATERIALIZED")
    return and_(
        ~own.correlate(DuplicateGroup).exists(),
        ~exists().where(covered.c.group_key == DuplicateGroup.group_key).correlate(DuplicateGroup),
    )


def settling_groups(
    session: Session, library_id: UUID, group_keys: Sequence[str]
) -> dict[str, str]:
    """For each settled group among ``group_keys``, the widest group that settles it."""
    from trackledger.planning.conflicts import favour_hash_joins

    if not group_keys:
        return {}
    asked = set(group_keys)
    # A long list is read as the whole library: it would pass the driver's limit
    # on parameters, and the narrowing no longer saves anything.
    narrowed = list(asked) if len(asked) <= _NARROW_LIMIT else None
    answered_query = _live_rows(library_id).with_only_columns(ReviewDecision.group_key)
    if narrowed is None:
        favour_hash_joins(session)
    else:
        answered_query = answered_query.where(ReviewDecision.group_key.in_(narrowed))
    answered = set(session.scalars(answered_query))

    found: dict[str, tuple[int, str]] = {}
    for key, covering, size in session.execute(_covered_groups(library_id, narrowed)):
        if key not in asked or key in answered:
            continue
        rank = (-size, covering)
        if key not in found or rank < found[key]:
            found[key] = rank
    if narrowed is None:
        favour_hash_joins(session, on=False)
    return {key: covering for key, (_size, covering) in found.items()}


def group_members(session: Session, library_id: UUID, group_key: str) -> list[tuple[UUID, UUID]]:
    """``(file_id, revision_id)`` for every member of ``group_key``.

    Resolves equality groups and confirmed pairs through the same call, so
    nothing downstream needs to know which it is holding.
    """
    pair = parse_pair_group_key(group_key)
    if pair is not None:
        rows = session.execute(
            select(FileRevision.file_id, FileRevision.id).where(FileRevision.id.in_(pair))
        ).all()
        return [(file_id, revision_id) for file_id, revision_id in rows]

    rows = session.execute(
        select(DuplicateGroupMember.file_id, DuplicateGroupMember.revision_id)
        .join(DuplicateGroup, DuplicateGroup.id == DuplicateGroupMember.group_id)
        .where(
            DuplicateGroup.library_id == library_id,
            DuplicateGroup.group_key == group_key,
        )
    ).all()
    return [(file_id, revision_id) for file_id, revision_id in rows]


def candidates_for_group(
    session: Session, library_id: UUID, group_key: str
) -> list[KeeperCandidate]:
    """Build the keeper ranking's inputs for one group.

    One query for the files and one for their artwork, rather than per member:
    a group of 500 identical files is a real shape and 1,000 queries for it is
    not acceptable.
    """
    members = group_members(session, library_id, group_key)
    if not members:
        return []
    revision_ids = [revision_id for _file_id, revision_id in members]

    rows = session.execute(
        select(File, FileRevision, FileTags)
        .join(FileRevision, FileRevision.file_id == File.id)
        .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True)
        .where(FileRevision.id.in_(revision_ids))
    ).all()

    artwork = {
        revision_id: (count, int(pixels or 0), int(size or 0))
        for revision_id, count, pixels, size in session.execute(
            select(
                FileArtwork.revision_id,
                func.count(),
                func.max(func.coalesce(Asset.width, 0) * func.coalesce(Asset.height, 0)),
                func.max(Asset.size_bytes),
            )
            .join(Asset, Asset.sha256 == FileArtwork.asset_sha256)
            .where(FileArtwork.revision_id.in_(revision_ids))
            .group_by(FileArtwork.revision_id)
        ).all()
    }

    candidates: list[KeeperCandidate] = []
    for file, revision, tags in rows:
        count, pixels, size = artwork.get(revision.id, (0, 0, 0))
        candidates.append(
            KeeperCandidate(
                file_id=file.id,
                revision_id=revision.id,
                relative_path=file.relative_path,
                size_bytes=revision.size_bytes,
                sha256=revision.sha256,
                parse_status=revision.parse_status,
                container=revision.container,
                audio_codec=revision.audio_codec,
                lossless=revision.lossless,
                bit_depth=revision.bit_depth,
                bitrate_bps=revision.bitrate_bps,
                bitrate_source=revision.bitrate_source,
                sample_rate_hz=revision.sample_rate_hz,
                channels=revision.channels,
                duration_seconds=revision.duration_seconds,
                tags={name: getattr(tags, name, None) if tags else None for name in _TAG_FIELDS},
                artwork_count=count,
                artwork_pixels=pixels,
                artwork_bytes=size,
            )
        )
    return candidates


def store_recommendation(
    session: Session,
    library_id: UUID,
    group_key: str,
    decision: KeeperDecision,
    *,
    analysis_run_id: UUID | None = None,
) -> None:
    """Record a keeper recommendation, replacing any previous one for the group."""
    statement = pg_insert(KeeperRecommendation).values(
        library_id=library_id,
        group_key=group_key,
        outcome=decision.outcome.value,
        recommended_file_id=decision.recommended_file_id,
        reason_code=decision.reason_code,
        explanation=decision.explanation,
        analysis_run_id=analysis_run_id,
    )
    session.execute(
        statement.on_conflict_do_update(
            index_elements=["library_id", "group_key"],
            set_={
                "outcome": statement.excluded.outcome,
                "recommended_file_id": statement.excluded.recommended_file_id,
                "reason_code": statement.excluded.reason_code,
                "explanation": statement.excluded.explanation,
                "analysis_run_id": statement.excluded.analysis_run_id,
                "computed_at": func.now(),
            },
        )
    )


def groups_containing(session: Session, library_id: UUID, file_ids: Sequence[UUID]) -> set[str]:
    """Every review group any of ``file_ids`` belongs to.

    Both kinds. This is the query that makes overlapping-group protection
    possible: without it, "is this the last copy?" could only be answered
    within the group the owner happens to be looking at.
    """
    if not file_ids:
        return set()

    keys = set(
        session.execute(
            select(DuplicateGroup.group_key)
            .join(DuplicateGroupMember, DuplicateGroupMember.group_id == DuplicateGroup.id)
            .where(
                DuplicateGroup.library_id == library_id,
                DuplicateGroupMember.file_id.in_(file_ids),
            )
            .distinct()
        ).scalars()
    )

    confirmed = session.execute(
        select(PairDecision.revision_a_id, PairDecision.revision_b_id).where(
            PairDecision.library_id == library_id,
            PairDecision.verdict == PairVerdict.EQUIVALENT.value,
            PairDecision.revoked_at.is_(None),
            PairDecision.file_a_id.in_(file_ids) | PairDecision.file_b_id.in_(file_ids),
        )
    ).all()
    keys.update(pair_group_key(a, b) for a, b in confirmed)
    return keys


@dataclass(frozen=True, slots=True)
class GroupState:
    """A group's members, their decisions, and whether those are still valid."""

    group_key: str
    #: ``file_id`` to its active disposition.
    dispositions: dict[UUID, str]
    #: Files whose active decision was made against a revision that is no longer
    #: current. Visible, excluded from active intent, and asked about again.
    stale_files: set[UUID]
    #: Files that are valid, playable audio.
    valid_files: set[UUID]
    members: list[tuple[UUID, UUID]]

    @property
    def has_surviving_copy(self) -> bool:
        """Whether at least one valid member is not marked unwanted.

        Stale decisions do not count as unwanted: a decision about bytes that
        no longer exist must not be what empties a group.
        """
        return any(
            file_id in self.valid_files
            and self.dispositions.get(file_id) != ReviewDisposition.UNWANTED.value
            for file_id, _revision_id in self.members
        )


def group_state(session: Session, library_id: UUID, group_key: str) -> GroupState:
    """Assemble one group's decision state."""
    members = group_members(session, library_id, group_key)
    file_ids = [file_id for file_id, _revision_id in members]

    current = (
        {
            file_id: (current_revision, parse_status, audio_codec)
            for file_id, current_revision, parse_status, audio_codec in session.execute(
                select(
                    File.id,
                    File.current_revision_id,
                    FileRevision.parse_status,
                    FileRevision.audio_codec,
                )
                .join(FileRevision, FileRevision.id == File.current_revision_id, isouter=True)
                .where(File.id.in_(file_ids))
            ).all()
        }
        if file_ids
        else {}
    )

    decisions = (
        session.execute(
            select(ReviewDecision).where(
                ReviewDecision.library_id == library_id,
                ReviewDecision.group_key == group_key,
                ReviewDecision.revoked_at.is_(None),
            )
        )
        .scalars()
        .all()
        if file_ids
        else []
    )

    dispositions: dict[UUID, str] = {}
    stale: set[UUID] = set()
    for decision in decisions:
        live_revision = current.get(decision.file_id, (None, None, None))[0]
        if live_revision is not None and live_revision != decision.revision_id:
            stale.add(decision.file_id)
            continue
        dispositions[decision.file_id] = decision.disposition

    valid = {
        file_id
        for file_id, (_revision, parse_status, codec) in current.items()
        if parse_status == "ok" and codec is not None
    }

    return GroupState(
        group_key=group_key,
        dispositions=dispositions,
        stale_files=stale,
        valid_files=valid,
        members=members,
    )


def lock_review(session: Session, library_id: UUID) -> None:
    """Serialize overlapping keeper writes, including manual reviews."""
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(str(library_id), 0))))


@dataclass(frozen=True, slots=True)
class _AudioSet:
    """The copies a change can affect, and what is decided about them now."""

    #: Equality groups of the touched files' audio, to their member files.
    groups: dict[str, set[UUID]]
    #: Each of those groups, to every file proven to have the same audio.
    same_audio: dict[str, set[UUID]]
    #: Confirmed pairs holding a touched file.
    pairs: dict[str, set[UUID]]
    #: ``(group_key, file_id)`` to disposition, for every live decision.
    rows: dict[tuple[str, UUID], str]
    valid: set[UUID]
    paths: dict[UUID, str]

    def without_a_copy(
        self,
        rows: Mapping[tuple[str, UUID], str],
        request: Mapping[UUID, str] | None = None,
    ) -> set[str]:
        """The groups ``rows`` would leave with no copy to keep (ADR-0109).

        An equality group needs a valid member not marked Not wanted anywhere,
        or a valid copy of the same audio marked Keep or Also keep. A pair is
        judged on its own rows and ``request`` alone.
        """
        unwanted = {file_id for (_key, file_id), value in rows.items() if value == _UNWANTED}
        kept = {
            file_id
            for (key, file_id), value in rows.items()
            if value != _UNWANTED and audio_is_identical_for(key)
        } - unwanted

        failing = {
            key
            for key, members in self.groups.items()
            if not (members & self.valid) - unwanted
            and not self.same_audio[key] & kept & self.valid
        }
        for key, members in self.pairs.items():
            if not any(
                (request or {}).get(file_id, rows.get((key, file_id))) != _UNWANTED
                for file_id in members & self.valid
            ):
                failing.add(key)
        return failing


def _audio_set(session: Session, library_id: UUID, touched: set[UUID], group_key: str) -> _AudioSet:
    """Follow equality groups from ``touched`` until no new file appears."""
    files = set(touched)
    while True:
        members = [
            (key, file_id, revision_id)
            for key, file_id, revision_id in session.execute(
                select(
                    DuplicateGroup.group_key,
                    DuplicateGroupMember.file_id,
                    DuplicateGroupMember.revision_id,
                )
                .join(DuplicateGroupMember, DuplicateGroupMember.group_id == DuplicateGroup.id)
                .where(
                    DuplicateGroup.library_id == library_id,
                    DuplicateGroup.id.in_(
                        select(DuplicateGroupMember.group_id).where(
                            DuplicateGroupMember.file_id.in_(files)
                        )
                    ),
                )
            )
            if audio_is_identical_for(key)
        ]
        found = {file_id for _key, file_id, _revision in members} - files
        if not found:
            break
        files |= found

    groups: dict[str, set[UUID]] = {}
    holding = {file_id: {file_id} for file_id in files}
    for key, file_id, _revision in members:
        groups.setdefault(key, set()).add(file_id)
    for group in groups.values():
        merged = set().union(*(holding[file_id] for file_id in group))
        for file_id in merged:
            holding[file_id] = merged
    same_audio = {key: holding[next(iter(group))] for key, group in groups.items()}

    pair_keys = {
        key
        for key in groups_containing(session, library_id, list(touched)) | {group_key}
        if parse_pair_group_key(key) is not None
    }
    pairs: dict[str, set[UUID]] = {}
    memberships = {(file_id, revision_id) for _key, file_id, revision_id in members}
    for key in pair_keys:
        pair_members = group_members(session, library_id, key)
        if pair_members:
            pairs[key] = {file_id for file_id, _revision in pair_members}
            memberships.update(pair_members)

    everything = files.union(*pairs.values())
    valid: set[UUID] = set()
    paths: dict[UUID, str] = {}
    for file_id, revision_id, path, state, parse_status, codec in session.execute(
        select(
            File.id,
            File.current_revision_id,
            File.relative_path,
            File.state,
            FileRevision.parse_status,
            FileRevision.audio_codec,
        )
        .join(FileRevision, FileRevision.id == File.current_revision_id, isouter=True)
        .where(File.id.in_(everything))
    ):
        paths[file_id] = path
        if (
            state == FileState.PRESENT.value
            and parse_status == ParseStatus.OK.value
            and codec is not None
            and (file_id, revision_id) in memberships
        ):
            valid.add(file_id)

    rows = {
        (key, file_id): disposition
        for key, file_id, disposition in session.execute(
            _live_rows(library_id).where(ReviewDecision.file_id.in_(everything))
        )
    }
    return _AudioSet(
        groups=groups,
        same_audio=same_audio,
        pairs=pairs,
        rows=rows,
        valid=valid,
        paths=paths,
    )


def _conflict(
    session: Session,
    library_id: UUID,
    group_key: str,
    reason: str,
    *,
    files: set[UUID],
    members: set[UUID],
    valid: set[UUID],
    paths: Mapping[UUID, str],
) -> dict[str, Any]:
    """One refusal: the files it is about, and which copy of the group to keep."""

    def entry(file_id: UUID) -> dict[str, str]:
        return {"file_id": str(file_id), "path": paths.get(file_id, "")}

    playable_members = members & valid
    keep: UUID | None = None
    if playable_members:
        recommendation = recommendation_for(session, library_id, group_key)
        suggested = recommendation.recommended_file_id if recommendation else None
        keep = (
            suggested
            if suggested in playable_members
            else min(playable_members, key=lambda file_id: paths.get(file_id, ""))
        )
    return {
        "group_key": group_key,
        "reason": reason,
        "files": sorted((entry(file_id) for file_id in files), key=lambda item: item["path"]),
        "keep": None if keep is None else entry(keep),
    }


def _survival_conflicts(
    session: Session, library_id: UUID, audio: _AudioSet, failing: set[str]
) -> list[dict[str, Any]]:
    """Conflicts for the failing groups, widest first."""
    everyone = {**audio.groups, **audio.pairs}
    return [
        _conflict(
            session,
            library_id,
            key,
            "every valid copy would be marked unwanted"
            if everyone[key] & audio.valid
            else "none is playable",
            files=everyone[key],
            members=everyone[key],
            valid=audio.valid,
            paths=audio.paths,
        )
        for key in sorted(failing, key=lambda key: (-len(everyone[key]), key))
    ]


def _named(conflict: Mapping[str, Any]) -> str:
    paths = [item["path"] for item in conflict["files"]]
    named = ", ".join(paths[:_NAMED_PATHS])
    if len(paths) > _NAMED_PATHS:
        named += f" and {len(paths) - _NAMED_PATHS} more"
    return named


def _refusal_message(conflicts: list[dict[str, Any]]) -> str:
    first = conflicts[0]
    keep = first["keep"]
    advice = (
        "None of these copies is playable."
        if keep is None
        else f"Keep {keep['path']}, or another of these copies."
    )
    more = f" {len(conflicts) - 1} other group(s) are affected too." if len(conflicts) > 1 else ""
    return (
        f"This would leave no copy to keep of {_named(first)}, so nothing was changed. "
        f"{advice}{more}"
    )


def _bulk_refusal(
    session: Session,
    library_id: UUID,
    group_key: str,
    wanted: Mapping[UUID, ReviewDisposition],
    *,
    settled: bool,
) -> dict[str, Any] | None:
    """Why a bulk accept must leave this group alone, or ``None`` (ADR-0110).

    One definition for the preview and for applying, so every bulk route agrees.
    """
    members = {file_id for file_id, _revision in group_members(session, library_id, group_key)}
    rows = session.execute(
        select(
            ReviewDecision.group_key,
            ReviewDecision.file_id,
            ReviewDecision.disposition,
            ReviewDecision.source,
            ReviewDecision.revision_id,
            File.current_revision_id,
            File.relative_path,
        )
        .join(File, File.id == ReviewDecision.file_id)
        .where(
            ReviewDecision.library_id == library_id,
            ReviewDecision.revoked_at.is_(None),
            ReviewDecision.file_id.in_(list(wanted)),
        )
        .order_by(File.relative_path)
    ).all()

    reason: str | None = None
    named: set[UUID] = set()
    if settled:
        reason = "already decided: the answers on a wider group settle every copy here"
        named = members
    else:
        for row in rows:
            if row.revision_id != row.current_revision_id:
                if not audio_is_identical_for(row.group_key):
                    continue
                reason = (
                    f"{row.relative_path} has changed since it was last reviewed, so this "
                    "group needs looking at again"
                )
            elif row.source != _BULK_SOURCE and (row.disposition == _UNWANTED) != (
                wanted[row.file_id].value == _UNWANTED
            ):
                choice = (
                    f"you marked {row.relative_path} Not wanted by hand"
                    if row.disposition == _UNWANTED
                    else f"you chose to keep {row.relative_path} by hand"
                )
                reason = f"{choice}, and a bulk accept never replaces that"
            else:
                continue
            named = {row.file_id}
            break
    if reason is None:
        return None

    audio = _audio_set(session, library_id, members, group_key)
    return _conflict(
        session,
        library_id,
        group_key,
        reason,
        files=named,
        members=members,
        valid=audio.valid,
        paths=audio.paths,
    )


def apply_decisions(
    session: Session,
    library_id: UUID,
    group_key: str,
    wanted: Mapping[UUID, ReviewDisposition],
    *,
    source: str = "owner",
    rationale: str | None = None,
) -> list[ReviewDecision]:
    """Record dispositions for members of ``group_key``, or refuse the whole set.

    Atomic: either every disposition is recorded or none is. A partially applied
    set could leave a group with no keeper, which is the one outcome this
    function exists to prevent.

    By hand on an equality group, it ends every earlier decision about the same
    files in other equality groups. From a bulk accept it ends only bulk
    decisions (ADR-0110).

    Raises:
        DecisionRefusedError: A file is not a member of the group, applying the
            set would leave some group with no copy to keep, or a bulk accept
            would override an answer it may not.
    """
    lock_review(session, library_id)
    members = dict(group_members(session, library_id, group_key))
    if not members:
        raise DecisionRefusedError(
            f"review group '{group_key}' has no members. It may have been rebuilt by a "
            "later check for duplicates; reload the review and try again."
        )

    unknown = set(wanted) - set(members)
    if unknown:
        raise DecisionRefusedError(
            f"{len(unknown)} of the files in this request are not members of this review "
            "group. Reload the review: the group has changed since it was loaded."
        )

    bulk = source == _BULK_SOURCE
    if bulk:
        refusal = _bulk_refusal(
            session,
            library_id,
            group_key,
            wanted,
            settled=group_key in settling_groups(session, library_id, [group_key]),
        )
        if refusal is not None:
            raise DecisionRefusedError(
                f"Nothing was changed: {refusal['reason']}.", conflicts=[refusal]
            )

    everywhere = audio_is_identical_for(group_key)
    existing = session.execute(
        select(
            ReviewDecision.id,
            ReviewDecision.group_key,
            ReviewDecision.file_id,
            ReviewDecision.source,
        ).where(
            ReviewDecision.library_id == library_id,
            ReviewDecision.revoked_at.is_(None),
            ReviewDecision.file_id.in_(list(wanted)),
        )
    ).all()
    replaced = [
        row
        for row in existing
        if (audio_is_identical_for(row.group_key) if everywhere else row.group_key == group_key)
        and (not bulk or row.source == _BULK_SOURCE)
    ]
    ended = {row.id for row in replaced}
    # A bulk accept that agrees with an answer given by hand leaves it standing.
    standing = {
        row.file_id for row in existing if row.group_key == group_key and row.id not in ended
    }
    inserted = {f: d for f, d in wanted.items() if f not in standing}

    audio = _audio_set(session, library_id, set(wanted), group_key)
    projected = dict(audio.rows)
    for row in replaced:
        projected.pop((row.group_key, row.file_id), None)
    projected.update({(group_key, f): d.value for f, d in inserted.items()})

    failing = audio.without_a_copy(projected, {f: d.value for f, d in wanted.items()})
    if failing:
        conflicts = _survival_conflicts(session, library_id, audio, failing)
        raise DecisionRefusedError(_refusal_message(conflicts), conflicts=conflicts)

    now = utc_now()
    # Superseded rather than overwritten: DUP-04 requires prior intent to stay
    # on record. Done first, or the new rows collide with the active ones.
    for reason, ids in (
        ("superseded", [row.id for row in replaced if row.group_key == group_key]),
        ("replaced in another group", [r.id for r in replaced if r.group_key != group_key]),
    ):
        if ids:
            session.execute(
                update(ReviewDecision)
                .where(ReviewDecision.id.in_(ids))
                .values(revoked_at=now, revoke_reason=reason)
            )

    recorded = [
        ReviewDecision(
            library_id=library_id,
            group_key=group_key,
            file_id=file_id,
            revision_id=members[file_id],
            disposition=disposition.value,
            source=source,
            rationale=rationale,
        )
        for file_id, disposition in inserted.items()
    ]
    session.add_all(recorded)
    session.flush()
    _logger.info(
        "review_decisions_recorded",
        group_key=group_key,
        count=len(recorded),
        replaced=len(replaced),
        source=source,
    )
    return recorded


def recommend_for_pair(
    session: Session, library_id: UUID, group_key: str, settings: Settings
) -> KeeperDecision | None:
    from trackledger.analysis.keeper import recommend_keeper

    candidates = candidates_for_group(session, library_id, group_key)
    if len(candidates) != 2:
        return None
    keeper = recommend_keeper(
        candidates,
        lossy_floor_bps=settings.keeper_lossy_floor_bps,
        path_preferences=settings.keeper_path_preference_list,
        audio_is_identical=False,
    )
    store_recommendation(session, library_id, group_key, keeper)
    return keeper


def decide_pair(
    session: Session,
    library_id: UUID,
    revision_a: UUID,
    revision_b: UUID,
    verdict: PairVerdict,
    *,
    rationale: str | None = None,
) -> PairDecision:
    """Record a pair-level judgement, superseding any previous one.

    The ``distinct`` verdict is the durable one that matters most: an owner who
    has decided two files are different recordings must not be asked again by
    every rerun. Keyed on the revision pair, so it holds until one of those
    files actually changes — "persist until evidence changes", as DUP-04 words
    it.
    """
    lock_review(session, library_id)
    first, second = sorted((revision_a, revision_b), key=str)
    rows = dict(
        session.execute(
            select(FileRevision.id, FileRevision.file_id).where(
                FileRevision.id.in_((first, second))
            )
        ).all()
    )
    if first not in rows or second not in rows:
        raise DecisionRefusedError(
            "one of these revisions no longer exists. Reload the candidate: the "
            "catalogue has changed since it was shown."
        )

    session.execute(
        update(PairDecision)
        .where(
            PairDecision.revision_a_id == first,
            PairDecision.revision_b_id == second,
            PairDecision.revoked_at.is_(None),
        )
        .values(revoked_at=utc_now(), revoke_reason="superseded")
    )
    decision = PairDecision(
        library_id=library_id,
        revision_a_id=first,
        revision_b_id=second,
        file_a_id=rows[first],
        file_b_id=rows[second],
        verdict=verdict.value,
        rationale=rationale,
    )
    session.add(decision)
    session.flush()
    _logger.info(
        "pair_decision_recorded",
        verdict=verdict.value,
        revision_a=str(first),
        revision_b=str(second),
    )
    return decision


def revoke_decision(
    session: Session,
    library_id: UUID,
    decision_id: UUID,
    *,
    reason: str = "revoked by owner",
) -> bool:
    """Withdraw one review decision.

    Held to the same surviving-copy rule as :func:`apply_decisions`: withdrawing
    a Keep is refused where another group relies on that copy. Only a group the
    withdrawal itself would empty counts, so withdrawing a Not wanted answer is
    never refused.
    """
    lock_review(session, library_id)
    decision = session.get(ReviewDecision, decision_id)
    if decision is None or decision.library_id != library_id or decision.revoked_at is not None:
        return False

    audio = _audio_set(session, library_id, {decision.file_id}, decision.group_key)
    projected = dict(audio.rows)
    projected.pop((decision.group_key, decision.file_id), None)
    failing = audio.without_a_copy(projected) - audio.without_a_copy(audio.rows)
    if failing:
        conflicts = _survival_conflicts(session, library_id, audio, failing)
        raise DecisionRefusedError(
            f"Withdrawing this would leave no copy to keep of {_named(conflicts[0])}. "
            "Withdraw the Not wanted answers on them first.",
            conflicts=conflicts,
        )

    decision.revoked_at = utc_now()
    decision.revoke_reason = reason
    session.flush()
    return True


def recommendation_for(
    session: Session, library_id: UUID, group_key: str
) -> KeeperRecommendation | None:
    """The stored recommendation for one group, if there is one."""
    return session.execute(
        select(KeeperRecommendation).where(
            KeeperRecommendation.library_id == library_id,
            KeeperRecommendation.group_key == group_key,
        )
    ).scalar_one_or_none()


def audio_is_identical_for(group_key: str) -> bool:
    """Whether this group's relation already establishes identical audio.

    True for byte, payload and decoded equality — each of those *is* a claim
    that the audio is the same. False for a confirmed pair, where the owner has
    judged two different encodings to be the same recording and the question of
    which is better quality is genuinely open.
    """
    return group_key.split(":", 1)[0] in {
        GroupRelation.BYTES.value,
        GroupRelation.PAYLOAD.value,
        GroupRelation.DECODED.value,
    }


def is_bulk_eligible(group_key: str) -> bool:
    """Whether a group may be settled in bulk.

    **Exact relations only.** Byte, payload and decoded equality are proven
    facts about the audio, and a group of them differs only in metadata,
    artwork and location — so accepting the recommended keeper across hundreds
    of them is a reasonable thing to do in one action.

    Acoustic and text candidates are not, whatever they score. The brief is
    explicit: "never silently bulk-mark weak candidates as unwanted". A
    confirmed pair is excluded too — confirming equivalence is a judgement about
    two specific files, and the keeper within it deserves the same attention.
    """
    return audio_is_identical_for(group_key)


def bulk_acceptable(
    session: Session, library_id: UUID, group_keys: Sequence[str]
) -> tuple[list[str], list[dict[str, Any]]]:
    """Split ``group_keys`` into those a bulk accept may settle, and exceptions.

    The exceptions are the point. A bulk action over 400 groups will always
    contain some that cannot be settled — an unresolved recommendation, a group
    that is no longer a duplicate, one the owner has already decided — and the
    preview has to show them *before* anything is applied rather than reporting
    them afterwards.
    """
    eligible: list[str] = []
    exceptions: list[dict[str, Any]] = []
    settled = settling_groups(session, library_id, group_keys)

    for group_key in group_keys:
        if not is_bulk_eligible(group_key):
            exceptions.append(
                {
                    "group_key": group_key,
                    "reason": (
                        "only proven equality groups can be accepted in bulk. Acoustic "
                        "and text candidates need individual review."
                    ),
                }
            )
            continue

        recommendation = recommendation_for(session, library_id, group_key)
        if recommendation is None:
            exceptions.append(
                {"group_key": group_key, "reason": "no keeper recommendation has been computed"}
            )
            continue
        if recommendation.outcome != KeeperOutcome.RECOMMENDED.value:
            exceptions.append(
                {
                    "group_key": group_key,
                    "reason": recommendation.explanation.get(
                        "summary", f"the recommendation is '{recommendation.outcome}'"
                    ),
                }
            )
            continue

        state = group_state(session, library_id, group_key)
        if not state.members:
            exceptions.append(
                {"group_key": group_key, "reason": "this group no longer has any members"}
            )
            continue
        if state.dispositions:
            exceptions.append(
                {
                    "group_key": group_key,
                    "reason": (
                        "already decided. A bulk action never overwrites a decision "
                        "you have already made."
                    ),
                }
            )
            continue
        if state.stale_files:
            exceptions.append(
                {
                    "group_key": group_key,
                    "reason": (
                        f"{len(state.stale_files)} member(s) have changed since they were "
                        "last reviewed, so this group needs looking at again"
                    ),
                }
            )
            continue
        refusal = _bulk_refusal(
            session,
            library_id,
            group_key,
            {
                file_id: ReviewDisposition.KEEPER
                if file_id == recommendation.recommended_file_id
                else ReviewDisposition.UNWANTED
                for file_id, _revision in state.members
            },
            settled=group_key in settled,
        )
        if refusal is not None:
            exceptions.append({"group_key": group_key, "reason": refusal["reason"]})
            continue
        eligible.append(group_key)

    return eligible, exceptions
