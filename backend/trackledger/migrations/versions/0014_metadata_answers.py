"""The owner's answers about metadata matches (release 0.5.1)."""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0014"
down_revision = "0013"

_CLASSES = "'bytes', 'decoded', 'owner_confirmed', 'payload', 'rule_accepted'"
_NEW_CLASSES = "'metadata_match', 'owner_typed'"


def _key(name: str, target: str, **kwargs: Any) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid, sa.ForeignKey(target, ondelete="CASCADE"), **kwargs)


def _time(name: str, **kwargs: Any) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), **kwargs)


def _evidence_classes(known: str) -> None:
    op.drop_constraint(op.f("ck_action_evidence_class_is_known"), "action", type_="check")
    op.create_check_constraint(
        op.f("ck_action_evidence_class_is_known"), "action", f"evidence_class IN ({known})"
    )


def upgrade() -> None:
    op.create_table(
        "metadata_accept_preview",
        sa.Column("id", sa.Uuid, primary_key=True),
        _key("library_id", "library.id", nullable=False),
        sa.Column("filters", JSONB, nullable=False),
        sa.Column("respell", JSONB, nullable=False),
        sa.Column("matched", sa.Integer, nullable=False),
        sa.Column("eligible", sa.Integer, nullable=False),
        sa.Column("applied", sa.Integer, nullable=True),
        sa.Column("skipped", sa.Integer, nullable=True),
        _time("created_at", nullable=False, server_default=sa.text("now()")),
        _time("expires_at", nullable=False),
        _time("confirmed_at", nullable=True),
    )
    op.create_index(
        "ix_metadata_accept_preview_expires_at", "metadata_accept_preview", ["expires_at"]
    )
    op.create_table(
        "metadata_accept_preview_item",
        _key("preview_id", "metadata_accept_preview.id", primary_key=True),
        _key("file_id", "file.id", primary_key=True),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("revision_id", sa.Uuid, nullable=False),
        sa.Column("recording_id", sa.Uuid, nullable=False),
        sa.Column("fields", JSONB, nullable=False),
        sa.Column("skip_reason", sa.String(32), nullable=True),
    )
    op.create_index(
        "ix_metadata_accept_preview_item_file_id", "metadata_accept_preview_item", ["file_id"]
    )
    op.create_table(
        "metadata_decision",
        sa.Column("id", sa.Uuid, primary_key=True),
        _key("library_id", "library.id", nullable=False),
        _key("file_id", "file.id", nullable=False),
        _key("revision_id", "file_revision.id", nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("subject", sa.String(64), nullable=False, server_default=sa.text("''")),
        sa.Column("provider", sa.String(32), nullable=True),
        sa.Column("recording_id", sa.Uuid, nullable=True),
        sa.Column("locked", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("value", sa.Text, nullable=True),
        sa.Column("fields", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("snapshot", JSONB, nullable=True),
        sa.Column("source", sa.String(24), nullable=False),
        sa.Column(
            "preview_id",
            sa.Uuid,
            sa.ForeignKey("metadata_accept_preview.id", ondelete="SET NULL"),
            nullable=True,
        ),
        _time("decided_at", nullable=False, server_default=sa.text("now()")),
        _time("revoked_at", nullable=True),
        sa.Column("revoke_reason", sa.String(32), nullable=True),
        *(
            sa.CheckConstraint(condition, name=op.f(f"ck_metadata_decision_{name}"))
            for name, condition in (
                ("kind_is_known", "kind IN ('field', 'match', 'reject')"),
                ("source_is_known", "source IN ('bulk', 'owner')"),
                ("revoke_reason_is_known", "revoke_reason IN ('owner_revoked', 'replaced')"),
                ("revocation_paired", "(revoked_at IS NULL) = (revoke_reason IS NULL)"),
                ("reject_names_one", "kind <> 'reject' OR recording_id IS NOT NULL"),
                ("field_is_one_thing", "kind <> 'field' OR locked = (value IS NULL)"),
                ("value_not_blank", "btrim(value) <> ''"),
            )
        ),
    )
    op.create_index(
        "uq_metadata_decision_active",
        "metadata_decision",
        ["file_id", "kind", "subject"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_index(
        "ix_metadata_decision_library_id",
        "metadata_decision",
        ["library_id", "kind"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    for name, columns in (
        ("file_id", ["file_id", "decided_at"]),
        ("revision_id", ["revision_id"]),
        ("preview_id", ["preview_id"]),
    ):
        op.create_index(f"ix_metadata_decision_{name}", "metadata_decision", columns)
    _evidence_classes(f"{_CLASSES}, {_NEW_CLASSES}")


def downgrade() -> None:
    # A batch holding one of these cannot stay: its manifest would no longer match.
    of_these = f"evidence_class IN ({_NEW_CLASSES})"
    op.execute(
        "DELETE FROM batch WHERE id IN (SELECT batch_id FROM batch_action JOIN action "  # noqa: S608
        f"ON action.id = batch_action.action_id WHERE action.{of_these})"
    )
    op.execute(f"DELETE FROM action WHERE {of_these}")  # noqa: S608
    # Deferred key checks from the deletes would otherwise block altering the table.
    op.execute("SET CONSTRAINTS ALL IMMEDIATE")
    _evidence_classes(_CLASSES)
    op.drop_table("metadata_decision")
    op.drop_table("metadata_accept_preview_item")
    op.drop_table("metadata_accept_preview")
