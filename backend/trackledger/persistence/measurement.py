"""What has been measured in the audio itself (ADR-0104)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from trackledger.persistence.base import Base, JsonDict, utcnow_column

__all__ = ["AudioAnalysis"]


class AudioAnalysis(Base):
    """One current reading of one kind for one revision's audio."""

    __tablename__ = "audio_analysis"
    __table_args__ = (
        CheckConstraint(
            "measure IN ('bandwidth', 'clipping', 'key', 'tempo', 'transcode')",
            name="measure_is_known",
        ),
        CheckConstraint(
            "status IN ('failed', 'measured', 'unavailable', 'unknown')", name="status_is_known"
        ),
        # No check on the values of ``level``: a later release adds others.
        CheckConstraint(
            "(status = 'measured') = (value IS NOT NULL) "
            "AND (status = 'measured') = (level IS NOT NULL) "
            "AND (status = 'measured') = (reason IS NULL)",
            name="status_is_one_thing",
        ),
        Index(
            "ix_audio_analysis_audio_key",
            "audio_key",
            "measure",
            postgresql_where=text("audio_key IS NOT NULL"),
        ),
        Index("ix_audio_analysis_library", "library_id", "measured_at"),
        {"comment": "One current reading of each kind for one revision's audio."},
    )

    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), primary_key=True
    )
    measure: Mapped[str] = mapped_column(String(16), primary_key=True)
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    #: The encoded audio's identity, or null where it could not be identified.
    audio_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    value: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    algorithm: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'{}'::jsonb")
    )
    #: Null for a reading that was reused, or needed no decoding.
    took_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    measured_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
