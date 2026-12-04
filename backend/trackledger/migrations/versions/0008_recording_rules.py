"""Revision-scoped recording evidence and owner-configured acceptance rules."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.add_column(
        "pair_decision",
        sa.Column("automatic", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "recording_policy",
        sa.Column(
            "library_id", sa.Uuid, sa.ForeignKey("library.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("rules", JSONB, nullable=False),
    )
    op.create_table(
        "recording_measurement",
        *(
            sa.Column(
                name,
                sa.Uuid,
                sa.ForeignKey("file_revision.id", ondelete="CASCADE"),
                primary_key=True,
            )
            for name in ("revision_a_id", "revision_b_id")
        ),
        sa.Column("evidence", JSONB, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("recording_measurement")
    op.drop_table("recording_policy")
    op.drop_column("pair_decision", "automatic")
