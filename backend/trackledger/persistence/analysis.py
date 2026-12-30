"""Analysis models for release 0.3: evidence, groups, pairs and decisions.

Five ideas shape this schema, and each one is a thing that would be wrong if it
were done the obvious way instead.

**Equality is grouped; similarity is paired.** Byte, payload and decoded
equality are genuinely transitive within one comparison domain, so they produce
:class:`DuplicateGroup` rows — one group and N members, not N² pairs. A group of
500 identical files is 501 rows, not 124,750. Fingerprint and text similarity
are *not* transitive — A resembling B and B resembling C does not make A and C
interchangeable — so they produce :class:`DuplicateEdge` rows, where the pair is
the unit of truth and stays visible as one.
See [ADR-0018](../../../docs/adr/0018-equality-groups-and-fuzzy-pairs.md).

**Comparability is part of the key, not a check somebody has to remember.** A
payload hash means nothing unless you know which algorithm produced it and for
which codec; a decoded hash means nothing without its sample format, rate and
channel count. Those are baked into
:attr:`DuplicateGroup.group_key`, so two hashes from incompatible domains cannot
land in the same group — not because the code checks, but because they compute
different keys.

**Evidence records its own staleness.** Every row carries the algorithm version
and a hash of the configuration that produced it. An unchanged revision whose
algorithm version still matches is reused; anything else is recomputed. That is
what makes incremental analysis the normal path rather than an optimisation.

**A decision is scoped to a revision, and is never deleted.** When a file's
bytes change, the decisions made against the old revision are not silently
carried forward and not silently discarded: they are visibly stale and asked
about again. Revoking is a timestamp, not a ``DELETE``.

**Nothing here is an action.** These tables hold evidence and intent. Release
0.4 turns intent into proposals, and 0.7 executes them. 0.3 writes nothing to
the library, which is why there is no ``action``, ``batch`` or ``journal`` table
in this module.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from trackledger.persistence.base import Base, JsonDict, utcnow_column

__all__ = [
    "AnalysisRun",
    "AnalysisStatus",
    "BlockKind",
    "DeclineRevokeReason",
    "DeclinedValue",
    "DuplicateEdge",
    "DuplicateGroup",
    "DuplicateGroupMember",
    "EdgeClassification",
    "EvidenceBlock",
    "EvidenceMechanism",
    "EvidenceStatus",
    "FileEvidence",
    "GroupRelation",
    "InheritanceIntent",
    "InheritanceSuggestion",
    "KeeperOutcome",
    "KeeperRecommendation",
    "LibraryOperation",
    "OperationKind",
    "PairDecision",
    "PairVerdict",
    "ReviewDecision",
    "ReviewDisposition",
]


class EvidenceMechanism(StrEnum):
    """How a piece of evidence was obtained.

    ``BYTES`` is deliberately absent from :class:`FileEvidence`: the whole-file
    SHA-256 is already on ``file_revision``, recorded by the scan, and
    re-recording it here would be a second copy of a fact with no second source.
    It appears in :class:`GroupRelation` because it still *groups*.
    """

    #: Encoded audio payload, per container and codec, versioned. DUP-01.
    PAYLOAD = "payload"
    #: Decoded PCM sample sequence, under explicitly recorded conditions. DUP-07.
    DECODED = "decoded"
    #: Chromaprint acoustic fingerprint. DUP-03.
    FINGERPRINT = "fingerprint"
    #: Normalised artist, title, version, filename and duration. DUP-02.
    #: Candidate generation only, and never evidence of equivalence.
    TEXT = "text"


class EvidenceStatus(StrEnum):
    """Outcome of trying to obtain one piece of evidence.

    Four outcomes, not two, because the remedies differ and an owner reading
    coverage figures needs to know which they are looking at. A dashboard that
    collapses these into "no evidence" cannot answer "is that because the file
    is broken, because FFmpeg is missing, or because an M4A cannot have a
    payload hash this release can establish?"
    """

    #: Obtained. ``value`` is set.
    OK = "ok"
    #: This mechanism does not apply to this file, and never will under this
    #: algorithm version. A lossy codec's decoded hash, for instance.
    UNSUPPORTED = "unsupported"
    #: The external program this mechanism needs is not installed. A property of
    #: the deployment, not of the file: install it and this becomes obtainable.
    UNAVAILABLE = "unavailable"
    #: It was attempted and did not work: a truncated file, a desynchronised
    #: frame walk, a decoder that gave way, a timeout. ``detail`` says which.
    FAILED = "failed"


class GroupRelation(StrEnum):
    """An equality relation that is transitive within one comparison domain.

    Each of these supports grouping. Each means something different, and the
    review must never present one as another — identical bytes and identical
    decoded samples are not the same claim.
    """

    #: Identical bytes, tags and artwork included. From ``file_revision.sha256``.
    BYTES = "bytes"
    #: Identical encoded audio under one documented extraction rule.
    PAYLOAD = "payload"
    #: Identical decoded sample sequence under recorded conditions.
    DECODED = "decoded"


class EdgeClassification(StrEnum):
    """What a non-transitive pair's evidence supports.

    Ordered weakest to strongest in review terms, and deliberately stopping
    short of "equivalent": nothing an algorithm produces in 0.3 is allowed to
    assert equivalence. Only a person does that, through a
    :class:`PairDecision`.
    """

    #: Text, filename and duration agree. Worth a look. Nothing more. DUP-02.
    TEXT_CANDIDATE = "text_candidate"
    #: Acoustically similar, but coverage, duration or a version token
    #: contradicts a full-track match — a radio edit against an extended mix, a
    #: shared intro with a different ending.
    RELATED_CANDIDATE = "related_candidate"
    #: Aligned acoustic similarity with coverage and duration corroboration.
    #: *Probably* the same recording. A score is not a probability. DUP-03.
    PROBABLE_RECORDING = "probable_recording"


class AnalysisStatus(StrEnum):
    """Lifecycle of an analysis run. Mirrors :class:`~trackledger.persistence.catalogue.ScanStatus`."""

    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class ReviewDisposition(StrEnum):
    """What the owner decided about one file within one review group.

    **This is review intent, not a file operation.** Marking a file
    ``UNWANTED`` records that the owner does not want to keep that copy. It
    quarantines nothing, deletes nothing and proposes nothing: 0.4 turns this
    into a proposal, 0.7 may eventually execute one, and permanent deletion
    never happens in any release.
    """

    #: The copy to keep. At least one per group is required at all times.
    KEEPER = "keeper"
    #: Keep this as well. The owner is entitled to several copies, and a
    #: compilation appearance is a real reason to want one.
    RETAIN = "retain"
    #: Not wanted. Intent for 0.4, and nothing more than that today.
    UNWANTED = "unwanted"


class PairVerdict(StrEnum):
    """What the owner decided about one pair of revisions.

    Pair-scoped rather than group-scoped because that is the scope at which the
    judgement is actually made and at which it survives regrouping: "these two
    are different recordings" stays true however the neighbourhood around them
    is redrawn by the next run. DUP-04 requires exactly this: "rejected pair
    decisions persist until evidence changes".
    """

    #: Not the same recording. Rejects the match; a rerun must not resurrect it.
    DISTINCT = "distinct"
    #: Confirmed the same recording, on the owner's judgement rather than the
    #: algorithm's. Promotes the pair into reviewable equivalence, from which
    #: keeper decisions become available.
    EQUIVALENT = "equivalent"


class KeeperOutcome(StrEnum):
    """Whether a keeper could be recommended, and why not when it could not."""

    #: A keeper is recommended, with its reasoning.
    RECOMMENDED = "recommended"
    #: Deliberately undecided. Quality could not be compared on the available
    #: evidence — a cross-codec pair above the lossy floor, say — so the group
    #: is held for review instead of being settled by a number that does not
    #: mean what it looks like. DUP-05, ADR-0020.
    UNRESOLVED = "unresolved"
    #: No member is valid and playable, so there is nothing to recommend and
    #: nothing may be marked unwanted either.
    NO_VALID_FILE = "no_valid_file"


class InheritanceIntent(StrEnum):
    """What the owner decided about one suggested field transfer."""

    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    DECLINED = "declined"


class DeclineRevokeReason(StrEnum):
    ACCEPTED = "accepted"
    OWNER_REVOKED = "owner_revoked"


class BlockKind(StrEnum):
    """Which index a blocking key belongs to.

    Blocking is how candidate generation stays sub-quadratic: a pair is only
    ever considered when both files share a key. `TECHNICAL_ARCHITECTURE.md` §7
    is explicit that full-library O(n²) work is unacceptable, and at 45,204
    supported files it would be over a billion pairs.
    """

    #: Normalised text tokens, duration bands and filename stems.
    TEXT = "text"
    #: Sampled Chromaprint landmarks.
    FINGERPRINT = "fingerprint"


class OperationKind(StrEnum):
    """Operations that reserve a library.

    A scan rewriting revisions underneath a running analysis is the hazard this
    exists to prevent, so every kind takes the same reservation.
    See [ADR-0019](../../../docs/adr/0019-one-library-operation-at-a-time.md).
    """

    SCAN = "scan"
    ANALYSIS = "analysis"
    SIMULATION = "simulation"


def _enum_check(column: str, enum: type[StrEnum], name: str) -> CheckConstraint:
    """A CHECK restricting ``column`` to ``enum``'s values.

    Text columns with CHECK constraints rather than native PostgreSQL enums,
    for the reason ``models.py`` gives: ``ALTER TYPE`` is awkward inside a
    migration and these columns will grow.
    """
    rendered = ", ".join(f"'{member.value}'" for member in sorted(enum, key=lambda m: m.value))
    return CheckConstraint(f"{column} IN ({rendered})", name=name)


class LibraryOperation(Base):
    """An exclusive reservation on one library.

    One operation per library at a time. The partial unique index is what makes
    that true rather than hoped for: two workers racing to start cannot both
    insert an unreleased row.

    Before 0.3 the only protection was ``SELECT count(*) FROM scan_run WHERE
    status = 'running'`` in the API, which is a check-then-act race and says
    nothing about analysis. The job's lease is the fence: a row whose
    :attr:`lease_expires_at` has passed, or whose job has reached a terminal
    state, is reclaimable by whoever notices.
    """

    __tablename__ = "library_operation"
    __table_args__ = (
        _enum_check("kind", OperationKind, "kind_is_known"),
        # At most one unreleased operation per library. The whole point.
        Index(
            "uq_library_operation_active",
            "library_id",
            unique=True,
            postgresql_where=text("released_at IS NULL"),
        ),
        Index("ix_library_operation_job", "job_id"),
        {"comment": "Exclusive reservation on a library. One active per library."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    job_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("job.id", ondelete="SET NULL"), nullable=True
    )

    #: The worker holding it, for diagnostics. Authority comes from the lease.
    holder: Mapped[str | None] = mapped_column(String(128), nullable=True)

    acquired_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    #: Mirrors the owning job's lease. Past it, the reservation is reclaimable.
    lease_expires_at: Mapped[datetime | None] = mapped_column(nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(nullable=True)
    #: How it ended: ``released``, ``reclaimed_expired`` or ``reclaimed_terminal``.
    release_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AnalysisRun(Base):
    """One execution of duplicate analysis.

    The counters exist so that coverage can be reported honestly rather than as
    a single percentage. ``*_capped`` in particular is never hidden: a run that
    refused to expand an oversized block analysed less than the library, and
    presenting that as a clean result is the failure mode the PRD's "never
    present stale, incomplete, failed, unsupported or unanalysed evidence as a
    clean result" exists to prevent.
    """

    __tablename__ = "analysis_run"
    __table_args__ = (
        _enum_check("status", AnalysisStatus, "status_is_known"),
        CheckConstraint("mode IN ('full', 'incremental')", name="mode_is_known"),
        Index("ix_analysis_run_library_started", "library_id", "started_at"),
        {"comment": "One duplicate-analysis execution, with its coverage and counts."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("job.id", ondelete="SET NULL"), nullable=True
    )

    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'running'")
    )
    #: Which mechanisms this run was asked for.
    mechanisms: Mapped[list[Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'[]'::jsonb")
    )

    #: Whether every eligible file was considered and no cap fired. Nothing may
    #: be presented as a complete picture of the library unless this is true —
    #: the same discipline ``scan_run.coverage_complete`` applies to traversal.
    coverage_complete: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))

    files_considered: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    evidence_computed: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    #: Reused because the revision, algorithm version and configuration all
    #: matched. On a settled library this is almost everything, which is the
    #: entire point of incremental analysis.
    evidence_reused: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    evidence_unsupported: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    evidence_unavailable: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    evidence_failed: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )

    groups_built: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    candidate_pairs_examined: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    pairs_recorded: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    #: Blocks too large to expand, and the pairs that were therefore never
    #: examined. Reported, never hidden.
    blocks_capped: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    pairs_capped: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))

    decisions_invalidated: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )

    started_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    finished_at: Mapped[datetime | None] = mapped_column(nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Per-mechanism and per-stage detail: algorithm versions used, caps that
    #: fired, capability reasons. The honest record behind the counters.
    detail: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'{}'::jsonb")
    )


class FileEvidence(Base):
    """One piece of derived evidence about one revision.

    Keyed on ``(revision_id, mechanism)``: one current row per mechanism per
    revision, replaced when the algorithm version or configuration moves. Not
    keyed on the version as well, deliberately — keeping every historical
    version's evidence would grow without bound for no question anyone asks,
    and the version that produced the current row is recorded on it.

    Cascades from ``file_revision``: evidence describes an observation, and
    outliving it would mean evidence about bytes nobody can point to.
    """

    __tablename__ = "file_evidence"
    __table_args__ = (
        _enum_check("mechanism", EvidenceMechanism, "mechanism_is_known"),
        _enum_check("status", EvidenceStatus, "status_is_known"),
        CheckConstraint(
            # A value is exactly what "ok" means, and exactly what the other
            # three mean the absence of. Without this, a failed row carrying a
            # stale hash would group as though it had succeeded.
            "(status = 'ok') = (value IS NOT NULL)",
            name="value_present_only_when_ok",
        ),
        CheckConstraint(
            # Makes the next oversized indexed value a named violation on one
            # row at write time, rather than a ProgramLimitExceeded on a whole
            # batch at the end of an hours-long run (ADR-0025). 128 is twice a
            # SHA-256 hex digest, so it constrains nothing today. Do not delete
            # it as pointless: its job is to fail early when a mechanism that
            # is indexed for equality ever holds a value too big for a btree.
            "status <> 'ok' OR mechanism NOT IN ('payload', 'decoded') OR length(value) <= 128",
            name="grouped_value_fits_an_index",
        ),
        UniqueConstraint("revision_id", "mechanism", name="unique_current_evidence"),
        # Grouping equality: find every revision sharing a value within one
        # comparison domain. Partial on status because only `ok` rows have a
        # value, and on mechanism because only `payload` and `decoded` have a
        # GroupRelation to group into. A fingerprint is compared by alignment
        # and coverage (ADR-0021), never by equality, and its value is ~10 KB,
        # far past the btree tuple limit (ADR-0025). Adding a mechanism to
        # `_evidence_groups` means adding it here.
        Index(
            "ix_file_evidence_value",
            "mechanism",
            "comparison_domain",
            "value",
            postgresql_where=text("status = 'ok' AND mechanism IN ('payload', 'decoded')"),
        ),
        Index("ix_file_evidence_library_mechanism", "library_id", "mechanism", "status"),
        Index("ix_file_evidence_file", "file_id"),
        {"comment": "Derived duplicate-analysis evidence, one current row per mechanism."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    file_id: Mapped[UUID] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), nullable=False)
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    analysis_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("analysis_run.id", ondelete="SET NULL"), nullable=True
    )

    mechanism: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)

    #: The hash or fingerprint. ``NULL`` unless :attr:`status` is ``ok``,
    #: enforced by a CHECK — a value without a successful status is how a
    #: failed extraction ends up grouped as a match.
    value: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: **What this value may be compared with.** For a payload hash, the codec;
    #: for a decoded hash, the sample format, rate and channel count; for a
    #: fingerprint, the Chromaprint algorithm. Two values with different
    #: domains are not comparable and must never be grouped, which is enforced
    #: by including this in the group key rather than by remembering to check.
    comparison_domain: Mapped[str] = mapped_column(String(64), nullable=False)

    #: The versioned algorithm that produced this, e.g. ``mp3-frames-v1``.
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False)
    #: Hash of the configuration that affected the result. A threshold change
    #: has to invalidate what it produced, and comparing whole configurations
    #: is how that stays true without enumerating which settings matter.
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    #: Inputs, measurements and limitations: frame counts, byte ranges, sample
    #: rate, sample count, analysed duration, truncation, the reason for a
    #: non-``ok`` status. The record that lets a result be read safely later.
    detail: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'{}'::jsonb")
    )

    computed_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    #: Wall-clock cost, so throughput can be reported from measurements rather
    #: than estimated.
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


class EvidenceBlock(Base):
    """One blocking key a revision belongs to.

    Candidate generation considers a pair only when both revisions share a key.
    A ``BIGINT`` identity rather than a UUID because these are numerous — tens
    of keys per file — and nothing ever refers to one individually.
    """

    __tablename__ = "evidence_block"
    __table_args__ = (
        _enum_check("block_kind", BlockKind, "block_kind_is_known"),
        UniqueConstraint("revision_id", "block_kind", "block_key", name="unique_block_membership"),
        Index("ix_evidence_block_lookup", "library_id", "block_kind", "block_key"),
        {"comment": "Blocking keys for candidate generation. Keeps matching sub-quadratic."},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    file_id: Mapped[UUID] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), nullable=False)
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    block_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    block_key: Mapped[str] = mapped_column(String(128), nullable=False)


class DuplicateGroup(Base):
    """A set of revisions related by one transitive equality relation.

    :attr:`group_key` is the stable identity, and it is derived from the
    relation, its version, the comparison domain and the shared value — never
    from a generated UUID. That is what lets a decision made today still apply
    after a rerun: the same five identical files compute the same key, so the
    keeper decision is still attached to the group it was made about. A UUID
    would change on every regrouping and quietly orphan every decision.
    """

    __tablename__ = "duplicate_group"
    __table_args__ = (
        _enum_check("relation", GroupRelation, "relation_is_known"),
        CheckConstraint("member_count >= 2", name="group_has_at_least_two_members"),
        UniqueConstraint("library_id", "group_key", name="unique_group_key"),
        Index("ix_duplicate_group_relation", "library_id", "relation", "member_count"),
        {"comment": "An equality group. Identity is the stable key, not the row id."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )

    #: ``<relation>:<version>:<comparison domain>:<shared value>``. Stable
    #: across reruns by construction.
    group_key: Mapped[str] = mapped_column(String(256), nullable=False)
    relation: Mapped[str] = mapped_column(String(16), nullable=False)
    relation_version: Mapped[str] = mapped_column(String(32), nullable=False)
    comparison_domain: Mapped[str] = mapped_column(String(64), nullable=False)
    #: The shared hash. Truncated for display only; stored whole.
    shared_value: Mapped[str] = mapped_column(Text, nullable=False)

    member_count: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Sum of member sizes. Informational: PRD §8 is explicit that no storage
    #: saving is projected, and this is not one.
    total_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))

    #: The run that last rebuilt this group.
    analysis_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("analysis_run.id", ondelete="SET NULL"), nullable=True
    )
    first_seen_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())

    members: Mapped[list[DuplicateGroupMember]] = relationship(
        back_populates="group", cascade="all, delete-orphan"
    )


class DuplicateGroupMember(Base):
    """One revision's membership of an equality group."""

    __tablename__ = "duplicate_group_member"
    __table_args__ = (
        UniqueConstraint("group_id", "revision_id", name="unique_group_member"),
        Index("ix_duplicate_group_member_file", "file_id"),
        {"comment": "Membership of an equality group. Linear in files, never quadratic."},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    group_id: Mapped[UUID] = mapped_column(
        ForeignKey("duplicate_group.id", ondelete="CASCADE"), nullable=False
    )
    file_id: Mapped[UUID] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), nullable=False)
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )

    group: Mapped[DuplicateGroup] = relationship(back_populates="members")


