"""Skipped clean-up stages (release 0.6.3).

Downgrading forgets what was skipped, and nothing else.
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"


def upgrade() -> None:
    op.create_table(
        "workspace_skip",
        sa.Column("library_id", sa.Uuid(), nullable=False),
        sa.Column("stage", sa.String(24), nullable=False),
        sa.Column("skipped", sa.Boolean(), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "stage IN ('acoustid', 'covers', 'musicbrainz', 'tempo_key')",
            name=op.f("ck_workspace_skip_stage_is_known"),
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["library.id"],
            name=op.f("fk_workspace_skip_library_id_library"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("library_id", "stage", name=op.f("pk_workspace_skip")),
    )


def downgrade() -> None:
    op.drop_table("workspace_skip")
