"""The proposal rules, as a pure function of one evaluation unit.

No database, clock or filesystem. :func:`evaluate_unit` takes the facts and the
governing rule sets and returns proposals and what was held back (ADR-0029,
ADR-0031). A unit is a batching boundary and never means its files are copies of
each other; only a settlement set does.
"""

from __future__ import annotations

import itertools
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Final
from uuid import UUID, uuid5

from trackledger.analysis.declines import same
from trackledger.analysis.keeper import KeeperCandidate, recommend_keeper
from trackledger.catalogue.text import column_limit
from trackledger.enrichment.albums import unchanged
from trackledger.persistence.analysis import KeeperOutcome, ReviewDisposition
from trackledger.persistence.catalogue import FileKind, FileState, FileTags
from trackledger.persistence.planning import ActionBasis, ActionType, EvidenceClass
from trackledger.planning import portable
from trackledger.planning.answers import Answers, answer_proposals
from trackledger.planning.canonical import canonical_json, digest
from trackledger.planning.proposal import ACTION_NAMESPACE, EVALUATOR_VERSION, ProposedAction

__all__ = [
    "ACTION_NAMESPACE",
    "EVALUATOR_VERSION",
    "Artwork",
    "Decision",
    "EqualityGroup",
    "EquivalentPair",
    "Member",
    "ProposedAction",
    "Rules",
    "Suggestion",
    "Unit",
    "UnitResult",
    "copy_sets",
    "evaluate_unit",
    "evidence_fingerprint",
]

ARTWORK = "artwork"
_SKIPS_A_VALUE: Final = frozenset(
    {
        "value_may_be_truncated",
        "field_locked",
        "kept_by_rule",
        "accepted_suggestion_overruled",
        "does_not_fit_format",
    }
)
_FRONT_COVER = 3
_STRENGTH: Final = tuple(EvidenceClass)


@dataclass(frozen=True, slots=True)
class Artwork:
    sha256: str
    picture_type: int | None
    position: int
    width: int | None
    height: int | None
    size_bytes: int


@dataclass(frozen=True, slots=True)
class Member:
    """One revision that some group or pair refers to, and its file's state."""

    candidate: KeeperCandidate
    state: str
    kind: str
    current_revision_id: UUID | None
    artwork: tuple[Artwork, ...] = ()
    #: The ID3 versions of its tags, for what they can hold.
    versions: tuple[str, ...] = ()

    @property
    def is_up_to_date(self) -> bool:
        return (
            self.state == FileState.PRESENT.value
            and self.kind == FileKind.AUDIO_SUPPORTED.value
            and self.current_revision_id == self.candidate.revision_id
        )


@dataclass(frozen=True, slots=True)
class EqualityGroup:
    key: str
    relation: str
    #: ``(file_id, revision_id)``.
    members: tuple[tuple[UUID, UUID], ...]


@dataclass(frozen=True, slots=True)
class EquivalentPair:
    key: str
    automatic: bool
    members: tuple[tuple[UUID, UUID], tuple[UUID, UUID]]


@dataclass(frozen=True, slots=True)
class Decision:
    group_key: str
    file_id: UUID
    revision_id: UUID
    disposition: str
    source: str


@dataclass(frozen=True, slots=True)
class Suggestion:
    """An answered inheritance suggestion."""

    target_file_id: UUID
    target_revision_id: UUID
    source_file_id: UUID
    source_revision_id: UUID
    field: str
    value: str | None
    asset_sha256: str | None
    intent: str

    @property
    def proposed(self) -> str | None:
        return self.asset_sha256 if self.field == ARTWORK else _blank_to_none(self.value)