class DuplicateEdge(Base):
    """One non-transitive relationship between two revisions.

    Revisions are stored in a canonical order — ``revision_a_id <
    revision_b_id``, enforced by a CHECK — so a pair has exactly one row
    whichever way round it was discovered, and the unique constraint means
    something.

    **These are never merged transitively.** A resembling B and B resembling C
    is two edges and two separate review questions, not a group of three. The
    architecture is explicit: "Do not transitively merge fuzzy edges".
    """

    __tablename__ = "duplicate_edge"
    __table_args__ = (
        _enum_check("method", EvidenceMechanism, "method_is_known"),
        _enum_check("classification", EdgeClassification, "classification_is_known"),
        CheckConstraint("revision_a_id < revision_b_id", name="pair_is_canonically_ordered"),
        CheckConstraint("score IS NULL OR (score >= 0 AND score <= 1)", name="score_in_range"),
        UniqueConstraint("revision_a_id", "revision_b_id", "method", name="unique_pair_method"),
        Index("ix_duplicate_edge_library_class", "library_id", "classification", "score"),
        Index("ix_duplicate_edge_file_a", "file_a_id"),
        Index("ix_duplicate_edge_file_b", "file_b_id"),
        {"comment": "A similarity pair. The pair is the unit of truth; never merged."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )

    revision_a_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    revision_b_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    #: Denormalised so a pair can be listed with its files without two extra
    #: joins per row on a page of fifty.
    file_a_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), nullable=False
    )
    file_b_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), nullable=False
    )

    method: Mapped[str] = mapped_column(String(24), nullable=False)
    method_version: Mapped[str] = mapped_column(String(32), nullable=False)
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    classification: Mapped[str] = mapped_column(String(24), nullable=False)
    #: An evidence score, not a calibrated probability, and labelled as such
    #: everywhere it is shown. ``NULL`` where the method produces no number.
    score: Mapped[float | None] = mapped_column(Float, nullable=True)

    #: Alignment offset, overlap, coverage, duration difference, the version
    #: tokens found on each side and any contradiction between them. What makes
    #: the classification explainable instead of an assertion.
    evidence: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'{}'::jsonb")
    )

    analysis_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("analysis_run.id", ondelete="SET NULL"), nullable=True
    )
    first_seen_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())


