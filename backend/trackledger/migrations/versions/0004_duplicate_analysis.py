"""duplicate analysis: evidence, groups, pairs and review decisions

Revision ID: 0004
Revises: 0003
Created: 2026-12-01 21:06:27.652554

Purely additive. Eleven new tables, no existing column altered, no existing row
touched, nothing read from a music file. A populated 0.2.6 installation keeps
its installation identity, file identities, revisions, tags, artwork, assets,
exclusions, settings and job history, and needs no rescan: release 0.3 derives
its evidence from revisions that already exist.

**There is no backfill, and that is deliberate.** 0.2.5's migration could set
`container` and `audio_codec` in SQL because `file_revision.codec` already held
the evidence. Nothing of the kind applies here: a payload hash, a decoded hash
and a fingerprint each require reading the file, which a migration must never
do — it runs in a container with no music mount. So every file starts with no
analysis evidence, the Duplicates page says so rather than reporting zero
duplicates, and the first owner-initiated analysis run computes it.

**Byte equality is the exception, and it needs no evidence row.** The whole-file
SHA-256 is already on `file_revision`, recorded by every scan since 0.2. Exact
grouping reads it directly, so the owner's existing catalogue can be grouped by
byte equality without re-reading a single file. That is why `file_evidence` has
no `bytes` mechanism: a second copy of that hash would have no second source.

**`library.mount_identity` stays dormant here.** 0.3 is the release that starts
populating it — detecting a replaced mount is what it exists for — but the
value comes from a live probe of the mounted filesystem, and this migration has
no music mount to probe. The worker writes it at the start of its first scan or
analysis run. Adding a column is a migration's job; observing the filesystem is
not.

Reversible: `downgrade` drops all eleven tables, and a 0.2.6 installation is
left exactly as it was, minus analysis evidence it can recompute.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "analysis_run",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("library_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default=sa.text("'running'"), nullable=False
        ),
        sa.Column(
            "mechanisms",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "coverage_complete", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("files_considered", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "evidence_computed", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("evidence_reused", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "evidence_unsupported", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "evidence_unavailable", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("evidence_failed", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("groups_built", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "candidate_pairs_examined", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("pairs_recorded", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("blocks_capped", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("pairs_capped", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "decisions_invalidated", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "detail",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "mode IN ('full', 'incremental')", name=op.f("ck_analysis_run_mode_is_known")
        ),
        sa.CheckConstraint(
            "status IN ('cancelled', 'completed', 'failed', 'running')",
            name=op.f("ck_analysis_run_status_is_known"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["job.id"], name=op.f("fk_analysis_run_job_id_job"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["library.id"],
            name=op.f("fk_analysis_run_library_id_library"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analysis_run")),
        comment="One duplicate-analysis execution, with its coverage and counts.",
    )
    op.create_index(
        "ix_analysis_run_library_started",
        "analysis_run",
        ["library_id", "started_at"],
        unique=False,
    )
    op.create_table(
        "library_operation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("library_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("holder", sa.String(length=128), nullable=True),
        sa.Column(
            "acquired_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_reason", sa.String(length=64), nullable=True),
        sa.CheckConstraint(
            "kind IN ('analysis', 'scan')", name=op.f("ck_library_operation_kind_is_known")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["job.id"],
            name=op.f("fk_library_operation_job_id_job"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["library.id"],
            name=op.f("fk_library_operation_library_id_library"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_operation")),
        comment="Exclusive reservation on a library. One active per library.",
    )
    op.create_index("ix_library_operation_job", "library_operation", ["job_id"], unique=False)
    op.create_index(
        "uq_library_operation_active",
        "library_operation",
        ["library_id"],
        unique=True,
        postgresql_where=sa.text("released_at IS NULL"),
    )
    op.create_table(
        "duplicate_group",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("library_id", sa.Uuid(), nullable=False),
        sa.Column("group_key", sa.String(length=256), nullable=False),
        sa.Column("relation", sa.String(length=16), nullable=False),
        sa.Column("relation_version", sa.String(length=32), nullable=False),
        sa.Column("comparison_domain", sa.String(length=64), nullable=False),
        sa.Column("shared_value", sa.Text(), nullable=False),
        sa.Column("member_count", sa.Integer(), nullable=False),
        sa.Column("total_bytes", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("analysis_run_id", sa.Uuid(), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "relation IN ('bytes', 'decoded', 'payload')",
            name=op.f("ck_duplicate_group_relation_is_known"),
        ),
        sa.CheckConstraint(
            "member_count >= 2", name=op.f("ck_duplicate_group_group_has_at_least_two_members")
        ),
        sa.ForeignKeyConstraint(
            ["analysis_run_id"],
            ["analysis_run.id"],
            name=op.f("fk_duplicate_group_analysis_run_id_analysis_run"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["library.id"],
            name=op.f("fk_duplicate_group_library_id_library"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_duplicate_group")),
        sa.UniqueConstraint("library_id", "group_key", name="unique_group_key"),
        comment="An equality group. Identity is the stable key, not the row id.",
    )
    op.create_index(
        "ix_duplicate_group_relation",
        "duplicate_group",
        ["library_id", "relation", "member_count"],
        unique=False,
    )
    op.create_table(
        "keeper_recommendation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("library_id", sa.Uuid(), nullable=False),
        sa.Column("group_key", sa.String(length=256), nullable=False),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column("recommended_file_id", sa.Uuid(), nullable=True),
        sa.Column("reason_code", sa.String(length=48), nullable=False),
        sa.Column(
            "explanation",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("analysis_run_id", sa.Uuid(), nullable=True),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "outcome IN ('no_valid_file', 'recommended', 'unresolved')",
            name=op.f("ck_keeper_recommendation_outcome_is_known"),
        ),
        sa.ForeignKeyConstraint(
            ["analysis_run_id"],
            ["analysis_run.id"],
            name=op.f("fk_keeper_recommendation_analysis_run_id_analysis_run"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["library.id"],
            name=op.f("fk_keeper_recommendation_library_id_library"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["recommended_file_id"],
            ["file.id"],
            name=op.f("fk_keeper_recommendation_recommended_file_id_file"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_keeper_recommendation")),
        sa.UniqueConstraint("library_id", "group_key", name="unique_recommendation_per_group"),
        comment="The recommended keeper for a group, with its full reasoning.",
    )
    op.create_index(
        "ix_keeper_recommendation_outcome",
        "keeper_recommendation",
        ["library_id", "outcome"],
        unique=False,
    )
    op.create_table(
        "duplicate_edge",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("library_id", sa.Uuid(), nullable=False),
        sa.Column("revision_a_id", sa.Uuid(), nullable=False),
        sa.Column("revision_b_id", sa.Uuid(), nullable=False),
        sa.Column("file_a_id", sa.Uuid(), nullable=False),
        sa.Column("file_b_id", sa.Uuid(), nullable=False),
        sa.Column("method", sa.String(length=24), nullable=False),
        sa.Column("method_version", sa.String(length=32), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("classification", sa.String(length=24), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column(
            "evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("analysis_run_id", sa.Uuid(), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "classification IN ('probable_recording', 'related_candidate', 'text_candidate')",
            name=op.f("ck_duplicate_edge_classification_is_known"),
        ),
        sa.CheckConstraint(
            "method IN ('decoded', 'fingerprint', 'payload', 'text')",
            name=op.f("ck_duplicate_edge_method_is_known"),
        ),
        sa.CheckConstraint(
            "revision_a_id < revision_b_id",
            name=op.f("ck_duplicate_edge_pair_is_canonically_ordered"),
        ),
        sa.CheckConstraint(
            "score IS NULL OR (score >= 0 AND score <= 1)",
            name=op.f("ck_duplicate_edge_score_in_range"),
        ),
        sa.ForeignKeyConstraint(
            ["analysis_run_id"],
            ["analysis_run.id"],
            name=op.f("fk_duplicate_edge_analysis_run_id_analysis_run"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["file_a_id"],
            ["file.id"],
            name=op.f("fk_duplicate_edge_file_a_id_file"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["file_b_id"],
            ["file.id"],
            name=op.f("fk_duplicate_edge_file_b_id_file"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["library.id"],
            name=op.f("fk_duplicate_edge_library_id_library"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revision_a_id"],
            ["file_revision.id"],
            name=op.f("fk_duplicate_edge_revision_a_id_file_revision"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revision_b_id"],
            ["file_revision.id"],
            name=op.f("fk_duplicate_edge_revision_b_id_file_revision"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_duplicate_edge")),
        sa.UniqueConstraint("revision_a_id", "revision_b_id", "method", name="unique_pair_method"),
        comment="A similarity pair. The pair is the unit of truth; never merged.",
    )
    op.create_index("ix_duplicate_edge_file_a", "duplicate_edge", ["file_a_id"], unique=False)
    op.create_index("ix_duplicate_edge_file_b", "duplicate_edge", ["file_b_id"], unique=False)
    op.create_index(
        "ix_duplicate_edge_library_class",
        "duplicate_edge",
        ["library_id", "classification", "score"],
        unique=False,
    )
    op.create_table(
        "duplicate_group_member",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["file_id"],
            ["file.id"],
            name=op.f("fk_duplicate_group_member_file_id_file"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["duplicate_group.id"],
            name=op.f("fk_duplicate_group_member_group_id_duplicate_group"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["file_revision.id"],
            name=op.f("fk_duplicate_group_member_revision_id_file_revision"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_duplicate_group_member")),
        sa.UniqueConstraint("group_id", "revision_id", name="unique_group_member"),
        comment="Membership of an equality group. Linear in files, never quadratic.",
    )
    op.create_index(
        "ix_duplicate_group_member_file", "duplicate_group_member", ["file_id"], unique=False
    )
    op.create_table(
        "evidence_block",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("library_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("block_kind", sa.String(length=16), nullable=False),
        sa.Column("block_key", sa.String(length=128), nullable=False),
        sa.CheckConstraint(
            "block_kind IN ('fingerprint', 'text')",
            name=op.f("ck_evidence_block_block_kind_is_known"),
        ),
        sa.ForeignKeyConstraint(
            ["file_id"],
            ["file.id"],
            name=op.f("fk_evidence_block_file_id_file"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["library.id"],
            name=op.f("fk_evidence_block_library_id_library"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["file_revision.id"],
            name=op.f("fk_evidence_block_revision_id_file_revision"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_block")),
        sa.UniqueConstraint(
            "revision_id", "block_kind", "block_key", name="unique_block_membership"
        ),
        comment="Blocking keys for candidate generation. Keeps matching sub-quadratic.",
    )
    op.create_index(
        "ix_evidence_block_lookup",
        "evidence_block",
        ["library_id", "block_kind", "block_key"],
        unique=False,
    )
    op.create_table(
        "file_evidence",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("library_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("analysis_run_id", sa.Uuid(), nullable=True),
        sa.Column("mechanism", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("comparison_domain", sa.String(length=64), nullable=False),
        sa.Column("algorithm", sa.String(length=64), nullable=False),
        sa.Column("algorithm_version", sa.String(length=32), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "detail",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "(status = 'ok') = (value IS NOT NULL)",
            name=op.f("ck_file_evidence_value_present_only_when_ok"),
        ),
        sa.CheckConstraint(
            "mechanism IN ('decoded', 'fingerprint', 'payload', 'text')",
            name=op.f("ck_file_evidence_mechanism_is_known"),
        ),
        sa.CheckConstraint(
            "status IN ('failed', 'ok', 'unavailable', 'unsupported')",
            name=op.f("ck_file_evidence_status_is_known"),
        ),
        sa.ForeignKeyConstraint(
            ["analysis_run_id"],
            ["analysis_run.id"],
            name=op.f("fk_file_evidence_analysis_run_id_analysis_run"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["file_id"], ["file.id"], name=op.f("fk_file_evidence_file_id_file"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["library.id"],
            name=op.f("fk_file_evidence_library_id_library"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["file_revision.id"],
            name=op.f("fk_file_evidence_revision_id_file_revision"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_file_evidence")),
        sa.UniqueConstraint("revision_id", "mechanism", name="unique_current_evidence"),
        comment="Derived duplicate-analysis evidence, one current row per mechanism.",
    )
    op.create_index("ix_file_evidence_file", "file_evidence", ["file_id"], unique=False)
    op.create_index(
        "ix_file_evidence_library_mechanism",
        "file_evidence",
        ["library_id", "mechanism", "status"],
        unique=False,
    )
    op.create_index(
        "ix_file_evidence_value",
        "file_evidence",
        ["mechanism", "comparison_domain", "value"],
        unique=False,
        postgresql_where=sa.text("status = 'ok'"),
    )
    op.create_table(
        "inheritance_suggestion",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("library_id", sa.Uuid(), nullable=False),
        sa.Column("group_key", sa.String(length=256), nullable=False),
        sa.Column("target_file_id", sa.Uuid(), nullable=False),
        sa.Column("target_revision_id", sa.Uuid(), nullable=False),
        sa.Column("source_file_id", sa.Uuid(), nullable=False),
        sa.Column("source_revision_id", sa.Uuid(), nullable=False),
        sa.Column("field", sa.String(length=32), nullable=False),
        sa.Column("proposed_value", sa.Text(), nullable=True),
        sa.Column("proposed_asset_sha256", sa.String(length=64), nullable=True),
        sa.Column("conflict", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "conflicting_values",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column(
            "intent", sa.String(length=16), server_default=sa.text("'proposed'"), nullable=False
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("analysis_run_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "intent IN ('accepted', 'declined', 'proposed')",
            name=op.f("ck_inheritance_suggestion_intent_is_known"),
        ),
        sa.CheckConstraint(
            "target_revision_id <> source_revision_id",
            name=op.f("ck_inheritance_suggestion_source_differs_from_target"),
        ),
        sa.ForeignKeyConstraint(
            ["analysis_run_id"],
            ["analysis_run.id"],
            name=op.f("fk_inheritance_suggestion_analysis_run_id_analysis_run"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["library.id"],
            name=op.f("fk_inheritance_suggestion_library_id_library"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["proposed_asset_sha256"],
            ["asset.sha256"],
            name=op.f("fk_inheritance_suggestion_proposed_asset_sha256_asset"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_file_id"],
            ["file.id"],
            name=op.f("fk_inheritance_suggestion_source_file_id_file"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_revision_id"],
            ["file_revision.id"],
            name=op.f("fk_inheritance_suggestion_source_revision_id_file_revision"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["target_file_id"],
            ["file.id"],
            name=op.f("fk_inheritance_suggestion_target_file_id_file"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["target_revision_id"],
            ["file_revision.id"],
            name=op.f("fk_inheritance_suggestion_target_revision_id_file_revision"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inheritance_suggestion")),
        sa.UniqueConstraint(
            "group_key",
            "target_revision_id",
            "source_revision_id",
            "field",
            name="unique_suggestion",
        ),
        comment="Suggested metadata or artwork transfer. Intent only; no write.",
    )
    op.create_index(
        "ix_inheritance_library", "inheritance_suggestion", ["library_id", "intent"], unique=False
    )
    op.create_index(
        "ix_inheritance_target",
        "inheritance_suggestion",
        ["target_file_id", "intent"],
        unique=False,
    )
    op.create_table(
        "pair_decision",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("library_id", sa.Uuid(), nullable=False),
        sa.Column("revision_a_id", sa.Uuid(), nullable=False),
        sa.Column("revision_b_id", sa.Uuid(), nullable=False),
        sa.Column("file_a_id", sa.Uuid(), nullable=False),
        sa.Column("file_b_id", sa.Uuid(), nullable=False),
        sa.Column("verdict", sa.String(length=16), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoke_reason", sa.String(length=128), nullable=True),
        sa.CheckConstraint(
            "verdict IN ('distinct', 'equivalent')", name=op.f("ck_pair_decision_verdict_is_known")
        ),
        sa.CheckConstraint(
            "revision_a_id < revision_b_id",
            name=op.f("ck_pair_decision_pair_is_canonically_ordered"),
        ),
        sa.ForeignKeyConstraint(
            ["file_a_id"],
            ["file.id"],
            name=op.f("fk_pair_decision_file_a_id_file"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["file_b_id"],
            ["file.id"],
            name=op.f("fk_pair_decision_file_b_id_file"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["library.id"],
            name=op.f("fk_pair_decision_library_id_library"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revision_a_id"],
            ["file_revision.id"],
            name=op.f("fk_pair_decision_revision_a_id_file_revision"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revision_b_id"],
            ["file_revision.id"],
            name=op.f("fk_pair_decision_revision_b_id_file_revision"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pair_decision")),
        comment="Durable pair-level judgement. A rejection is not re-asked.",
    )
    op.create_index(
        "ix_pair_decision_library",
        "pair_decision",
        ["library_id", "verdict", "revoked_at"],
        unique=False,
    )
    op.create_index(
        "uq_pair_decision_active",
        "pair_decision",
        ["revision_a_id", "revision_b_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_table(
        "review_decision",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("library_id", sa.Uuid(), nullable=False),
        sa.Column("group_key", sa.String(length=256), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("disposition", sa.String(length=16), nullable=False),
        sa.Column(
            "source", sa.String(length=24), server_default=sa.text("'owner'"), nullable=False
        ),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoke_reason", sa.String(length=128), nullable=True),
        sa.CheckConstraint(
            "disposition IN ('keeper', 'retain', 'unwanted')",
            name=op.f("ck_review_decision_disposition_is_known"),
        ),
        sa.ForeignKeyConstraint(
            ["file_id"],
            ["file.id"],
            name=op.f("fk_review_decision_file_id_file"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["library.id"],
            name=op.f("fk_review_decision_library_id_library"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["file_revision.id"],
            name=op.f("fk_review_decision_revision_id_file_revision"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_decision")),
        comment="Durable review intent. Never deleted; revoked with a timestamp.",
    )
    op.create_index(
        "ix_review_decision_file", "review_decision", ["file_id", "revoked_at"], unique=False
    )
    op.create_index(
        "ix_review_decision_library",
        "review_decision",
        ["library_id", "disposition", "revoked_at"],
        unique=False,
    )
    op.create_index(
        "uq_review_decision_active",
        "review_decision",
        ["group_key", "file_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_review_decision_active",
        table_name="review_decision",
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.drop_index("ix_review_decision_library", table_name="review_decision")
    op.drop_index("ix_review_decision_file", table_name="review_decision")
    op.drop_table("review_decision")
    op.drop_index(
        "uq_pair_decision_active",
        table_name="pair_decision",
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.drop_index("ix_pair_decision_library", table_name="pair_decision")
    op.drop_table("pair_decision")
    op.drop_index("ix_inheritance_target", table_name="inheritance_suggestion")
    op.drop_index("ix_inheritance_library", table_name="inheritance_suggestion")
    op.drop_table("inheritance_suggestion")
    op.drop_index(
        "ix_file_evidence_value",
        table_name="file_evidence",
        postgresql_where=sa.text("status = 'ok'"),
    )
    op.drop_index("ix_file_evidence_library_mechanism", table_name="file_evidence")
    op.drop_index("ix_file_evidence_file", table_name="file_evidence")
    op.drop_table("file_evidence")
    op.drop_index("ix_evidence_block_lookup", table_name="evidence_block")
    op.drop_table("evidence_block")
    op.drop_index("ix_duplicate_group_member_file", table_name="duplicate_group_member")
    op.drop_table("duplicate_group_member")
    op.drop_index("ix_duplicate_edge_library_class", table_name="duplicate_edge")
    op.drop_index("ix_duplicate_edge_file_b", table_name="duplicate_edge")
    op.drop_index("ix_duplicate_edge_file_a", table_name="duplicate_edge")
    op.drop_table("duplicate_edge")
    op.drop_index("ix_keeper_recommendation_outcome", table_name="keeper_recommendation")
    op.drop_table("keeper_recommendation")
    op.drop_index("ix_duplicate_group_relation", table_name="duplicate_group")
    op.drop_table("duplicate_group")
    op.drop_index(
        "uq_library_operation_active",
        table_name="library_operation",
        postgresql_where=sa.text("released_at IS NULL"),
    )
    op.drop_index("ix_library_operation_job", table_name="library_operation")
    op.drop_table("library_operation")
    op.drop_index("ix_analysis_run_library_started", table_name="analysis_run")
    op.drop_table("analysis_run")
