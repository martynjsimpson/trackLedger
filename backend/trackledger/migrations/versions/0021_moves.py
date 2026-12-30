"""Moves planned from a path preview (release 0.5.8).

Upgrading changes no data and ends no approval. Downgrading deletes every move,
its decisions, and any batch that holds one.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0021"
down_revision = "0020"

_TYPES = ["quarantine_file", "set_tag_fields", "set_artwork"]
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
]
_DECISION_KEY = "fk_batch_action_decision_id_action_decision"


def _checks(types: list[str], classes: list[str]) -> None:
    for table, column, name, values in (
        ("action", "type", "ck_action_type_is_known", types),
        ("action", "evidence_class", "ck_action_evidence_class_is_known", classes),
        ("decision_preview", "action_type", "ck_decision_preview_action_type_is_known", types),
    ):
        op.drop_constraint(op.f(name), table, type_="check")
        listed = ", ".join(f"'{value}'" for value in sorted(values))
        op.create_check_constraint(op.f(name), table, f"{column} IN ({listed})")


def upgrade() -> None:
    _checks([*_TYPES, "move_file"], [*_CLASSES, "path_template"])
    op.create_table(
        "action_move",
        sa.Column(
            "action_id",
            sa.Uuid,
            sa.ForeignKey("action.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("based_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("place_key", sa.String(4096), nullable=False),
        sa.Column("folder_keys", postgresql.ARRAY(sa.Text), nullable=False),
        sa.Column("folders", postgresql.ARRAY(sa.Text), nullable=False),
        sa.Column("reserved", postgresql.JSONB, nullable=False),
        sa.CheckConstraint(
            "cardinality(folders) = cardinality(folder_keys)",
            name=op.f("ck_action_move_folders_match_keys"),
        ),
        comment="What a move rests on. Rewritten when the same move is planned again.",
    )


def downgrade() -> None:
    op.drop_table("action_move")
    # Deleting decisions one by one against this key takes minutes on a large library.
    op.drop_constraint(op.f(_DECISION_KEY), "batch_action", type_="foreignkey")
    op.execute(
        "DELETE FROM batch WHERE id IN (SELECT b.batch_id FROM batch_action b "
        "JOIN action a ON a.id = b.action_id WHERE a.type = 'move_file')"
    )
    op.execute("DELETE FROM decision_preview WHERE action_type = 'move_file'")
    op.execute("DELETE FROM action WHERE type = 'move_file'")
    # PostgreSQL will not alter a table with deferred checks still pending.
    op.execute("SET CONSTRAINTS ALL IMMEDIATE")
    op.create_foreign_key(
        op.f(_DECISION_KEY),
        "batch_action",
        "action_decision",
        ["decision_id"],
        ["id"],
        deferrable=True,
        initially="DEFERRED",
    )
    _checks(_TYPES, _CLASSES)
