"""Metadata provider lookups (release 0.5.0)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0013"
down_revision = "0012"


def _cascade(target: str) -> sa.ForeignKey:
    return sa.ForeignKey(target, ondelete="CASCADE")


def _now(name: str) -> sa.Column[object]:
    return sa.Column(
        name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )


def upgrade() -> None:
    op.create_table(
        "provider_consent",
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("enabled", sa.Boolean, nullable=False),
        _now("changed_at"),
    )
    op.create_table(
        "provider_throttle",
        sa.Column("provider", sa.String(32), primary_key=True),
        _now("next_request_at"),
    )
    op.create_table(
        "provider_cache",
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("request", sa.String(1024), primary_key=True),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("recordings", JSONB, nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('found', 'no_match')", name=op.f("ck_provider_cache_outcome_is_known")
        ),
    )
    op.create_index("ix_provider_cache_expires_at", "provider_cache", ["expires_at"])
    op.create_table(
        "metadata_lookup_item",
        sa.Column("run_id", sa.Uuid, primary_key=True),
        sa.Column("file_id", sa.Uuid, _cascade("file.id"), primary_key=True),
        sa.Column("library_id", sa.Uuid, _cascade("library.id"), nullable=False),
    )
    op.create_index("ix_metadata_lookup_item_file_id", "metadata_lookup_item", ["file_id"])
    op.create_index("ix_metadata_lookup_item_library_id", "metadata_lookup_item", ["library_id"])
    op.create_table(
        "metadata_result",
        sa.Column("file_id", sa.Uuid, _cascade("file.id"), primary_key=True),
        sa.Column("library_id", sa.Uuid, _cascade("library.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("revision_id", sa.Uuid, _cascade("file_revision.id"), nullable=False),
        sa.Column("observed_artist", sa.String(512), nullable=True),
        sa.Column("observed_title", sa.String(512), nullable=True),
        sa.Column("approval_ids", ARRAY(sa.Uuid), nullable=False),
        sa.Column("rules_version", sa.Integer, nullable=False),
        sa.Column("asked_artist", sa.String(512), nullable=True),
        sa.Column("asked_title", sa.String(512), nullable=True),
        sa.Column("asked_duration_seconds", sa.Float, nullable=True),
        _now("looked_up_at"),
        sa.CheckConstraint(
            "status IN ('matched', 'ambiguous', 'unmatched')",
            name=op.f("ck_metadata_result_status_is_known"),
        ),
        sa.CheckConstraint(
            "reason IN ('all_differ', 'identifier_conflict', 'missing_tags', 'not_certain', "
            "'nothing_found', 'one_match', 'several_matches')",
            name=op.f("ck_metadata_result_reason_is_known"),
        ),
    )
    op.create_index("ix_metadata_result_library_id", "metadata_result", ["library_id"])
    op.create_index("ix_metadata_result_revision_id", "metadata_result", ["revision_id"])
    op.create_table(
        "metadata_candidate",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("file_id", sa.Uuid, _cascade("metadata_result.file_id"), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("recording_id", sa.Uuid, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("version", sa.Text, nullable=True),
        sa.Column("artist_credit", JSONB, nullable=False),
        sa.Column("length_ms", sa.Integer, nullable=True),
        sa.Column("isrcs", JSONB, nullable=False),
        sa.Column("releases", JSONB, nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("comparison", JSONB, nullable=False),
        sa.Column("verdict", sa.String(16), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source IN ('isrc', 'recording_id', 'search')",
            name=op.f("ck_metadata_candidate_source_is_known"),
        ),
        sa.CheckConstraint(
            "verdict IN ('different', 'holds_up', 'possible')",
            name=op.f("ck_metadata_candidate_verdict_is_known"),
        ),
        sa.UniqueConstraint(
            "file_id", "recording_id", name=op.f("uq_metadata_candidate_file_id_recording_id")
        ),
        sa.UniqueConstraint(
            "file_id", "position", name=op.f("uq_metadata_candidate_file_id_position")
        ),
    )


def downgrade() -> None:
    op.drop_table("metadata_candidate")
    op.drop_table("metadata_result")
    op.drop_table("metadata_lookup_item")
    op.drop_table("provider_cache")
    op.drop_table("provider_throttle")
    op.drop_table("provider_consent")
