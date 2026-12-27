"""Stored path previews (release 0.4.5)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0012"
down_revision = "0011"


def _cascade(target: str) -> sa.ForeignKey:
    return sa.ForeignKey(target, ondelete="CASCADE")


def upgrade() -> None:
    op.create_table(
        "path_preview",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("library_id", sa.Uuid, _cascade("library.id"), nullable=False),
        sa.Column("template", JSONB, nullable=False),
        sa.Column("basis", JSONB, nullable=False),
        sa.Column("counts", JSONB, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        comment="Projected paths as a report. Nothing is carried out from it.",
    )
    op.create_index(
        "ix_path_preview_library_id_created_at", "path_preview", ["library_id", "created_at"]
    )
    op.create_table(
        "path_preview_item",
        sa.Column("preview_id", sa.Uuid, _cascade("path_preview.id"), primary_key=True),
        sa.Column("position", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("file_id", sa.Uuid, _cascade("file.id"), nullable=False),
        sa.Column("revision_id", sa.Uuid, _cascade("file_revision.id"), nullable=True),
        sa.Column("current_path", sa.String(4096), nullable=False),
        sa.Column("projected_path", sa.String(4096), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("notes", JSONB, nullable=False),
        sa.CheckConstraint(
            "status IN ('clash', 'moves', 'no_title', 'reserved', 'unchanged')",
            name=op.f("ck_path_preview_item_status_is_known"),
        ),
    )
    op.create_index(
        "ix_path_preview_item_preview_id_status_position",
        "path_preview_item",
        ["preview_id", "status", "position"],
    )
    op.create_index("ix_path_preview_item_file_id", "path_preview_item", ["file_id"])
    op.create_index("ix_path_preview_item_revision_id", "path_preview_item", ["revision_id"])
    op.create_table(
        "path_preview_clash",
        sa.Column("preview_id", sa.Uuid, _cascade("path_preview.id"), primary_key=True),
        sa.Column("position", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("differs_by", sa.String(8), nullable=False),
        sa.Column("place", sa.String(4096), nullable=False),
        sa.Column("member_count", sa.Integer, nullable=False),
        sa.Column("members", JSONB, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("path_preview_clash")
    op.drop_table("path_preview_item")
    op.drop_table("path_preview")
