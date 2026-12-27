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
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from trackledger.persistence.base import Base, JsonDict, utcnow_column

__all__ = [
    "Action",
    "ActionBasis",
    "ActionDependency",
    "ActionPolicy",
    "ActionStatus",
    "ActionType",
    "EvidenceClass",
    "Policy",
    "PolicyKind",
    "SimulationRun",
    "SimulationStatus",
    "StaleReason",
]


class PolicyKind(StrEnum):
    """The four kinds of rule set (PLAN-02)."""

    DUPLICATE_ELIGIBILITY = "duplicate_eligibility"
    KEEPER_RANKING = "keeper_ranking"
    METADATA_PREFERENCE = "metadata_preference"
    PATH_NAMING = "path_naming"


class SimulationStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class ActionType(StrEnum):
    QUARANTINE_FILE = "quarantine_file"
    SET_TAG_FIELDS = "set_tag_fields"
    SET_ARTWORK = "set_artwork"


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
