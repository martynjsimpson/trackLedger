"""Tables for metadata providers: consent, limit, cache, lookup queue and results.

ADR-0054 to ADR-0059.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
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
from sqlalchemy.orm import Mapped, mapped_column

from trackledger.persistence.base import Base, JsonDict, utcnow_column

__all__ = [
    "MetadataAcceptPreview",
    "MetadataAcceptPreviewItem",
    "MetadataCandidate",
    "MetadataDecision",
    "MetadataLookupItem",
    "MetadataResult",
    "ProviderCache",
    "ProviderConsent",
    "ProviderThrottle",
]


class ProviderConsent(Base):
    """Whether the owner has turned a provider on. No row means off."""

    __tablename__ = "provider_consent"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(nullable=False)
    changed_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())


class ProviderThrottle(Base):
    """When the next request to a provider may be made, by any worker."""

    __tablename__ = "provider_throttle"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    next_request_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=utcnow_column()
    )


class ProviderCache(Base):
    """A provider's answer, kept until it expires. Failures are never stored."""

    __tablename__ = "provider_cache"
    __table_args__ = (
        CheckConstraint("outcome IN ('found', 'no_match')", name="outcome_is_known"),
        Index("ix_provider_cache_expires_at", "expires_at"),
    )

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    request: Mapped[str] = mapped_column(String(1024), primary_key=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    recordings: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(nullable=False)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)


class MetadataLookupItem(Base):
    """A file a lookup run has still to do."""

    __tablename__ = "metadata_lookup_item"
    __table_args__ = (
        Index("ix_metadata_lookup_item_file_id", "file_id"),
        Index("ix_metadata_lookup_item_library_id", "library_id"),
    )

    run_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    file_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), primary_key=True
    )
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )


class MetadataResult(Base):
    """What the last lookup of a file found, and the facts it used (ADR-0058)."""

    __tablename__ = "metadata_result"
    __table_args__ = (
        CheckConstraint("status IN ('matched', 'ambiguous', 'unmatched')", name="status_is_known"),
        CheckConstraint(
            "reason IN ('all_differ', 'identifier_conflict', 'missing_tags', 'not_certain', "
            "'nothing_found', 'one_match', 'several_matches')",
            name="reason_is_known",
        ),
        Index("ix_metadata_result_library_id", "library_id"),
        Index("ix_metadata_result_revision_id", "revision_id"),
    )

    file_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), primary_key=True
    )
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    #: The tags in the file when it was looked up.
    observed_artist: Mapped[str | None] = mapped_column(String(512))
    observed_title: Mapped[str | None] = mapped_column(String(512))
    approval_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid), nullable=False)
    rules_version: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The approved values the lookup used.
    asked_artist: Mapped[str | None] = mapped_column(String(512))
    asked_title: Mapped[str | None] = mapped_column(String(512))
    asked_duration_seconds: Mapped[float | None] = mapped_column(Float)
    looked_up_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))


class MetadataCandidate(Base):
    """One recording a provider offered for a file, and how it compared."""

    __tablename__ = "metadata_candidate"
    __table_args__ = (
        CheckConstraint("source IN ('isrc', 'recording_id', 'search')", name="source_is_known"),
        CheckConstraint(
            "verdict IN ('different', 'holds_up', 'possible')", name="verdict_is_known"
        ),
        UniqueConstraint("file_id", "recording_id"),
        UniqueConstraint("file_id", "position"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    file_id: Mapped[UUID] = mapped_column(
        ForeignKey("metadata_result.file_id", ondelete="CASCADE"), nullable=False
    )
    #: Best first.
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    recording_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str | None] = mapped_column(Text)
    artist_credit: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    length_ms: Mapped[int | None] = mapped_column(Integer)
    isrcs: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    #: The recording's own releases; none is judged as a release match.
    releases: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    comparison: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(nullable=False)


class MetadataDecision(Base):
    """One answer the owner gave about a file; revoked, never deleted (ADR-0059)."""

    __tablename__ = "metadata_decision"
    __table_args__ = (
        CheckConstraint("kind IN ('field', 'match', 'reject')", name="kind_is_known"),
        CheckConstraint("source IN ('bulk', 'owner')", name="source_is_known"),
        CheckConstraint(
            "revoke_reason IN ('owner_revoked', 'replaced')", name="revoke_reason_is_known"
        ),
        CheckConstraint("(revoked_at IS NULL) = (revoke_reason IS NULL)", name="revocation_paired"),
        CheckConstraint("kind <> 'reject' OR recording_id IS NOT NULL", name="reject_names_one"),
        CheckConstraint("kind <> 'field' OR locked = (value IS NULL)", name="field_is_one_thing"),
        CheckConstraint("btrim(value) <> ''", name="value_not_blank"),
        Index(
            "uq_metadata_decision_active",
            "file_id",
            "kind",
            "subject",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index(
            "ix_metadata_decision_library_id",
            "library_id",
            "kind",
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_metadata_decision_file_id", "file_id", "decided_at"),
        Index("ix_metadata_decision_revision_id", "revision_id"),
        Index("ix_metadata_decision_preview_id", "preview_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    file_id: Mapped[UUID] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), nullable=False)
    #: The file's current revision when it was answered.
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    #: The recording ID for ``reject``, the field name for ``field``, else empty.
    subject: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("''"))
    provider: Mapped[str | None] = mapped_column(String(32))
    #: A ``match`` without one means "none of these".
    recording_id: Mapped[UUID | None] = mapped_column(Uuid)
    locked: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    value: Mapped[str | None] = mapped_column(Text)
    #: An accepted match's chosen ``{field, value, replace}``.
    fields: Mapped[list[Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'[]'::jsonb")
    )
    #: The candidate as it was shown; a later lookup deletes the candidate.
    snapshot: Mapped[dict[str, Any] | None] = mapped_column(JsonDict)
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    preview_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("metadata_accept_preview.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))
    revoked_at: Mapped[datetime | None] = mapped_column()
    revoke_reason: Mapped[str | None] = mapped_column(String(32))


class MetadataAcceptPreview(Base):
    """What accepting every matched track would do, before it is confirmed."""

    __tablename__ = "metadata_accept_preview"
    __table_args__ = (Index("ix_metadata_accept_preview_expires_at", "expires_at"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    filters: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    #: The fields whose spelling the owner ticked.
    respell: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    matched: Mapped[int] = mapped_column(Integer, nullable=False)
    eligible: Mapped[int] = mapped_column(Integer, nullable=False)
    applied: Mapped[int | None] = mapped_column(Integer)
    skipped: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column()


class MetadataAcceptPreviewItem(Base):
    __tablename__ = "metadata_accept_preview_item"
    __table_args__ = (Index("ix_metadata_accept_preview_item_file_id", "file_id"),)

    preview_id: Mapped[UUID] = mapped_column(
        ForeignKey("metadata_accept_preview.id", ondelete="CASCADE"), primary_key=True
    )
    file_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    recording_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    fields: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    skip_reason: Mapped[str | None] = mapped_column(String(32))