@dataclass(frozen=True, slots=True)
class Unit:
    #: Keyed by revision id.
    members: Mapping[UUID, Member]
    groups: tuple[EqualityGroup, ...] = ()
    pairs: tuple[EquivalentPair, ...] = ()
    #: Active ``distinct`` verdicts, as revision-id pairs.
    distinct: tuple[tuple[UUID, UUID], ...] = ()
    decisions: tuple[Decision, ...] = ()
    suggestions: tuple[Suggestion, ...] = ()
    #: Keyed by file id. Deliberately not part of the fingerprint (ADR-0060).
    answers: Mapping[UUID, Answers] = field(default_factory=dict)
    #: ``(field, same(value))`` by revision id. Not part of the fingerprint (ADR-0092).
    declined: Mapping[UUID, frozenset[tuple[str, str]]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Rules:
    """The rule sets that govern a proposal, with their version ids."""

    library_id: UUID
    policy_ids: tuple[UUID, ...]
    eligibility: Mapping[str, Any]
    ranking: Mapping[str, Any]
    metadata: Mapping[str, Any]
    #: Set while credits are tidied. Kept out of ``policy_ids``, which every other
    #: proposal is tied to (ADR-0075).
    credit_policy_id: UUID | None = None


@dataclass(slots=True)
class UnitResult:
    actions: list[ProposedAction] = field(default_factory=list)
    sets_considered: int = 0
    sets_held: int = 0
    #: ``(reason_code, group_key)``, one per thing held or skipped.
    held: list[tuple[str, str]] = field(default_factory=list)
    #: ``(file_id, value)`` for each value that keeps a copy from being removed.
    unremoved: list[tuple[UUID, str]] = field(default_factory=list)


@dataclass(slots=True)
class _Set:
    """Copies the rules may settle together."""

    keys: list[str]
    members: list[Member]
    #: ``(relation, file ids)`` for a union of equality groups.
    relations: list[tuple[str, frozenset[UUID]]]
    pair_class: EvidenceClass | None = None

    def evidence_class(self, a: UUID, b: UUID) -> EvidenceClass:
        if self.pair_class is not None:
            return self.pair_class
        shared = [EvidenceClass(r) for r, files in self.relations if a in files and b in files]
        if shared:
            return min(shared, key=_STRENGTH.index)
        return max((EvidenceClass(r) for r, _files in self.relations), key=_STRENGTH.index)


@dataclass(slots=True)
class _Draft:
    """A conclusion before identical ones are merged."""

    type: ActionType
    facet: str
    target: Member
    #: Every copy that supplies this conclusion; the retained copy for a quarantine.
    sources: dict[UUID, Member]
    changes: list[dict[str, Any]]
    basis: ActionBasis
    evidence_class: EvidenceClass
    keys: set[str]
    reasons: dict[tuple[str, str], None]
    member_count: int
    #: Copies not named as evidence whose removal waits for this all the same.
    waited_for_by: set[UUID] = field(default_factory=set)

    def merge_key(self) -> tuple[str, str, str, str, str]:
        counterpart = (
            str(next(iter(self.sources))) if self.type is ActionType.QUARANTINE_FILE else ""
        )
        return (
            self.type.value,
            str(self.target.candidate.file_id),
            self.facet,
            canonical_json(self.changes),
            counterpart,
        )

    def merge(self, other: _Draft) -> None:
        self.sources.update(other.sources)
        self.waited_for_by |= other.waited_for_by
        self.keys |= other.keys
        self.reasons.update(other.reasons)
        self.member_count = max(self.member_count, other.member_count)
        if other.basis is ActionBasis.OWNER:
            self.basis = ActionBasis.OWNER
        self.evidence_class = min(self.evidence_class, other.evidence_class, key=_STRENGTH.index)


def _blank_to_none(value: str | None) -> str | None:
    return value.strip() or None if value is not None else None


def _order(member: Member) -> tuple[str, str]:
    return (member.candidate.relative_path, str(member.candidate.file_id))


def evidence_fingerprint(unit: Unit) -> str:
    """Every fact the rules consult, and nothing that a rerun would renumber.

    Declines are left out so that one disturbs no other proposal (ADR-0092).
    """
    members = []
    for member in sorted(
        unit.members.values(),
        key=lambda m: (str(m.candidate.file_id), str(m.candidate.revision_id)),
    ):
        c = member.candidate
        members.append(
            {
                "file_id": c.file_id,
                "revision_id": c.revision_id,
                "current_revision_id": member.current_revision_id,
                "state": member.state,
                "kind": member.kind,
                "relative_path": c.relative_path,
                "sha256": c.sha256,
                "parse_status": c.parse_status,
                "container": c.container,
                "audio_codec": c.audio_codec,
                "lossless": c.lossless,
                "bit_depth": c.bit_depth,
                "bitrate_bps": c.bitrate_bps,
                "bitrate_source": c.bitrate_source,
                "sample_rate_hz": c.sample_rate_hz,
                "channels": c.channels,
                "duration_seconds": c.duration_seconds,
                "tags": c.tags,
                "artwork": [
                    [a.position, a.sha256, a.picture_type, a.width, a.height, a.size_bytes]
                    for a in sorted(member.artwork, key=lambda a: (a.position, a.sha256))
                ],
            }
        )
    return digest(
        {
            "members": members,
            "groups": sorted(group.key for group in unit.groups),
            "pairs": sorted([pair.key, pair.automatic] for pair in unit.pairs),
            "distinct": sorted(sorted([str(a), str(b)]) for a, b in unit.distinct),
            "decisions": sorted(
                [d.group_key, str(d.file_id), str(d.revision_id), d.disposition, d.source]
                for d in unit.decisions
            ),
            "suggestions": sorted(
                {
                    canonical_json(
                        [
                            s.target_revision_id,
                            s.source_revision_id,
                            s.field,
                            s.asset_sha256 if s.field == ARTWORK else s.value,
                            s.intent,
                        ]
                    )
                    for s in unit.suggestions
                }
            ),
        }
    )


def _settlement_sets(unit: Unit) -> list[_Set]:
    """Overlapping equality groups as one set; each confirmed pair on its own.

    The union is never extended through a pair: that would claim a transitivity
    nobody judged (ADR-0031).
    """
    parent: dict[UUID, UUID] = {}

    def find(node: UUID) -> UUID:
        while parent.setdefault(node, node) != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    groups = sorted(unit.groups, key=lambda g: g.key)
    for group in groups:
        for file_id, _revision in group.members[1:]:
            parent[find(file_id)] = find(group.members[0][0])

    unions: dict[UUID, tuple[_Set, set[UUID]]] = {}
    for group in groups:
        root = find(group.members[0][0])
        union, seen = unions.setdefault(root, (_Set([], [], []), set()))
        union.keys.append(group.key)
        union.relations.append((group.relation, frozenset(f for f, _r in group.members)))
        for _file_id, revision_id in group.members:
            if revision_id not in seen:
                seen.add(revision_id)
                union.members.append(unit.members[revision_id])

    sets = [union for union, _seen in unions.values()]
    for pair in sorted(unit.pairs, key=lambda p: p.key):
        pair_class = (
            EvidenceClass.RULE_ACCEPTED if pair.automatic else EvidenceClass.OWNER_CONFIRMED
        )
        sets.append(_Set([pair.key], [unit.members[r] for _f, r in pair.members], [], pair_class))
    for one in sets:
        one.members.sort(key=_order)
    return sorted(sets, key=lambda s: s.keys[0])


@dataclass(slots=True)
class _Intent:
    """The owner's current decisions, read per file."""

    protected: set[UUID]
    unwanted: set[UUID]


def _intent(unit: Unit) -> _Intent:
    current = {m.candidate.file_id: m.current_revision_id for m in unit.members.values()}
    live = [d for d in unit.decisions if current.get(d.file_id) == d.revision_id]
    unwanted = ReviewDisposition.UNWANTED.value
    return _Intent(
        protected={d.file_id for d in live if d.disposition != unwanted},
        unwanted={d.file_id for d in live if d.disposition == unwanted},
    )


def _hold_whole_set(unit: Unit, group: _Set) -> str | None:
    if not all(member.is_up_to_date for member in group.members):
        return "evidence_out_of_date"
    revisions = {m.candidate.file_id: m.candidate.revision_id for m in group.members}
    keys = set(group.keys)
    if any(
        d.group_key in keys and revisions.get(d.file_id, d.revision_id) != d.revision_id
        for d in unit.decisions
    ):
        return "stale_decision"
    ids = set(revisions.values())
    if any(a in ids and b in ids for a, b in unit.distinct):
        return "marked_distinct"
    if not any(member.candidate.is_valid for member in group.members):
        return "no_valid_file"
    return None


def _owner_keepers(unit: Unit, group: _Set) -> list[Member]:
    """The copies in this set the owner chose as keeper, playable or not."""
    keys = set(group.keys)
    chosen = {
        d.file_id
        for d in unit.decisions
        if d.group_key in keys and d.disposition == ReviewDisposition.KEEPER.value
    }
    return [m for m in group.members if m.candidate.file_id in chosen]


def _choose_keeper(
    unit: Unit, group: _Set, intent: _Intent, rules: Rules
) -> tuple[Member | None, dict[str, str] | None, str | None]:
    """``(keeper, why, hold reason)``."""
    owned = _owner_keepers(unit, group)
    if owned:
        pool = [m for m in owned if m.candidate.is_valid]
        if not pool:
            return None, None, "keeper_not_playable"
    else:
        pool = [
            m
            for m in group.members
            if m.candidate.file_id not in intent.unwanted and m.candidate.is_valid
        ]
        if not pool:
            return None, None, "no_surviving_copy"

    why: dict[str, str] | None = None
    if len(pool) == 1:
        keeper = pool[0]
    else:
        decision = recommend_keeper(
            [m.candidate for m in pool],
            lossy_floor_bps=rules.ranking["lossy_floor_bps"],
            path_preferences=rules.ranking["path_preferences"],
            audio_is_identical=group.pair_class is None,
        )
        if decision.outcome is not KeeperOutcome.RECOMMENDED:
            return None, None, "quality_incomparable"
        keeper = next(m for m in pool if m.candidate.file_id == decision.recommended_file_id)
        why = {"code": decision.reason_code, "message": str(decision.explanation["summary"])}
    path = keeper.candidate.relative_path
    if owned:
        why = {"code": "owner_keeper", "message": f"You chose {path} as the copy to keep."}
    elif why is None:
        why = {"code": "only_candidate", "message": f"{path} is the only copy that can be kept."}
    return keeper, why, None


def _relation_reason(evidence: EvidenceClass) -> dict[str, str]:
    message = {
        EvidenceClass.BYTES: "The two files are byte-for-byte identical.",
        EvidenceClass.PAYLOAD: "The two files hold the same encoded audio.",
        EvidenceClass.DECODED: "The two files decode to identical audio.",
        EvidenceClass.OWNER_CONFIRMED: "You confirmed these two files are the same recording.",
        EvidenceClass.RULE_ACCEPTED: "Your recording rules accepted these as the same recording.",
    }[evidence]
    return {"code": f"relation_{evidence.value}", "message": message}


def _reasons(*reasons: dict[str, str]) -> dict[tuple[str, str], None]:
    return {(r["code"], r["message"]): None for r in reasons}


def _eligible(rules: Rules, evidence: EvidenceClass) -> str | None:
    """The hold reason if the policy may not remove on this evidence, else ``None``."""
    if evidence is EvidenceClass.RULE_ACCEPTED:
        ok = rules.eligibility["rule_accepted_pairs"]
        return None if ok else "rule_accepted_pair_needs_review"
    if evidence is EvidenceClass.OWNER_CONFIRMED:
        ok = rules.eligibility["owner_confirmed_pairs"]
    else:
        ok = evidence.value in rules.eligibility["relations"]
    return None if ok else "relation_not_eligible"


def _survivor_reason(retained: Member, unkept: str, chosen: list[Member]) -> dict[str, str]:
    """Why a kept copy is only what would remain; ``unkept`` is why no keeper was chosen."""
    path = retained.candidate.relative_path
    if unkept == "keeper_not_playable":
        names = " and ".join(m.candidate.relative_path for m in chosen)
        return {
            "code": "surviving_copy_keeper_not_playable",
            "message": (
                f"The copy you chose to keep, {names}, is not playable. {path} is a playable "
                "copy that would remain, not a recommendation."
            ),
        }
    return {
        "code": "surviving_copy_kept_elsewhere",
        "message": (
            f"You marked every playable copy here as unwanted, but kept {path} in another "
            "group, so it remains."
        ),
    }


def _quarantines(
    group: _Set,
    intent: _Intent,
    keeper: Member | None,
    why: dict[str, str] | None,
    rules: Rules,
    hold: list[str],
    unkept: str | None,
    chosen: list[Member],
) -> list[_Draft]:
    """``unkept`` is why there is no ``keeper``, and ``chosen`` the owner's own choices."""
    drafts = []
    survivors = [
        m
        for m in group.members
        if m.candidate.is_valid
        and (m.candidate.file_id not in intent.unwanted or m.candidate.file_id in intent.protected)
    ]
    for target in group.members:
        file_id = target.candidate.file_id
        if file_id in intent.protected:
            if file_id in intent.unwanted:
                hold.append("contradictory_decisions")
            continue
        if keeper is not None and keeper.candidate.file_id == file_id:
            continue
        owner = file_id in intent.unwanted
        if owner:
            retained = keeper or next(
                (m for m in survivors if m.candidate.file_id != file_id), None
            )
            if retained is None:
                hold.append("no_surviving_copy")
                continue
        elif keeper is not None:
            retained = keeper
        else:
            continue
        retained_id = retained.candidate.file_id
        evidence = group.evidence_class(file_id, retained_id)
        reasons = [_relation_reason(evidence)]
        if owner:
            reasons.append(
                {"code": "owner_unwanted", "message": "You marked this copy as unwanted."}
            )
        else:
            refused = _eligible(rules, evidence)
            if refused is not None:
                hold.append(refused)
                continue
        if unkept is not None:
            reasons.append(_survivor_reason(retained, unkept, chosen))
        elif why is not None:
            reasons.append(why)
        drafts.append(
            _Draft(
                type=ActionType.QUARANTINE_FILE,
                facet="state",
                target=target,
                sources={retained_id: retained},
                changes=[{"field": "state", "before": "present", "after": "quarantined"}],
                basis=ActionBasis.OWNER if owner else ActionBasis.POLICY,
                evidence_class=evidence,
                keys=set(group.keys),
                reasons=_reasons(*reasons),
                member_count=len(group.members),
            )
        )
    return drafts


def _value(member: Member, name: str) -> str | None:
    return _blank_to_none(member.candidate.tags.get(name))


def _may_be_truncated(name: str, value: str) -> bool:
    """A stored value at its column limit may have been cut off (ADR-0012)."""
    limit = column_limit(FileTags, name)
    return limit is not None and len(value) >= limit - 1


def _contradicts(
    keeper: Member, donor: Member, release_fields: list[str], typed: Mapping[str, str]
) -> bool:
    """A value the owner typed stands for what the kept copy says."""
    return any(
        (mine := typed.get(name) or _value(keeper, name)) is not None
        and (theirs := _value(donor, name)) is not None
        and mine != theirs
        for name in release_fields
    )


def _change(keeper: Member, name: str, after: str) -> dict[str, Any]:
    before = keeper.candidate.tags.get(name)
    return {"field": name, "before": before if _value(keeper, name) else None, "after": after}


class _Metadata:
    """Tag and artwork proposals into one set's keeper, from its other copies."""

    def __init__(
        self,
        group: _Set,
        keeper: Member,
        why: dict[str, str],
        rules: Rules,
        suggestions: tuple[Suggestion, ...],
        hold: list[str],
        answers: Answers | None,
        declined: Mapping[UUID, frozenset[tuple[str, str]]],
    ) -> None:
        self.typed: Mapping[str, str] = {} if answers is None else answers.typed
        self.locked: frozenset[str] = frozenset() if answers is None else answers.locked
        self.kept: frozenset[str] = frozenset() if answers is None else answers.kept
        self.answers = answers
        #: While a cover answer counts, the only image a copy may offer.
        self.covering = None if answers is None else answers.covering
        self.group = group
        self.keeper = keeper
        self.why = why
        self.hold = hold
        self.release_fields: list[str] = list(rules.metadata["release_fields"])
        self.recording_fields: list[str] = list(rules.metadata["recording_fields"])
        self.most = int(rules.metadata["max_competing_values"])
        self.donors = [m for m in group.members if m is not keeper]
        mine = [
            s
            for s in suggestions
            if s.target_file_id == keeper.candidate.file_id
            and s.target_revision_id == keeper.candidate.revision_id
        ]
        self.declined: frozenset[tuple[str, str]] = frozenset().union(
            *(declined.get(m.candidate.revision_id, frozenset()) for m in group.members)
        )
        by_revision = {m.candidate.revision_id: m for m in self.donors}
        self.accepted = [
            (s, by_revision[s.source_revision_id])
            for s in mine
            if s.intent == "accepted"
            and s.source_revision_id in by_revision
            and s.proposed is not None
            and not self._declined(s.field, s.proposed)
        ]
        self.truncated: set[tuple[UUID, str]] = set()
        overruled = {
            (s.field, s.proposed)
            for s, _donor in self.accepted
            if s.field in self.locked
            or self.typed.get(s.field, s.proposed) != s.proposed
            or (
                s.field == ARTWORK
                and self.covering is not None
                and self.covering.asset_sha256 != s.asset_sha256
            )
        }
        self.accepted = [
            (s, donor) for s, donor in self.accepted if (s.field, s.proposed) not in overruled
        ]
        hold += [
            "kept_by_rule" if name in self.kept else "accepted_suggestion_overruled"
            for name, _value in overruled
        ]

    def _declined(self, name: str, value: str) -> bool:
        return (name, same(name, value)) in self.declined

    def _fits(self, name: str, value: str) -> bool:
        """Whether the kept copy's format can hold the value (ADR-0084)."""
        keeper = self.keeper
        return portable.fits(keeper.candidate.relative_path, name, value, keeper.versions)

    def _written(self, name: str, value: str) -> str | None:
        keeper = self.keeper
        return portable.plain(keeper.candidate.relative_path, name, value, keeper.versions)

    def _writable(self, drafts: list[_Draft]) -> list[_Draft]:
        """The drafts the kept copy's format can hold, numbers in the form it writes them."""
        found = [d for d in drafts if all(self._fits(c["field"], c["after"]) for c in d.changes)]
        same = {(d.facet, canonical_json(d.changes)): d for d in found}
        for draft in drafts:
            if draft in found:
                continue
            changes = []
            for change in draft.changes:
                name, after = change["field"], change["after"]
                # What the owner typed is written as typed or not at all.
                written = None if name in self.typed else self._written(name, after)
                if written is None:
                    self.hold.append("does_not_fit_format")
                    break
                if written != _value(self.keeper, name):
                    changes.append({**change, "after": written})
            else:
                if not changes:
                    continue
                key = (draft.facet, canonical_json(changes))
                if key in same:
                    # Left as it is, so that it keeps its id and its approval.
                    same[key].waited_for_by.update(draft.sources)
                else:
                    draft.changes = changes
                    same[key] = draft
                    found.append(draft)
        return found

    def would_lose(self, target: Member, remaining: list[Member]) -> list[str]:
        """Values only ``target`` holds that the kept copy's format cannot take (ADR-0084)."""
        answers = self.answers
        supplied = [(s.field, s.proposed) for s, _donor in self.accepted]
        if answers is not None:
            for source in (answers.match, answers.release):
                supplied += [] if source is None else [(f.field, f.value) for f in source.fields]
        lost = []
        for name in (*self.recording_fields, *self.release_fields):
            value = _value(target, name)
            if (
                value is None
                or _value(self.keeper, name) is not None
                or self._written(name, value) is not None
                # Never copied, whatever the format.
                or _may_be_truncated(name, value)
                or name in self.typed
                or name in self.locked
                or self._declined(name, value)
                or any(unchanged(name, _value(m, name), value) for m in remaining)
                or any(
                    field_ == name and new is not None and self._written(name, new) is not None
                    for field_, new in supplied
                )
            ):
                continue
            lost.append(f"{name.replace('_', ' ')} {value}")
        return lost

    def _held(self, name: str) -> str:
        return "kept_by_rule" if name in self.kept else "field_locked"

    def _usable(self, donor: Member, name: str, value: str) -> bool:
        if self._declined(name, value):
            return False
        if _may_be_truncated(name, value):
            seen = (donor.candidate.file_id, name)
            if seen not in self.truncated:
                self.truncated.add(seen)
                self.hold.append("value_may_be_truncated")
            return False
        return True

    def _blank_filled_by(
        self, facet: str, sources: list[Member], changes: list[dict[str, Any]]
    ) -> str:
        opening = "The kept copy has no value here; "
        albums = {_value(m, "album") for m in sources}
        if facet == "release" and len(sources) > 1 and len(albums) == 1 and None not in albums:
            return f"{opening}{len(sources)} copies of the same album do."
        if facet == ARTWORK:
            return f"{opening}{min(sources, key=_order).candidate.relative_path} does."
        holders = [m for m in sources if all(_value(m, c["field"]) == c["after"] for c in changes)]
        if not holders:
            return f"{opening}{len(sources)} other copies do between them."
        return f"{opening}{min(holders, key=_order).candidate.relative_path} does."

    def _draft(
        self,
        kind: ActionType,
        facet: str,
        sources: list[Member],
        changes: list[dict[str, Any]],
        basis: ActionBasis,
    ) -> _Draft:
        first = min(sources, key=_order)
        evidence = self.group.evidence_class(self.keeper.candidate.file_id, first.candidate.file_id)
        source_reason = (
            {
                "code": "owner_accepted_suggestion",
                "message": f"You accepted this from {first.candidate.relative_path}.",
            }
            if basis is ActionBasis.OWNER
            else {"code": "fills_blank", "message": self._blank_filled_by(facet, sources, changes)}
        )
        return _Draft(
            type=kind,
            facet=facet,
            target=self.keeper,
            sources={m.candidate.file_id: m for m in sources},
            changes=changes,
            basis=basis,
            evidence_class=evidence,
            keys=set(self.group.keys),
            reasons=_reasons(_relation_reason(evidence), self.why, source_reason),
            member_count=len(self.group.members),
        )

    def _accepted_values(self, name: str) -> dict[str, list[Member]]:
        found: dict[str, list[Member]] = {}
        for suggestion, donor in self.accepted:
            value = suggestion.proposed
            if suggestion.field == name and value is not None and self._usable(donor, name, value):
                found.setdefault(value, []).append(donor)
        return found

    def recording(self) -> list[_Draft]:
        drafts = []
        for name in self.recording_fields:
            values = self._accepted_values(name)
            basis = ActionBasis.OWNER
            if values:
                values.pop(_value(self.keeper, name) or "", None)
            elif _value(self.keeper, name) is None:
                basis = ActionBasis.POLICY
                for donor in self.donors:
                    value = _value(donor, name)
                    if value is not None and self._usable(donor, name, value):
                        values.setdefault(value, []).append(donor)
                if len(values) > self.most:
                    self.hold.append("too_many_competing_values")
                    continue
            if name in self.typed:
                # A copy offering exactly what was typed keeps its proposal and approval.
                wanted = self.typed[name]
                values = {wanted: values[wanted]} if wanted in values else {}
            elif name in self.locked and values:
                self.hold.append(self._held(name))
                continue
            drafts += [
                self._draft(
                    ActionType.SET_TAG_FIELDS,
                    name,
                    sources,
                    [_change(self.keeper, name, value)],
                    basis,
                )
                for value, sources in sorted(values.items())
            ]
        return drafts

    def release(self) -> list[_Draft]:
        drafts = []
        for draft in self._release():
            locked = [c["field"] for c in draft.changes if c["field"] in self.locked]
            if locked:
                self.hold.append(self._held(locked[0]))
            else:
                drafts.append(draft)
        return drafts

    def _release(self) -> list[_Draft]:
        """Release fields move together, from copies that agree (ADR-0031)."""
        accepted = {name: self._accepted_values(name) for name in self.release_fields}
        accepted = {name: values for name, values in accepted.items() if values}
        if accepted:
            return self._accepted_release(accepted)

        combos = self._release_combos()
        # A copy holding part of what another holds agrees with it.
        sets = {combo: set(combo) for combo in combos}
        whole = [c for c in combos if not any(sets[c] < sets[other] for other in combos)]
        for combo in list(combos):
            if combo not in whole:
                for other in whole:
                    if sets[combo] < sets[other]:
                        combos[other] = combos[other] + combos[combo]
        if len(whole) > self.most:
            self.hold.append("too_many_competing_values")
            return []
        return [
            self._draft(
                ActionType.SET_TAG_FIELDS,
                "release",
                combos[combo],
                [_change(self.keeper, name, value) for name, value in combo],
                ActionBasis.POLICY,
            )
            for combo in sorted(whole)
        ]

    def _release_combos(self) -> dict[tuple[tuple[str, str], ...], list[Member]]:
        """What the copies would fill, and which copies would fill it.

        Copies naming one album and disagreeing on nothing count as one release
        (ADR-0036); every other copy speaks only for itself.
        """
        blanks = [n for n in self.release_fields if _value(self.keeper, n) is None]
        albums: dict[str, list[Member]] = {}
        alone: list[list[Member]] = []
        for donor in self.donors:
            if _contradicts(self.keeper, donor, self.release_fields, self.typed):
                continue
            album = _value(donor, "album")
            if album is None:
                alone.append([donor])
            else:
                albums.setdefault(album, []).append(donor)
        releases = []
        for donors in albums.values():
            agree = all(
                len({v for m in donors if (v := _value(m, name)) is not None}) <= 1
                for name in self.release_fields
            )
            releases += [donors] if agree else [[donor] for donor in donors]

        combos: dict[tuple[tuple[str, str], ...], list[Member]] = {}
        for donors in releases + alone:
            filled: dict[str, str] = {}
            contributing = []
            for donor in donors:
                found = {
                    name: value
                    for name in blanks
                    if (value := _value(donor, name)) is not None
                    and self._usable(donor, name, value)
                }
                if found:
                    filled |= found
                    contributing.append(donor)
            combo = tuple((name, filled[name]) for name in blanks if name in filled)
            if combo:
                combos.setdefault(combo, []).extend(contributing)
        return combos

    def _accepted_release(self, accepted: dict[str, dict[str, list[Member]]]) -> list[_Draft]:
        names = [n for n in self.release_fields if n in accepted]
        drafts = []
        # One proposal unless a field has two accepted values.
        for chosen in itertools.product(*(sorted(accepted[n]) for n in names)):
            wanted = [
                (name, value)
                for name, value in zip(names, chosen, strict=True)
                if value != _value(self.keeper, name)
            ]
            sources = [m for name, value in wanted for m in accepted[name][value]]
            if wanted:
                drafts.append(
                    self._draft(
                        ActionType.SET_TAG_FIELDS,
                        "release",
                        sources,
                        [_change(self.keeper, name, value) for name, value in wanted],
                        ActionBasis.OWNER,
                    )
                )
        return drafts

    def artwork(self) -> list[_Draft]:
        if self.keeper.artwork:
            return []
        accepted: dict[str, list[Member]] = {}
        for suggestion, donor in self.accepted:
            if suggestion.field == ARTWORK and suggestion.asset_sha256 is not None:
                accepted.setdefault(suggestion.asset_sha256, []).append(donor)
        basis = ActionBasis.OWNER
        if not accepted:
            basis = ActionBasis.POLICY
            holders: dict[str, list[Member]] = {}
            for donor in self.donors:
                if _contradicts(self.keeper, donor, self.release_fields, self.typed):
                    continue
                for image in donor.artwork:
                    if not self._declined(ARTWORK, image.sha256):
                        holders.setdefault(image.sha256, []).append(donor)
            if self.covering is not None:
                holders = {
                    sha: donors
                    for sha, donors in holders.items()
                    if sha == self.covering.asset_sha256
                }
            if holders:
                best = min(
                    (a for donor in self.donors for a in donor.artwork if a.sha256 in holders),
                    key=lambda a: (
                        a.picture_type != _FRONT_COVER,
                        -((a.width or 0) * (a.height or 0)),
                        -a.size_bytes,
                        a.sha256,
                    ),
                )
                accepted = {best.sha256: holders[best.sha256]}
        if self.covering is not None:
            # Keeping or removing names no image, so none is left.
            accepted = {
                sha: donors for sha, donors in accepted.items() if sha == self.covering.asset_sha256
            }
        return [
            self._draft(
                ActionType.SET_ARTWORK,
                ARTWORK,
                sources,
                [{"field": ARTWORK, "before": None, "after": sha}],
                basis,
            )
            for sha, sources in sorted(accepted.items())
        ]


def _count_unused_acceptances(
    unit: Unit,
    sets: list[_Set],
    keepers: list[Member | None],
    result: UnitResult,
) -> None:
    """An accepted transfer that no set can honour is reported, not dropped."""
    seen: set[tuple[UUID, UUID, str, str | None]] = set()
    for s in unit.suggestions:
        ident = (s.target_revision_id, s.source_revision_id, s.field, s.proposed)
        if s.intent != "accepted" or ident in seen:
            continue
        seen.add(ident)
        holding = [
            (group, keeper)
            for group, keeper in zip(sets, keepers, strict=True)
            if any(m.candidate.revision_id == s.target_revision_id for m in group.members)
        ]
        if not holding:
            # Its file is here at a later revision, or is no longer a copy.
            changed = any(
                m.candidate.file_id == s.target_file_id for group in sets for m in group.members
            )
            code = (
                "accepted_answer_needs_another_look"
                if changed
                else "accepted_suggestion_not_copies"
            )
            result.held.append((code, f"file:{s.target_file_id}"))
            continue
        kept = [
            group
            for group, keeper in holding
            if keeper is not None and keeper.candidate.revision_id == s.target_revision_id
        ]
        if not kept:
            result.held.append(("accepted_suggestion_target_not_kept", holding[0][0].keys[0]))
        elif not any(
            m.candidate.revision_id == s.source_revision_id for g in kept for m in g.members
        ):
            result.held.append(("accepted_suggestion_source_unavailable", kept[0].keys[0]))


def _finalise(draft: _Draft, rules: Rules, fingerprint: str) -> ProposedAction:
    target = draft.target.candidate
    first = min(draft.sources.values(), key=_order).candidate
    if draft.type is ActionType.QUARANTINE_FILE:
        parameters: dict[str, Any] = {
            "retained_file_id": str(first.file_id),
            "retained_revision_id": str(first.revision_id),
        }
    else:
        parameters = {
            "source_file_id": str(first.file_id),
            "source_revision_id": str(first.revision_id),
        }
        if draft.type is ActionType.SET_ARTWORK:
            sha = draft.changes[0]["after"]
            parameters["asset_sha256"] = sha
            parameters["picture_type"] = next(
                (
                    a.picture_type
                    for m in draft.sources.values()
                    for a in m.artwork
                    if a.sha256 == sha
                ),
                None,
            )
        else:
            parameters["fields"] = {c["field"]: c["after"] for c in draft.changes}
    action_key = digest(
        {
            "identity": 1,
            "evaluator_version": EVALUATOR_VERSION,
            "library_id": rules.library_id,
            "type": draft.type.value,
            "facet": draft.facet,
            "target_file_id": target.file_id,
            "target_revision_id": target.revision_id,
            "parameters": parameters,
            "policies": sorted(str(p) for p in rules.policy_ids),
            "evidence_fingerprint": fingerprint,
        }
    )

    def described(c: KeeperCandidate) -> dict[str, str]:
        return {
            "file_id": str(c.file_id),
            "revision_id": str(c.revision_id),
            "path": c.relative_path,
        }

    evidence: dict[str, Any] = {
        "target": described(target),
        "counterpart": described(first),
        "group_keys": sorted(draft.keys),
        "member_count": draft.member_count,
    }
    if draft.type is not ActionType.QUARANTINE_FILE:
        sources = sorted(draft.sources.values(), key=_order)
        evidence["sources"] = [str(m.candidate.file_id) for m in sources]
        evidence["source_revisions"] = {
            str(m.candidate.file_id): str(m.candidate.revision_id) for m in sources
        }
    if draft.type is ActionType.SET_TAG_FIELDS:
        # An accepted value need not be spelled as any source's tag; then all are named.
        evidence["field_sources"] = {
            c["field"]: [
                str(m.candidate.file_id) for m in sources if _value(m, c["field"]) == c["after"]
            ]
            or evidence["sources"]
            for c in draft.changes
        }
    return ProposedAction(
        id=uuid5(ACTION_NAMESPACE, action_key),
        action_key=action_key,
        type=draft.type.value,
        facet=draft.facet,
        target_file_id=target.file_id,
        target_revision_id=target.revision_id,
        counterpart_file_id=first.file_id,
        counterpart_revision_id=first.revision_id,
        parameters=parameters,
        changes=draft.changes,
        basis=draft.basis.value,
        evidence_class=draft.evidence_class.value,
        evidence_fingerprint=fingerprint,
        evidence=evidence,
        reasons=[{"code": code, "message": message} for code, message in draft.reasons],
        policy_ids=rules.policy_ids,
    )


def _with_dependencies(
    actions: list[ProposedAction], waits: Mapping[str, list[UUID]]
) -> list[ProposedAction]:
    """A copy is only removed after everything taken from it has been decided."""
    takes_from = {source: list(ids) for source, ids in waits.items()}
    for action in actions:
        for source in action.evidence.get("sources", []):
            takes_from.setdefault(source, []).append(action.id)
    return [
        replace(a, depends_on=tuple(sorted(set(takes_from.get(str(a.target_file_id), [])))))
        if a.type == ActionType.QUARANTINE_FILE.value
        else a
        for a in actions
    ]


def _from_answers(
    unit: Unit, rules: Rules, drafts: list[_Draft], result: UnitResult
) -> list[ProposedAction]:
    actions = []
    for file_id, answers in sorted(unit.answers.items()):
        mine = [d for d in drafts if d.target.candidate.file_id == file_id]
        proposals, held = answer_proposals(
            answers,
            library_id=rules.library_id,
            # The metadata preference is the last of the governing sets.
            policy_id=rules.policy_ids[-1],
            already={
                (change["field"], change["after"])
                for draft in mine
                if draft.type is not ActionType.QUARANTINE_FILE
                for change in draft.changes
            },
            release_already={
                frozenset((change["field"], change["after"]) for change in draft.changes)
                for draft in mine
                if draft.facet == "release"
            },
            being_removed=any(d.type is ActionType.QUARANTINE_FILE for d in mine),
        )
        actions += proposals
        result.held += [(code, f"file:{file_id}") for code in held]
    return actions


def copy_sets(unit: Unit) -> list[list[UUID]]:
    """The files of each set of identical copies; a confirmed pair is not one.

    A file that has changed since it was compared may no longer be identical.
    """
    return [
        [m.candidate.file_id for m in group.members if m.is_up_to_date]
        for group in _settlement_sets(unit)
        if group.pair_class is None
    ]


def held_by_copies(unit: Unit, names: Collection[str]) -> dict[UUID, set[str]]:
    """``{file_id: fields}`` that some live file in one of its sets has a value for.

    Whether or not the value is offered: it may be held back.
    """
    held: dict[UUID, set[str]] = {}
    for group in _settlement_sets(unit):
        live = [m for m in group.members if m.is_up_to_date]
        have = {name for name in names if any(_value(m, name) for m in live)}
        for member in group.members:
            held.setdefault(member.candidate.file_id, set()).update(have)
    return held


def evaluate_unit(unit: Unit, rules: Rules) -> UnitResult:
    """Settle every set in one unit."""
    result = UnitResult()
    intent = _intent(unit)
    drafts: list[_Draft] = []
    unremoved: set[UUID] = set()
    sets = _settlement_sets(unit)
    keepers: list[Member | None] = []

    for group in sets:
        result.sets_considered += 1
        hold: list[str] = []
        keeper: Member | None = None
        stays = False
        reason = _hold_whole_set(unit, group)
        if reason is not None:
            hold.append(reason)
        else:
            keeper, why, reason = _choose_keeper(unit, group, intent, rules)
            if reason is not None:
                hold.append(reason)
            removals = _quarantines(
                group,
                intent,
                keeper,
                why,
                rules,
                hold,
                reason,
                _owner_keepers(unit, group),
            )
            drafts += removals
            if keeper is not None and why is not None:
                metadata = _Metadata(
                    group,
                    keeper,
                    why,
                    rules,
                    unit.suggestions,
                    hold,
                    unit.answers.get(keeper.candidate.file_id),
                    unit.declined,
                )
                drafts += metadata._writable(metadata.recording() + metadata.release())
                drafts += metadata.artwork()
                going = {d.target.candidate.file_id for d in removals}
                remaining = [m for m in group.members if m.candidate.file_id not in going]
                for removal in removals:
                    lost = metadata.would_lose(removal.target, remaining)
                    if lost:
                        stays = True
                        hold.append("does_not_fit_format")
                        file_id = removal.target.candidate.file_id
                        unremoved.add(file_id)
                        result.unremoved += [(file_id, value) for value in lost]
        keepers.append(keeper)
        # These skip a value and do not hold the set.
        if stays or any(code not in _SKIPS_A_VALUE for code in hold):
            result.sets_held += 1
        # Counted one each; every other reason once per set.
        each = ("value_may_be_truncated", "accepted_suggestion_overruled")
        reasons = [c for c in dict.fromkeys(hold) if c not in each]
        reasons += [c for c in hold if c in each]
        result.held += [(code, group.keys[0]) for code in reasons]

    _count_unused_acceptances(unit, sets, keepers, result)
    # Another set of the same copies does not remove it either.
    drafts = [
        d
        for d in drafts
        if d.type is not ActionType.QUARANTINE_FILE or d.target.candidate.file_id not in unremoved
    ]

    merged: dict[tuple[str, str, str, str, str], _Draft] = {}
    for draft in drafts:
        key = draft.merge_key()
        if key in merged:
            merged[key].merge(draft)
        else:
            merged[key] = draft
    fingerprint = evidence_fingerprint(unit) if merged else ""
    actions: dict[UUID, ProposedAction] = {}
    waits: dict[str, list[UUID]] = {}
    for draft in merged.values():
        action = _finalise(draft, rules, fingerprint)
        actions.setdefault(action.id, action)
        for file_id in draft.waited_for_by:
            waits.setdefault(str(file_id), []).append(action.id)
    for action in _from_answers(unit, rules, list(merged.values()), result):
        actions.setdefault(action.id, action)
    result.actions = _with_dependencies(sorted(actions.values(), key=lambda a: str(a.id)), waits)
    return result
