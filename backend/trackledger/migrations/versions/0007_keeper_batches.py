"""Persist bulk keeper previews and per-group outcomes."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007"
down_revision = "0006a"


def upgrade() -> None:
    op.create_table(
        "keeper_batch",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column(
            "library_id", sa.Uuid, sa.ForeignKey("library.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("job_id", sa.Uuid, sa.ForeignKey("job.id", ondelete="SET NULL")),
        *(sa.Column(name, sa.Integer, nullable=False) for name in ("total", "processed", "saved")),
    )
    op.create_table(
        "keeper_batch_item",
        sa.Column(
            "batch_id",
            sa.Uuid,
            sa.ForeignKey("keeper_batch.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("position", sa.Integer, primary_key=True),
        sa.Column("group_key", sa.String(256), nullable=False),
        sa.Column("keeper_id", sa.Uuid, nullable=False),
        sa.Column("members", JSONB, nullable=False),
        sa.Column("skip_reason", sa.Text),
    )


def downgrade() -> None:
    op.drop_table("keeper_batch_item")
    op.drop_table("keeper_batch")
