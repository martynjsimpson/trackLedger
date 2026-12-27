"""Rule sets, simulation runs and proposals (release 0.4)."""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"

_KIND_CHECK = "ck_library_operation_kind_is_known"


def _uuid(
    name: str, target: str, *, ondelete: str = "CASCADE", null: bool = False
) -> sa.Column[Any]:
    return sa.Column(name, sa.Uuid, sa.ForeignKey(target, ondelete=ondelete), nullable=null)


def _stamp(name: str, *, default: bool = True, null: bool = False) -> sa.Column[Any]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=null,
        server_default=sa.text("now()") if default else None,
    )


def _json(name: str, *, empty: bool = False) -> sa.Column[Any]:
    return sa.Column(
        name, JSONB, nullable=False, server_default=sa.text("'{}'::jsonb") if empty else None
    )


def _replace_kind_check(kinds: str) -> None:
    op.drop_constraint(op.f(_KIND_CHECK), "library_operation", type_="check")
    op.create_check_constraint(op.f(_KIND_CHECK), "library_operation", f"kind IN ({kinds})")


def upgrade() -> None:
    op.create_table(
        "policy",
        sa.Column("id", sa.Uuid, primary_key=True),
        _uuid("library_id", "library.id"),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        _json("rules"),
        sa.Column("rules_hash", sa.String(64), nullable=False),
        sa.Column("source", sa.String(24), nullable=False),
        _stamp("created_at"),
        sa.CheckConstraint(
            "kind IN ('duplicate_eligibility', 'keeper_ranking', 'metadata_preference', "
            "'path_naming')",
            name=op.f("ck_policy_kind_is_known"),
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_policy_version_positive")),
        sa.UniqueConstraint(
            "library_id", "kind", "version", name="uq_policy_library_id_kind_version"
        ),
        comment="Append-only rule-set versions. The highest version per kind is current.",
    )
    op.create_table(
        "simulation_run",
        sa.Column("id", sa.Uuid, primary_key=True),
        _uuid("library_id", "library.id"),
        _uuid("job_id", "job.id", ondelete="SET NULL", null=True),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'running'")),
        _json("policies", empty=True),
        sa.Column("evaluator_version", sa.String(16), nullable=False),
        *(
            sa.Column(name, sa.BigInteger, nullable=False, server_default=sa.text("0"))
            for name in (
                "sets_considered",
                "sets_held",
                "proposals_current",
                "proposals_created",
                "proposals_reused",
                "proposals_superseded",
                "proposals_withdrawn",
                "conflicts",
            )
        ),
        _json("held", empty=True),
        _json("detail", empty=True),
        _stamp("started_at"),
        _stamp("finished_at", default=False, null=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.CheckConstraint(
            "status IN ('cancelled', 'completed', 'failed', 'running')",
            name=op.f("ck_simulation_run_status_is_known"),
        ),
        comment="One policy simulation, with its counts and what it held back.",
    )
    op.create_index(
        "ix_simulation_run_library_started", "simulation_run", ["library_id", "started_at"]
    )
    op.create_table(
        "action",
        sa.Column("id", sa.Uuid, primary_key=True),
        _uuid("library_id", "library.id"),
        sa.Column("action_key", sa.String(64), nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("schema_version", sa.SmallInteger, nullable=False, server_default=sa.text("1")),
        sa.Column("facet", sa.String(32), nullable=False),
        _uuid("target_file_id", "file.id"),
        _uuid("target_revision_id", "file_revision.id"),
        _uuid("counterpart_file_id", "file.id"),
        _uuid("counterpart_revision_id", "file_revision.id"),
        _json("parameters"),
        _json("changes"),
        sa.Column("basis", sa.String(16), nullable=False),
        sa.Column("evidence_class", sa.String(24), nullable=False),
        sa.Column("evidence_fingerprint", sa.String(64), nullable=False),
        _json("evidence"),
        _json("reasons"),
        sa.Column("status", sa.String(24), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("stale_reason", sa.String(32), nullable=True),
        _stamp("status_changed_at"),
        _stamp("created_at"),
        _uuid("first_run_id", "simulation_run.id", ondelete="SET NULL", null=True),
        _uuid("last_run_id", "simulation_run.id", ondelete="SET NULL", null=True),
        sa.CheckConstraint(
            "type IN ('quarantine_file', 'set_artwork', 'set_tag_fields')",
            name=op.f("ck_action_type_is_known"),
        ),
        sa.CheckConstraint("basis IN ('owner', 'policy')", name=op.f("ck_action_basis_is_known")),
        sa.CheckConstraint(
            "evidence_class IN ('bytes', 'decoded', 'owner_confirmed', 'payload', 'rule_accepted')",
            name=op.f("ck_action_evidence_class_is_known"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'proposed', 'stale')", name=op.f("ck_action_status_is_known")
        ),
        sa.CheckConstraint(
            "stale_reason IS NULL OR stale_reason IN ('no_longer_proposed', 'superseded')",
            name=op.f("ck_action_stale_reason_is_known"),
        ),
        sa.CheckConstraint(
            "(status = 'stale') = (stale_reason IS NOT NULL)",
            name=op.f("ck_action_stale_has_reason"),
        ),
        sa.CheckConstraint("jsonb_array_length(changes) > 0", name=op.f("ck_action_has_changes")),
        sa.CheckConstraint("jsonb_array_length(reasons) > 0", name=op.f("ck_action_has_reasons")),
        sa.UniqueConstraint("action_key", name="uq_action_action_key"),
        comment="Proposals. Identity is derived from their inputs (ADR-0029).",
    )
    op.create_index("ix_action_listing", "action", ["library_id", "status", "type", "id"])
    op.create_index(
        "ix_action_question",
        "action",
        ["library_id", "target_file_id", "type", "facet", "status"],
    )
    op.create_index("ix_action_counterpart", "action", ["counterpart_file_id", "status"])
    op.create_index("ix_action_last_run", "action", ["last_run_id"])
    op.create_table(
        "action_policy",
        sa.Column(
            "action_id", sa.Uuid, sa.ForeignKey("action.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "policy_id",
            sa.Uuid,
            sa.ForeignKey("policy.id", deferrable=True, initially="DEFERRED"),
            primary_key=True,
        ),
    )
    op.create_index("ix_action_policy_policy_id", "action_policy", ["policy_id"])
    op.create_table(
        "action_dependency",
        *(
            sa.Column(
                name, sa.Uuid, sa.ForeignKey("action.id", ondelete="CASCADE"), primary_key=True
            )
            for name in ("successor_id", "predecessor_id")
        ),
        sa.Column("reason", sa.String(48), nullable=False),
        sa.CheckConstraint(
            "successor_id <> predecessor_id", name=op.f("ck_action_dependency_not_self")
        ),
    )
    op.create_index("ix_action_dependency_predecessor_id", "action_dependency", ["predecessor_id"])
    _replace_kind_check("'analysis', 'scan', 'simulation'")


def downgrade() -> None:
    # First, or restoring the narrower CHECK fails on a database that has simulated.
    op.execute("DELETE FROM library_operation WHERE kind = 'simulation'")
    _replace_kind_check("'analysis', 'scan'")
    for table in ("action_dependency", "action_policy", "action", "simulation_run", "policy"):
        op.drop_table(table)
