"""Tables for metadata providers: consent, limit, cache, lookup queue and results.

ADR-0054 to ADR-0059, and ADR-0064 to ADR-0069 for albums.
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
    "MetadataAlbum",
    "MetadataCandidate",
    "MetadataDecision",
    "MetadataLookupItem",
    "MetadataManualSearch",
    "MetadataResult",
    "MetadataRule",
    "MetadataRuleAnswer",
    "ProviderCache",
    "ProviderConsent",
    "ProviderThrottle",
    "ReleaseCover",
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
    #: Set while the provider's last word was to refuse our credentials.
    refused_at: Mapped[datetime | None] = mapped_column()
    refused_for: Mapped[str | None] = mapped_column(String(32))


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
    #: A page of releases, or one release's track list.
    releases: Mapped[list[Any] | None] = mapped_column(JsonDict)
    release_count: Mapped[int | None] = mapped_column(Integer)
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
        CheckConstraint(
            "sound IN ('heard', 'no_fingerprint', 'nothing', 'refused', 'unavailable', 'unusable')",
            name="sound_is_known",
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
    #: What asking by sound came to; null when it was not asked.
    sound: Mapped[str | None] = mapped_column(String(16))


class MetadataCandidate(Base):
    """One recording a provider offered for a file, and how it compared."""

    __tablename__ = "metadata_candidate"
    __table_args__ = (
        CheckConstraint(
            "source IN ('isrc', 'recording_id', 'search', 'sound')", name="source_is_known"
        ),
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
    #: ``{artist, title}``: how each compares with the file's own tag. Set on one
    #: that holds up.
    compared: Mapped[dict[str, Any] | None] = mapped_column(JsonDict)
    #: AcoustID names it for the file's sound, however it was found.
    heard: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))


class MetadataAlbum(Base):
    """What the last album lookup of a file suggested, and the facts it used."""

    __tablename__ = "metadata_album"
    __table_args__ = (
        CheckConstraint("status IN ('clear', 'review', 'unresolved')", name="status_is_known"),
        CheckConstraint("status <> 'clear' OR release IS NOT NULL", name="clear_has_release"),
        Index("ix_metadata_album_library_id", "library_id", "status"),
        Index("ix_metadata_album_revision_id", "revision_id"),
    )

    file_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), primary_key=True
    )
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    #: The accepted recording that was asked about.
    recording_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    #: The file's values then, in ``RELEASE_FIELDS`` order.
    observed: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    rules_version: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The suggestion.
    release: Mapped[dict[str, Any] | None] = mapped_column(JsonDict)
    alternatives: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    release_count: Mapped[int] = mapped_column(Integer, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(nullable=False)
    judged_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))


class ReleaseCover(Base):
    """The front cover a provider gave for one release, or why there is none (ADR-0099)."""

    __tablename__ = "release_cover"
    __table_args__ = (
        CheckConstraint("outcome IN ('failed', 'found', 'not_found')", name="outcome_is_known"),
        CheckConstraint("(outcome = 'found') = (asset_sha256 IS NOT NULL)", name="found_has_image"),
        CheckConstraint("(outcome = 'failed') = (reason IS NOT NULL)", name="failed_has_reason"),
        CheckConstraint(
            "(outcome = 'not_found') = (expires_at IS NOT NULL)", name="not_found_expires"
        ),
        Index("ix_release_cover_asset_sha256", "asset_sha256"),
        {"comment": "The front cover a provider gave for one release, or why there is none."},
    )

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    release_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(32))
    asset_sha256: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("asset.sha256", ondelete="RESTRICT")
    )
    fetched_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))
    expires_at: Mapped[datetime | None] = mapped_column()


class MetadataDecision(Base):
    """One answer the owner gave about a file; revoked, never deleted (ADR-0059)."""

    __tablename__ = "metadata_decision"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('album', 'cover', 'field', 'match', 'reject')", name="kind_is_known"
        ),
        CheckConstraint(
            "CASE WHEN kind = 'cover' THEN value IS NULL "
            "AND (asset_sha256 IS NULL) = (release_id IS NULL) "
            "AND (asset_sha256 IS NULL) = (recording_id IS NULL) "
            "AND NOT (locked AND asset_sha256 IS NOT NULL) "
            "ELSE asset_sha256 IS NULL END",
            name="cover_is_one_thing",
        ),
        CheckConstraint("kind <> 'album' OR recording_id IS NOT NULL", name="album_names_one"),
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
        Index(
            "ix_metadata_decision_asset_sha256",
            "asset_sha256",
            postgresql_where=text("asset_sha256 IS NOT NULL"),
        ),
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
    #: An ``album`` answer without one means "leave the album blank".
    release_id: Mapped[UUID | None] = mapped_column(Uuid)
    #: The image a ``cover`` answer uses; none keeps or removes what the file has.
    asset_sha256: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("asset.sha256", ondelete="RESTRICT")
    )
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
    """What accepting every matched track, or clear album, would do, before it is confirmed."""

    __tablename__ = "metadata_accept_preview"
    __table_args__ = (
        CheckConstraint("kind IN ('album', 'cover', 'match')", name="kind_is_known"),
        Index("ix_metadata_accept_preview_expires_at", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False, server_default=text("'match'"))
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
    release_id: Mapped[UUID | None] = mapped_column(Uuid)
    fields: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    skip_reason: Mapped[str | None] = mapped_column(String(32))
    #: A match's strength (ADR-0082); null for an album.
    strength: Mapped[str | None] = mapped_column(String(8))
    #: What else the owner was shown, which confirming checks is still so.
    offered: Mapped[dict[str, Any] | None] = mapped_column(JsonDict)
    left_out: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))


class MetadataRule(Base):
    """A rule the owner saved; an edit is a new row with the same key (ADR-0081)."""

    __tablename__ = "metadata_rule"
    __table_args__ = (
        CheckConstraint("btrim(name) <> ''", name="name_is_not_blank"),
        CheckConstraint(
            "kind IN ('accept_album', 'accept_match', 'keep_value')", name="kind_is_known"
        ),
        CheckConstraint(
            "revoke_reason IN ('owner_revoked', 'replaced')", name="revoke_reason_is_known"
        ),
        CheckConstraint("(revoked_at IS NULL) = (revoke_reason IS NULL)", name="revocation_paired"),
        Index(
            "uq_metadata_rule_key_active",
            "rule_key",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index(
            "uq_metadata_rule_name_active",
            "library_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_metadata_rule_library_id", "library_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    rule_key: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    #: Null for the whole library.
    folder: Mapped[str | None] = mapped_column(Text)
    settings: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    decided_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))
    revoked_at: Mapped[datetime | None] = mapped_column()
    revoke_reason: Mapped[str | None] = mapped_column(String(32))
    #: When what it accepts last changed.
    last_changed_at: Mapped[datetime | None] = mapped_column()


class MetadataRuleAnswer(Base):
    """What a rule accepts for a track, worked out again each time rules run (ADR-0080)."""

    __tablename__ = "metadata_rule_answer"
    __table_args__ = (
        CheckConstraint("kind IN ('album', 'match')", name="kind_is_known"),
        Index("ix_metadata_rule_answer_library_id", "library_id"),
        Index("ix_metadata_rule_answer_rule_id", "rule_id"),
        Index("ix_metadata_rule_answer_revision_id", "revision_id"),
    )

    file_id: Mapped[UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    rule_id: Mapped[UUID] = mapped_column(
        ForeignKey("metadata_rule.id", ondelete="CASCADE"), nullable=False
    )
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    recording_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    release_id: Mapped[UUID | None] = mapped_column(Uuid)
    fields: Mapped[list[Any]] = mapped_column(JsonDict, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))


class MetadataManualSearch(Base):
    """A search the owner asked for, and what it found (ADR-0083)."""

    __tablename__ = "metadata_manual_search"
    __table_args__ = (
        CheckConstraint("kind IN ('recording', 'sound', 'words')", name="kind_is_known"),
        CheckConstraint(
            "status IN ('done', 'failed', 'stopped', 'waiting')", name="status_is_known"
        ),
        Index(
            "uq_metadata_manual_search_waiting",
            "file_id",
            unique=True,
            postgresql_where=text("status = 'waiting'"),
        ),
        Index("ix_metadata_manual_search_library_id", "library_id", "status"),
        Index("ix_metadata_manual_search_file_id", "file_id", "requested_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    file_id: Mapped[UUID] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), nullable=False)
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    artist: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    recording_id: Mapped[UUID | None] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(32))
    #: Best first, as :class:`MetadataCandidate` holds them.
    candidates: Mapped[list[Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'[]'::jsonb")
    )
    requested_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))
    answered_at: Mapped[datetime | None] = mapped_column()