class KeeperRecommendation(Base):
    """Which copy to keep in one review group, and the reasoning.

    One row per group key, replaced when the group is rebuilt. The explanation
    is stored rather than recomputed because it has to survive a threshold
    change: an owner asking "why did it say that?" about a decision they made
    last week deserves the reasoning that was actually shown to them.
    """

    __tablename__ = "keeper_recommendation"
    __table_args__ = (
        _enum_check("outcome", KeeperOutcome, "outcome_is_known"),
        UniqueConstraint("library_id", "group_key", name="unique_recommendation_per_group"),
        Index("ix_keeper_recommendation_outcome", "library_id", "outcome"),
        {"comment": "The recommended keeper for a group, with its full reasoning."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    group_key: Mapped[str] = mapped_column(String(256), nullable=False)

    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    recommended_file_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), nullable=True
    )
    #: Which ranking criterion settled it, or why nothing could.
    reason_code: Mapped[str] = mapped_column(String(48), nullable=False)
    #: The ordered ranking with the comparison at each step, plus the
    #: uncertainty and the tie-breaker when one was used. DUP-05's "show why".
    explanation: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'{}'::jsonb")
    )

    analysis_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("analysis_run.id", ondelete="SET NULL"), nullable=True
    )
    computed_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())


class ReviewDecision(Base):
    """What the owner decided about one file in one review group.

    Scoped to ``(group_key, file_id)`` while active, and recorded against the
    revision it was decided on. Both matter:

    - **The group key** is stable across reruns, so an equivalent rerun finds
      the decision still attached to the same question.
    - **The revision** is what makes staleness visible. New bytes at the same
      path mean the decision was about a file that no longer exists in that
      form, so it is flagged for re-review rather than carried forward. It is
      never deleted: DUP-04 requires prior intent to survive, and
      :attr:`revoked_at` is how a withdrawal is recorded without erasing it.
    """

    __tablename__ = "review_decision"
    __table_args__ = (
        _enum_check("disposition", ReviewDisposition, "disposition_is_known"),
        # One active decision per file per group. A revoked one stays as history.
        Index(
            "uq_review_decision_active",
            "group_key",
            "file_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_review_decision_file", "file_id", "revoked_at"),
        Index("ix_review_decision_library", "library_id", "disposition", "revoked_at"),
        {"comment": "Durable review intent. Never deleted; revoked with a timestamp."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    group_key: Mapped[str] = mapped_column(String(256), nullable=False)
    file_id: Mapped[UUID] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), nullable=False)
    #: The revision this was decided against. Compared with the file's current
    #: revision to detect staleness.
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )

    disposition: Mapped[str] = mapped_column(String(16), nullable=False)
    #: Whether this was the owner's own choice or an accepted recommendation.
    #: Worth keeping apart: a bulk-accepted suggestion and a considered
    #: judgement carry different weight when something later contradicts them.
    source: Mapped[str] = mapped_column(String(24), nullable=False, server_default=text("'owner'"))
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)

    decided_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)


