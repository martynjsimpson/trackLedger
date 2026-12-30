"""Values measured from the audio (release 0.6.1).

Upgrading changes no data and ends no approval. Downgrading deletes the readings,
their proposals, any batch that holds one, and the measuring jobs.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0023"
down_revision = "0022"
_CLASSES = [
    "bytes",
    "payload",
    "decoded",
    "owner_confirmed",
    "rule_accepted",
    "metadata_match",
    "owner_typed",
    "credit_format",
    "artist_mapping",
    "path_template",
]
_KEY = "fk_batch_action_decision_id_action_decision"


def _classes(values: list[str]) -> None:
    op.drop_constraint(op.f("ck_action_evidence_class_is_known"), "action", type_="check")
    op.create_check_constraint(
        op.f("ck_action_evidence_class_is_known"),
        "action",
        "evidence_class IN (" + ", ".join(f"'{v}'" for v in sorted(values)) + ")",
    )


def upgrade() -> None:
    op.create_table(
        "audio_analysis",
        sa.Column(
            "revision_id",
            sa.Uuid,
            sa.ForeignKey("file_revision.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("measure", sa.String(16), primary_key=True),
        sa.Column(
            "library_id", sa.Uuid, sa.ForeignKey("library.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("audio_key", sa.String(255)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("level", sa.String(16)),
        sa.Column("value", sa.String(32)),
        sa.Column("reason", sa.String(32)),
        sa.Column("algorithm", sa.String(32), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column(
            "detail", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("took_ms", sa.Integer),
        sa.Column(
            "measured_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "measure IN ('key', 'tempo')", name=op.f("ck_audio_analysis_measure_is_known")
        ),
        sa.CheckConstraint(
            "status IN ('failed', 'measured', 'unavailable', 'unknown')",
            name=op.f("ck_audio_analysis_status_is_known"),
        ),
        sa.CheckConstraint(
            "(status = 'measured') = (value IS NOT NULL) AND (status = 'measured') = (level IS NOT NULL) "
            "AND (status = 'measured') = (reason IS NULL)",
            name=op.f("ck_audio_analysis_status_is_one_thing"),
        ),
        comment="One current reading of each kind for one revision's audio.",
    )
    op.create_index(
        "ix_audio_analysis_audio_key",
        "audio_analysis",
        ["audio_key", "measure"],
        postgresql_where=sa.text("audio_key IS NOT NULL"),
    )
    op.create_index("ix_audio_analysis_library", "audio_analysis", ["library_id", "measured_at"])
    _classes([*_CLASSES, "measured", "measured_check"])


def downgrade() -> None:
    op.drop_table("audio_analysis")
    op.drop_constraint(op.f(_KEY), "batch_action", type_="foreignkey")
    op.execute(
        "DELETE FROM batch WHERE id IN (SELECT b.batch_id FROM batch_action b JOIN action a ON a.id = b.action_id "
        "WHERE a.evidence_class IN ('measured', 'measured_check'))"
    )
    op.execute(
        "DELETE FROM decision_preview WHERE evidence_classes ?| array['measured', 'measured_check']"
    )
    op.execute("DELETE FROM action WHERE evidence_class IN ('measured', 'measured_check')")
    # An older worker has no handler for these.
    op.execute("DELETE FROM job WHERE kind = 'audio_measurement'")
    # PostgreSQL will not alter a table with deferred checks still pending.
    op.execute("SET CONSTRAINTS ALL IMMEDIATE")
    op.create_foreign_key(
        op.f(_KEY),
        "batch_action",
        "action_decision",
        ["decision_id"],
        ["id"],
        deferrable=True,
        initially="DEFERRED",
    )
    _classes(_CLASSES)
