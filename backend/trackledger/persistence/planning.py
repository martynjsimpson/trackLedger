"""Planning models for release 0.4: rule sets, simulation runs and proposals.

The table names follow the baseline (``policy``, ``action``); the interface calls
an action a "proposal". Identity and lifecycle are ADR-0029, rule-set versioning
ADR-0030, publication ADR-0032. No table here holds a size or byte figure.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from trackledger.persistence.base import Base, JsonDict, utcnow_column

__all__ = [
    "Action",
    "ActionBasis",
    "ActionDependency",
    "ActionMove",
    "ActionPolicy",
    "ActionStatus",
    "ActionType",
    "ArtistMapping",
    "Batch",
    "BatchAction",
    "DecisionPreview",
    "DecisionPreviewItem",
    "DecisionSource",
    "DecisionVerb",
    "EvidenceClass",
    "MetadataProblem",
    "PathPreview",
    "PathPreviewClash",
    "PathPreviewItem",
    "PathStatus",
    "Policy",
    "PolicyKind",
    "RevokeReason",
    "SimulationRun",
    "SimulationStatus",
    "StaleReason",
    "TrackArtist",
    "Verdict",
    "WorkspaceSkip",
]


class PolicyKind(StrEnum):
    """The kinds of rule set (PLAN-02)."""

    DUPLICATE_ELIGIBILITY = "duplicate_eligibility"
    KEEPER_RANKING = "keeper_ranking"
    METADATA_PREFERENCE = "metadata_preference"
    PATH_NAMING = "path_naming"
    CREDIT_FORMAT = "credit_format"


class PathStatus(StrEnum):
    """What a path preview says about one track."""

    MOVES = "moves"
    UNCHANGED = "unchanged"
    CLASH = "clash"
    NO_TITLE = "no_title"
    RESERVED = "reserved"


class SimulationStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class ActionType(StrEnum):
    QUARANTINE_FILE = "quarantine_file"
    SET_TAG_FIELDS = "set_tag_fields"
    SET_ARTWORK = "set_artwork"
    #: Planned from a path preview, never by the simulation (ADR-0052).
    MOVE_FILE = "move_file"


class ActionStatus(StrEnum):
    #: Written by a run that has not published. Never exposed (ADR-0032).
    DRAFT = "draft"
    PROPOSED = "proposed"
    STALE = "stale"


class StaleReason(StrEnum):
    SUPERSEDED = "superseded"
    NO_LONGER_PROPOSED = "no_longer_proposed"


class ActionBasis(StrEnum):
    OWNER = "owner"
    POLICY = "policy"


class EvidenceClass(StrEnum):
    """Strongest first."""

    BYTES = "bytes"
    PAYLOAD = "payload"
    DECODED = "decoded"
    OWNER_CONFIRMED = "owner_confirmed"
    RULE_ACCEPTED = "rule_accepted"
    #: From the owner's answers about one file, not from copies (ADR-0060).
    METADATA_MATCH = "metadata_match"
    OWNER_TYPED = "owner_typed"
    #: Tags rewritten into one form by a rule (ADR-0074).
    CREDIT_FORMAT = "credit_format"
    #: An artist's name the owner chose (ADR-0078).
    ARTIST_MAPPING = "artist_mapping"
    #: The owner's saved naming template.
    PATH_TEMPLATE = "path_template"
    #: Measured from the audio, for a blank field (ADR-0103).
    MEASURED = "measured"
    #: The same, approved one at a time (ADR-0106).
    MEASURED_CHECK = "measured_check"


class Verdict(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class DecisionVerb(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    REVOKE = "revoke"


class DecisionSource(StrEnum):
    """Stored as free text, so a later release can add one without a migration."""

    OWNER = "owner"
    BULK = "bulk"
    CONFLICT_CHOICE = "conflict_choice"


class RevokeReason(StrEnum):
    """Stored as free text. The last two are :class:`StaleReason` values."""

    OWNER_REVOKED = "owner_revoked"
    REPLACED = "replaced"
    SUPERSEDED = "superseded"
    NO_LONGER_PROPOSED = "no_longer_proposed"


def _enum_check(column: str, enum: type[StrEnum], name: str) -> CheckConstraint:
    rendered = ", ".join(f"'{value}'" for value in sorted(member.value for member in enum))
    return CheckConstraint(f"{column} IN ({rendered})", name=name)


def _counter() -> Mapped[int]:
    return mapped_column(BigInteger, nullable=False, server_default=text("0"))


class Policy(Base):
    """One immutable version of one kind of rule set."""

    __tablename__ = "policy"
    __table_args__ = (
        _enum_check("kind", PolicyKind, "kind_is_known"),
        CheckConstraint("version >= 1", name="version_positive"),
        UniqueConstraint("library_id", "kind", "version", name="uq_policy_library_id_kind_version"),
        {"comment": "Append-only rule-set versions. The highest version per kind is current."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    rules: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    rules_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())


class SimulationRun(Base):
    """One execution of a simulation."""

    __tablename__ = "simulation_run"
    __table_args__ = (
        _enum_check("status", SimulationStatus, "status_is_known"),
        Index("ix_simulation_run_library_started", "library_id", "started_at"),
        {"comment": "One policy simulation, with its counts and what it held back."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("job.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'running'")
    )
    #: ``{kind: {policy_id, version, rules_hash}}``.
    policies: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'{}'::jsonb")
    )
    evaluator_version: Mapped[str] = mapped_column(String(16), nullable=False)

    sets_considered: Mapped[int] = _counter()
    sets_held: Mapped[int] = _counter()
    proposals_current: Mapped[int] = _counter()
    proposals_created: Mapped[int] = _counter()
    proposals_reused: Mapped[int] = _counter()
    proposals_superseded: Mapped[int] = _counter()
    proposals_withdrawn: Mapped[int] = _counter()
    approvals_ended: Mapped[int] = _counter()
    conflicts: Mapped[int] = _counter()

    #: ``{reason_code: {count, examples: [group keys]}}``.
    held: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'{}'::jsonb")
    )
    detail: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'{}'::jsonb")
    )
    started_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    finished_at: Mapped[datetime | None] = mapped_column(nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Action(Base):
    """A proposal. Content never changes; a simulation only moves its status."""

    __tablename__ = "action"
    __table_args__ = (
        _enum_check("type", ActionType, "type_is_known"),
        _enum_check("basis", ActionBasis, "basis_is_known"),
        _enum_check("evidence_class", EvidenceClass, "evidence_class_is_known"),
        _enum_check("status", ActionStatus, "status_is_known"),
        CheckConstraint(
            "stale_reason IS NULL OR stale_reason IN ('no_longer_proposed', 'superseded')",
            name="stale_reason_is_known",
        ),
        CheckConstraint("(status = 'stale') = (stale_reason IS NOT NULL)", name="stale_has_reason"),
        CheckConstraint("jsonb_array_length(changes) > 0", name="has_changes"),
        CheckConstraint("jsonb_array_length(reasons) > 0", name="has_reasons"),
        UniqueConstraint("action_key", name="uq_action_action_key"),
        Index("ix_action_listing", "library_id", "status", "type", "id"),
        Index("ix_action_question", "library_id", "target_file_id", "type", "facet", "status"),
        Index("ix_action_counterpart", "counterpart_file_id", "status"),
        Index("ix_action_last_run", "last_run_id"),
        {"comment": "Proposals. Identity is derived from their inputs (ADR-0029)."},
    )

    #: Derived from ``action_key``; there is deliberately no default.
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    action_key: Mapped[str] = mapped_column(String(64), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    schema_version: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("1")
    )
    #: ``state``, ``artwork``, ``release`` or a tag field name.
    facet: Mapped[str] = mapped_column(String(32), nullable=False)
    target_file_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), nullable=False
    )
    target_revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    #: The retained copy for a quarantine, the source copy for tags and artwork.
    counterpart_file_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), nullable=False
    )
    counterpart_revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    parameters: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    changes: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    basis: Mapped[str] = mapped_column(String(16), nullable=False)
    evidence_class: Mapped[str] = mapped_column(String(24), nullable=False)
    evidence_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    reasons: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default=text("'draft'"))
    stale_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status_changed_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=utcnow_column()
    )
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    first_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("simulation_run.id", ondelete="SET NULL"), nullable=True
    )
    last_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("simulation_run.id", ondelete="SET NULL"), nullable=True
    )


class ActionPolicy(Base):
    """The rule-set versions that governed a proposal."""

    __tablename__ = "action_policy"
    __table_args__ = (Index("ix_action_policy_policy_id", "policy_id"),)

    action_id: Mapped[UUID] = mapped_column(
        ForeignKey("action.id", ondelete="CASCADE"), primary_key=True
    )
    # Deferred, not ondelete: a used version cannot be deleted, yet deleting the
    # library still can cascade through both sides (ADR-0030).
    policy_id: Mapped[UUID] = mapped_column(
        ForeignKey("policy.id", deferrable=True, initially="DEFERRED"), primary_key=True
    )


class ActionMove(Base):
    """What a move rests on, apart from the proposal itself (ADR-0094)."""

    __tablename__ = "action_move"
    __table_args__ = (
        CheckConstraint(
            "cardinality(folders) = cardinality(folder_keys)", name="folders_match_keys"
        ),
        {"comment": "What a move rests on. Rewritten when the same move is planned again."},
    )

    action_id: Mapped[UUID] = mapped_column(
        ForeignKey("action.id", ondelete="CASCADE"), primary_key=True
    )
    #: When the preview it was planned from was taken.
    based_at: Mapped[datetime] = mapped_column(nullable=False)
    #: The new path as ``normalise_path`` gives it, and every folder above it.
    place_key: Mapped[str] = mapped_column(String(4096), nullable=False)
    folder_keys: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    #: The same folders as spelled.
    folders: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    #: The library's reserved places at planning.
    reserved: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)


class ActionDependency(Base):
    """``successor`` must not be carried out before ``predecessor``."""

    __tablename__ = "action_dependency"
    __table_args__ = (
        CheckConstraint("successor_id <> predecessor_id", name="not_self"),
        Index("ix_action_dependency_predecessor_id", "predecessor_id"),
    )

    successor_id: Mapped[UUID] = mapped_column(
        ForeignKey("action.id", ondelete="CASCADE"), primary_key=True
    )
    predecessor_id: Mapped[UUID] = mapped_column(
        ForeignKey("action.id", ondelete="CASCADE"), primary_key=True
    )
    reason: Mapped[str] = mapped_column(String(48), nullable=False)


class ActionDecision(Base):
    """What the owner decided about a proposal (ADR-0033). Revoked, never deleted."""

    __tablename__ = "action_decision"
    __table_args__ = (
        _enum_check("verdict", Verdict, "verdict_is_known"),
        CheckConstraint(
            "(revoked_at IS NULL) = (revoke_reason IS NULL)", name="revocation_has_reason"
        ),
        Index(
            "uq_action_decision_active",
            "action_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_action_decision_action", "action_id", "decided_at"),
        Index(
            "ix_action_decision_library_active",
            "library_id",
            "verdict",
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_action_decision_preview_id", "preview_id"),
        {"comment": "Owner approvals and rejections. Never deleted; revoked with a timestamp."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    action_id: Mapped[UUID] = mapped_column(
        ForeignKey("action.id", ondelete="CASCADE"), nullable=False
    )
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    preview_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("decision_preview.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(48), nullable=True)
    revoked_preview_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("decision_preview.id", ondelete="SET NULL"), nullable=True
    )


class DecisionPreview(Base):
    """A frozen selection for one bulk decision (ADR-0034)."""

    __tablename__ = "decision_preview"
    __table_args__ = (
        _enum_check("verb", DecisionVerb, "verb_is_known"),
        _enum_check("action_type", ActionType, "action_type_is_known"),
        CheckConstraint("jsonb_array_length(evidence_classes) > 0", name="has_evidence_classes"),
        Index("ix_decision_preview_library_created", "library_id", "created_at"),
        {"comment": "What a bulk decision matched. Confirmed rows are the record of it."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    verb: Mapped[str] = mapped_column(String(16), nullable=False)
    action_type: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_classes: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    #: Exactly what was requested.
    filters: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'{}'::jsonb")
    )
    matched: Mapped[int] = mapped_column(Integer, nullable=False)
    eligible: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    applied: Mapped[int | None] = mapped_column(Integer, nullable=True)
    skipped: Mapped[int | None] = mapped_column(Integer, nullable=True)


class DecisionPreviewItem(Base):
    """One proposal a preview matched."""

    __tablename__ = "decision_preview_item"
    __table_args__ = (
        Index("ix_decision_preview_item_position", "preview_id", "position"),
        Index("ix_decision_preview_item_action_id", "action_id"),
    )

    preview_id: Mapped[UUID] = mapped_column(
        ForeignKey("decision_preview.id", ondelete="CASCADE"), primary_key=True
    )
    action_id: Mapped[UUID] = mapped_column(
        ForeignKey("action.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Set at preview: the item is not eligible.
    exception_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: Set at confirmation: the item was eligible and no longer qualified.
    skip_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Batch(Base):
    """A frozen execution batch (ADR-0042). State is derived from the two timestamps."""

    __tablename__ = "batch"
    __table_args__ = (
        CheckConstraint("operation_count > 0", name="has_operations"),
        CheckConstraint(
            "(confirmed_at IS NULL) = (confirmed_by IS NULL)", name="confirmation_names_owner"
        ),
        Index(
            "uq_batch_open",
            "library_id",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
        {"comment": "Operations the owner reviews and confirms. Nothing carries them out."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    operation_count: Mapped[int] = mapped_column(Integer, nullable=False)
    manifest_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    confirmed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    confirmed_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(nullable=True)


class BatchAction(Base):
    """One operation as it was when the batch was assembled."""

    __tablename__ = "batch_action"
    __table_args__ = (
        UniqueConstraint("batch_id", "action_id", name="uq_batch_action_batch_id_action_id"),
        Index("ix_batch_action_action_id", "action_id"),
    )

    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey("batch.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # Deferred, not ondelete: a proposal named here cannot be deleted, yet deleting
    # the library still can cascade through both sides.
    action_id: Mapped[UUID] = mapped_column(
        ForeignKey("action.id", deferrable=True, initially="DEFERRED"), nullable=False
    )
    decision_id: Mapped[UUID] = mapped_column(
        ForeignKey("action_decision.id", deferrable=True, initially="DEFERRED"), nullable=False
    )
    #: Sorted positions in this batch.
    depends_on: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    operation: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)


class PathPreview(Base):
    """A template applied to the whole library (ADR-0051). Only the newest is kept."""

    __tablename__ = "path_preview"
    __table_args__ = (
        Index("ix_path_preview_library_id_created_at", "library_id", "created_at"),
        {"comment": "Projected paths as a report. Nothing is carried out from it."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    template: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    #: What it was worked out from.
    basis: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    counts: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())


class PathPreviewItem(Base):
    """One track in a preview, numbered in order of its current path."""

    __tablename__ = "path_preview_item"
    __table_args__ = (
        _enum_check("status", PathStatus, "status_is_known"),
        Index(
            "ix_path_preview_item_preview_id_status_position", "preview_id", "status", "position"
        ),
        Index("ix_path_preview_item_file_id", "file_id"),
        Index("ix_path_preview_item_revision_id", "revision_id"),
    )

    preview_id: Mapped[UUID] = mapped_column(
        ForeignKey("path_preview.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    file_id: Mapped[UUID] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), nullable=False)
    revision_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=True
    )
    current_path: Mapped[str] = mapped_column(String(4096), nullable=False)
    projected_path: Mapped[str | None] = mapped_column(String(4096), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    notes: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)


class PathPreviewClash(Base):
    """One set of names that could not coexist, with the first of its files."""

    __tablename__ = "path_preview_clash"

    preview_id: Mapped[UUID] = mapped_column(
        ForeignKey("path_preview.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    differs_by: Mapped[str] = mapped_column(String(8), nullable=False)
    place: Mapped[str] = mapped_column(String(4096), nullable=False)
    member_count: Mapped[int] = mapped_column(Integer, nullable=False)
    members: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)


class WorkspaceSkip(Base):
    """Whether the owner has skipped a clean-up stage. No row means not (ADR-0112)."""

    __tablename__ = "workspace_skip"
    __table_args__ = (
        CheckConstraint(
            "stage IN ('acoustid', 'covers', 'musicbrainz', 'tempo_key')", name="stage_is_known"
        ),
    )

    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), primary_key=True
    )
    stage: Mapped[str] = mapped_column(String(24), primary_key=True)
    skipped: Mapped[bool] = mapped_column(nullable=False)
    changed_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())


class MetadataProblem(Base):
    """One thing wrong with one value, as a simulation found it (ADR-0070)."""

    __tablename__ = "metadata_problem"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('conflicting', 'credit', 'malformed', 'placeholder', 'spelled')",
            name="kind_is_known",
        ),
        Index("ix_metadata_problem_library_id", "library_id", "run_id", "kind", "file_id"),
        Index("ix_metadata_problem_run_id", "run_id"),
        Index("ix_metadata_problem_file_id", "file_id"),
        Index("ix_metadata_problem_revision_id", "revision_id"),
        Index("ix_metadata_problem_action_id", "action_id"),
        Index("ix_metadata_problem_other_file_id", "other_file_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("simulation_run.id", ondelete="CASCADE"), nullable=False
    )
    file_id: Mapped[UUID] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), nullable=False)
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    #: Set when the value is one a proposal would write.
    action_id: Mapped[UUID | None] = mapped_column(ForeignKey("action.id", ondelete="CASCADE"))
    field: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    value: Mapped[str | None] = mapped_column(Text)
    other: Mapped[str | None] = mapped_column(Text)
    other_file_id: Mapped[UUID | None] = mapped_column(ForeignKey("file.id", ondelete="SET NULL"))
    #: How many tracks have the other spelling.
    other_tracks: Mapped[int | None] = mapped_column(Integer)


class TrackArtist(Base):
    """One credited name of one track, as a simulation found it (ADR-0076).

    A track with no accepted match has one row for each name field, with no id.
    """

    __tablename__ = "track_artist"
    __table_args__ = (
        CheckConstraint("field IN ('album_artist', 'artist', 'title')", name="field_is_known"),
        Index("ix_track_artist_artist", "library_id", "provider", "artist_id"),
        Index("ix_track_artist_written", "library_id", "written"),
        Index("ix_track_artist_run_id", "run_id"),
        Index("ix_track_artist_file_id", "file_id"),
        Index("ix_track_artist_revision_id", "revision_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("simulation_run.id", ondelete="CASCADE"), nullable=False
    )
    file_id: Mapped[UUID] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), nullable=False)
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    field: Mapped[str] = mapped_column(String(16), nullable=False)
    #: NULL when the artist was not found in the text.
    written: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(String(32))
    artist_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    credited: Mapped[str | None] = mapped_column(Text)
    provider_name: Mapped[str | None] = mapped_column(Text)
    disambiguation: Mapped[str | None] = mapped_column(Text)
    recording_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))


class ArtistMapping(Base):
    """The name the owner chose for one artist (ADR-0077). Replaced, never deleted."""

    __tablename__ = "artist_mapping"
    __table_args__ = (
        CheckConstraint("btrim(name) <> ''", name="name_is_not_blank"),
        CheckConstraint(
            "(revoked_at IS NULL) = (revoke_reason IS NULL)", name="revocation_has_reason"
        ),
        CheckConstraint(
            "revoke_reason IS NULL OR revoke_reason IN ('owner_revoked', 'replaced')",
            name="revoke_reason_is_known",
        ),
        Index(
            "uq_artist_mapping_active",
            "library_id",
            "provider",
            "artist_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_artist_mapping_artist", "library_id", "provider", "artist_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    artist_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    #: Exact spellings.
    change: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    keep: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    unmatched: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    #: The artist as it was shown when the name was chosen.
    snapshot: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    decided_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
