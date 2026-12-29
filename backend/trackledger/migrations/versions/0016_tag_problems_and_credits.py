"""Tag problems and tidied credits (release 0.5.3)."""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"

_KINDS = "'duplicate_eligibility', 'keeper_ranking', 'metadata_preference', 'path_naming'"
_CLASSES = (
    "'bytes', 'decoded', 'owner_confirmed', 'payload', 'rule_accepted', "
    "'metadata_match', 'owner_typed'"
)


def _checks(kinds: str, classes: str) -> None:
    for name, table, condition in (
        ("ck_policy_kind_is_known", "policy", f"kind IN ({kinds})"),
        ("ck_action_evidence_class_is_known", "action", f"evidence_class IN ({classes})"),
    ):
        op.drop_constraint(op.f(name), table, type_="check")
        op.create_check_constraint(op.f(name), table, condition)


def _key(
    name: str, target: str, *, ondelete: str = "CASCADE", nullable: bool = False
) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid, sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "metadata_problem",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        _key("library_id", "library.id"),
        _key("run_id", "simulation_run.id"),
        _key("file_id", "file.id"),
        _key("revision_id", "file_revision.id"),
        _key("action_id", "action.id", nullable=True),
        sa.Column("field", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("value", sa.Text, nullable=True),
        sa.Column("other", sa.Text, nullable=True),
        _key("other_file_id", "file.id", ondelete="SET NULL", nullable=True),
        sa.Column("other_tracks", sa.Integer, nullable=True),
        sa.CheckConstraint(
            "kind IN ('conflicting', 'credit', 'malformed', 'placeholder', 'spelled')",
            name=op.f("ck_metadata_problem_kind_is_known"),
        ),
    )
    op.create_index(
        "ix_metadata_problem_library_id",
        "metadata_problem",
        ["library_id", "run_id", "kind", "file_id"],
    )
    for column in ("run_id", "file_id", "revision_id", "action_id", "other_file_id"):
        op.create_index(f"ix_metadata_problem_{column}", "metadata_problem", [column])
    _checks(f"{_KINDS}, 'credit_format'", f"{_CLASSES}, 'credit_format'")


def downgrade() -> None:
    op.drop_table("metadata_problem")
    # A batch holding one of these cannot stay: its manifest would no longer match.
    op.execute(
        "DELETE FROM batch WHERE id IN (SELECT batch_id FROM batch_action JOIN action "
        "ON action.id = batch_action.action_id WHERE action.evidence_class = 'credit_format')"
    )
    op.execute("DELETE FROM action WHERE evidence_class = 'credit_format'")
    op.execute("DELETE FROM policy WHERE kind = 'credit_format'")
    # Deferred key checks from the deletes would otherwise block altering the tables.
    op.execute("SET CONSTRAINTS ALL IMMEDIATE")
    _checks(_KINDS, _CLASSES)