class PairDecision(Base):
    """What the owner decided about one pair of revisions.

    A ``distinct`` verdict is the one that has to be durable above all others:
    an owner who has judged two files to be different recordings must not be
    asked again by every rerun. The decision is keyed on the revision pair, so
    it holds until one of those files actually changes — "persist until evidence
    changes", exactly as DUP-04 words it.
    """

    __tablename__ = "pair_decision"
    __table_args__ = (
        _enum_check("verdict", PairVerdict, "verdict_is_known"),
        CheckConstraint("revision_a_id < revision_b_id", name="pair_is_canonically_ordered"),
        Index(
            "uq_pair_decision_active",
            "revision_a_id",
            "revision_b_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_pair_decision_library", "library_id", "verdict", "revoked_at"),
        {"comment": "Durable pair-level judgement. A rejection is not re-asked."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    revision_a_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    revision_b_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    file_a_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), nullable=False
    )
    file_b_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), nullable=False
    )

    automatic: Mapped[bool] = mapped_column(server_default=text("false"))
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)

    decided_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)


class InheritanceSuggestion(Base):
    """A field or image on one copy that the keeper is missing.

    0.3 suggests; it writes nothing. DUP-08 requires that the source, the
    proposed value and any conflict are all shown, that the keeper's valid
    existing album is preserved by default, and that nothing is blindly merged.
    The accept or decline recorded here is the intent 0.4 turns into a
    ``SET_TAG_FIELDS`` or ``SET_ARTWORK`` proposal — and which 0.7 must satisfy
    *before* any quarantine of the source it came from.
    """

    __tablename__ = "inheritance_suggestion"
    __table_args__ = (
        _enum_check("intent", InheritanceIntent, "intent_is_known"),
        CheckConstraint(
            "target_revision_id <> source_revision_id", name="source_differs_from_target"
        ),
        UniqueConstraint(
            "group_key",
            "target_revision_id",
            "source_revision_id",
            "field",
            name="unique_suggestion",
        ),
        Index("ix_inheritance_target", "target_file_id", "intent"),
        Index("ix_inheritance_library", "library_id", "intent"),
        {"comment": "Suggested metadata or artwork transfer. Intent only; no write."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    group_key: Mapped[str] = mapped_column(String(256), nullable=False)

    target_file_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), nullable=False
    )
    target_revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    source_file_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), nullable=False
    )
    source_revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )

    #: The searchable field name, or ``artwork``.
    field: Mapped[str] = mapped_column(String(32), nullable=False)
    #: The value as the source holds it. ``NULL`` for artwork, where the asset
    #: hash below is the value.
    proposed_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_asset_sha256: Mapped[str | None] = mapped_column(
        ForeignKey("asset.sha256", ondelete="SET NULL"), nullable=True
    )

    #: Whether the target already holds a different value. A conflict is shown
    #: for review, never resolved by overwriting: an album the keeper already
    #: has is valid information, and a release-specific field taken from
    #: another edition would corrupt it.
    conflict: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    #: Every competing value found across the group, so the choice is informed.
    conflicting_values: Mapped[list[Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'[]'::jsonb")
    )
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)

    intent: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'proposed'")
    )
    decided_at: Mapped[datetime | None] = mapped_column(nullable=True)

    analysis_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("analysis_run.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())


class DeclinedValue(Base):
    """A value the owner does not want offered for a track again (ADR-0091)."""

    __tablename__ = "declined_value"
    __table_args__ = (
        CheckConstraint("btrim(value) <> ''", name="value_is_not_blank"),
        CheckConstraint("cardinality(audio) > 0", name="audio_is_not_empty"),
        CheckConstraint(
            "(revoked_at IS NULL) = (revoke_reason IS NULL)", name="revocation_has_reason"
        ),
        _enum_check("revoke_reason", DeclineRevokeReason, "revoke_reason_is_known"),
        Index(
            "ix_declined_value_active", "library_id", postgresql_where=text("revoked_at IS NULL")
        ),
        {"comment": "Values declined for a track's audio. Never deleted; revoked."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    field: Mapped[str] = mapped_column(String(32), nullable=False)
    #: The image hash when ``field`` is ``artwork``.
    value: Mapped[str] = mapped_column(Text, nullable=False)
    #: Equality keys of the two copies, in the form of a group key.
    audio: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    #: Where it was declined from. What the decline covers is ``audio``.
    target_file_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("file.id", ondelete="SET NULL"), nullable=True
    )
    source_file_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("file.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)


class KeeperBatch(Base):
    """A frozen preview and its durable application cursor."""

    __tablename__ = "keeper_batch"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(ForeignKey("library.id", ondelete="CASCADE"))
    job_id: Mapped[UUID | None] = mapped_column(ForeignKey("job.id", ondelete="SET NULL"))
    total: Mapped[int]
    processed: Mapped[int] = mapped_column(default=0)
    saved: Mapped[int] = mapped_column(default=0)


class KeeperBatchItem(Base):
    __tablename__ = "keeper_batch_item"
    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey("keeper_batch.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    group_key: Mapped[str] = mapped_column(String(256))
    keeper_id: Mapped[UUID]
    members: Mapped[dict[str, Any]]
    skip_reason: Mapped[str | None] = mapped_column(Text)


class RecordingPolicy(Base):
    __tablename__ = "recording_policy"
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), primary_key=True
    )
    rules: Mapped[dict[str, Any]]


class RecordingMeasurement(Base):
    __tablename__ = "recording_measurement"
    revision_a_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), primary_key=True
    )
    revision_b_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), primary_key=True
    )
    evidence: Mapped[dict[str, Any]]
