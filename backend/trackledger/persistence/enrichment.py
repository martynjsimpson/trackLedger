"""Tables for metadata providers: consent, limit, cache, lookup queue and results.

ADR-0054 to ADR-0058.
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
    "MetadataCandidate",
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
