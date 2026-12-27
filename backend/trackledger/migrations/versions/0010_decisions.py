"""Owner decisions on proposals and bulk decision previews (release 0.4.1)."""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010"
down_revision = "0009"


def _uuid(
    name: str, target: str, *, ondelete: str = "CASCADE", null: bool = False
) -> sa.Column[Any]:
    return sa.Column(name, sa.Uuid, sa.ForeignKey(target, ondelete=ondelete), nullable=null)


def _stamp(name: str, *, default: bool = False, null: bool = False) -> sa.Column[Any]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=null,
        server_default=sa.text("now()") if default else None,
    )


def _key(name: str, target: str) -> sa.Column[Any]:
    return sa.Column(name, sa.Uuid, sa.ForeignKey(target, ondelete="CASCADE"), primary_key=True)


def upgrade() -> None:
    op.create_table(
        "decision_preview",
        sa.Column("id", sa.Uuid, primary_key=True),
        _uuid("library_id", "library.id"),
        sa.Column("verb", sa.String(16), nullable=False),
        sa.Column("action_type", sa.String(32), nullable=False),
        sa.Column("evidence_classes", JSONB, nullable=False),
        sa.Column("filters", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("matched", sa.Integer, nullable=False),
        sa.Column("eligible", sa.Integer, nullable=False),
        _stamp("created_at", default=True),
        _stamp("expires_at"),
        _stamp("confirmed_at", null=True),
        sa.Column("applied", sa.Integer, nullable=True),
        sa.Column("skipped", sa.Integer, nullable=True),
        sa.CheckConstraint(
            "verb IN ('approve', 'reject', 'revoke')",
            name=op.f("ck_decision_preview_verb_is_known"),
        ),
        sa.CheckConstraint(
            "action_type IN ('quarantine_file', 'set_artwork', 'set_tag_fields')",
            name=op.f("ck_decision_preview_action_type_is_known"),
        ),
        sa.CheckConstraint(
            "jsonb_array_length(evidence_classes) > 0",
            name=op.f("ck_decision_preview_has_evidence_classes"),
        ),
        comment="What a bulk decision matched. Confirmed rows are the record of it.",
    )
    op.create_index(
        "ix_decision_preview_library_created", "decision_preview", ["library_id", "created_at"]
    )
    op.create_table(
        "decision_preview_item",
        _key("preview_id", "decision_preview.id"),
        _key("action_id", "action.id"),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("exception_code", sa.String(32), nullable=True),
        sa.Column("skip_reason", sa.String(32), nullable=True),
    )
    op.create_index(
        "ix_decision_preview_item_position", "decision_preview_item", ["preview_id", "position"]
    )
    op.create_index("ix_decision_preview_item_action_id", "decision_preview_item", ["action_id"])
    op.create_table(
        "action_decision",
        sa.Column("id", sa.Uuid, primary_key=True),
        _uuid("library_id", "library.id"),
        _uuid("action_id", "action.id"),
        sa.Column("verdict", sa.String(16), nullable=False),
        sa.Column("source", sa.String(24), nullable=False),
        _uuid("preview_id", "decision_preview.id", ondelete="SET NULL", null=True),
        sa.Column("note", sa.Text, nullable=True),
        _stamp("decided_at", default=True),
        _stamp("revoked_at", null=True),
        sa.Column("revoke_reason", sa.String(48), nullable=True),
        _uuid("revoked_preview_id", "decision_preview.id", ondelete="SET NULL", null=True),
        sa.CheckConstraint(
            "verdict IN ('approved', 'rejected')",
            name=op.f("ck_action_decision_verdict_is_known"),
        ),
        sa.CheckConstraint(
            "(revoked_at IS NULL) = (revoke_reason IS NULL)",
            name=op.f("ck_action_decision_revocation_has_reason"),
        ),
        comment="Owner approvals and rejections. Never deleted; revoked with a timestamp.",
    )
    op.create_index(
        "uq_action_decision_active",
        "action_decision",
        ["action_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_index("ix_action_decision_action", "action_decision", ["action_id", "decided_at"])
    op.create_index(
        "ix_action_decision_library_active",
        "action_decision",
        ["library_id", "verdict"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_index("ix_action_decision_preview_id", "action_decision", ["preview_id"])
    op.add_column(
        "simulation_run",
        sa.Column("approvals_ended", sa.BigInteger, nullable=False, server_default=sa.text("0")),
    )


def downgrade() -> None:
    op.drop_column("simulation_run", "approvals_ended")
    for table in ("action_decision", "decision_preview_item", "decision_preview"):
        op.drop_table(table)
