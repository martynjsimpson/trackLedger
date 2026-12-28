"""Frozen execution batches (release 0.4.3)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0011"
down_revision = "0010"


def upgrade() -> None:
    op.create_table(
        "batch",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column(
            "library_id", sa.Uuid, sa.ForeignKey("library.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("operation_count", sa.Integer, nullable=False),
        sa.Column("manifest_hash", sa.String(64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by", sa.Text, nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("operation_count > 0", name=op.f("ck_batch_has_operations")),
        sa.CheckConstraint(
            "(confirmed_at IS NULL) = (confirmed_by IS NULL)",
            name=op.f("ck_batch_confirmation_names_owner"),
        ),
        comment="Operations the owner reviews and confirms. Nothing carries them out.",
    )
    op.create_index(
        "uq_batch_open",
        "batch",
        ["library_id"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.create_table(
        "batch_action",
        sa.Column(
            "batch_id", sa.Uuid, sa.ForeignKey("batch.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("position", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column(
            "action_id",
            sa.Uuid,
            sa.ForeignKey("action.id", deferrable=True, initially="DEFERRED"),
            nullable=False,
        ),
        sa.Column(
            "decision_id",
            sa.Uuid,
            sa.ForeignKey("action_decision.id", deferrable=True, initially="DEFERRED"),
            nullable=False,
        ),
        sa.Column("depends_on", JSONB, nullable=False),
        sa.Column("operation", JSONB, nullable=False),
        sa.UniqueConstraint("batch_id", "action_id", name="uq_batch_action_batch_id_action_id"),
    )
    op.create_index("ix_batch_action_action_id", "batch_action", ["action_id"])


def downgrade() -> None:
    op.drop_table("batch_action")
    op.drop_table("batch")
