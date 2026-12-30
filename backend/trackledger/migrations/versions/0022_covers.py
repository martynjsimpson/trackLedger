"""Covers for a chosen release (release 0.6.0).

Upgrading changes no data and ends no approval. Downgrading deletes every answer
about a cover, its proposals, and any batch that holds one. Image files stay in
the assets folder.
"""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"

_DECISION_KEY = "fk_batch_action_decision_id_action_decision"
#: A cover's proposals, as opposed to those that offer a copy's picture.
_COVER_ACTIONS = "SELECT id FROM action WHERE type = 'set_artwork' AND NOT evidence ? 'group_keys'"


def _kinds(table: str, kinds: list[str]) -> None:
    name = op.f(f"ck_{table}_kind_is_known")
    op.drop_constraint(name, table, type_="check")
    listed = ", ".join(f"'{kind}'" for kind in kinds)
    op.create_check_constraint(name, table, f"kind IN ({listed})")


def _asset() -> sa.Column[object]:
    return sa.Column(
        "asset_sha256", sa.String(64), sa.ForeignKey("asset.sha256", ondelete="RESTRICT")
    )


def upgrade() -> None:
    op.create_table(
        "release_cover",
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("release_id", sa.Uuid, primary_key=True),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(32)),
        _asset(),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "outcome IN ('failed', 'found', 'not_found')",
            name=op.f("ck_release_cover_outcome_is_known"),
        ),
        sa.CheckConstraint(
            "(outcome = 'found') = (asset_sha256 IS NOT NULL)",
            name=op.f("ck_release_cover_found_has_image"),
        ),
        sa.CheckConstraint(
            "(outcome = 'failed') = (reason IS NOT NULL)",
            name=op.f("ck_release_cover_failed_has_reason"),
        ),
        sa.CheckConstraint(
            "(outcome = 'not_found') = (expires_at IS NOT NULL)",
            name=op.f("ck_release_cover_not_found_expires"),
        ),
        comment="The front cover a provider gave for one release, or why there is none.",
    )
    op.create_index("ix_release_cover_asset_sha256", "release_cover", ["asset_sha256"])
    op.add_column("metadata_decision", _asset())
    op.create_index(
        "ix_metadata_decision_asset_sha256",
        "metadata_decision",
        ["asset_sha256"],
        postgresql_where=sa.text("asset_sha256 IS NOT NULL"),
    )
    _kinds("metadata_decision", ["album", "cover", "field", "match", "reject"])
    op.create_check_constraint(
        op.f("ck_metadata_decision_cover_is_one_thing"),
        "metadata_decision",
        "CASE WHEN kind = 'cover' THEN value IS NULL "
        "AND (asset_sha256 IS NULL) = (release_id IS NULL) "
        "AND (asset_sha256 IS NULL) = (recording_id IS NULL) "
        "AND NOT (locked AND asset_sha256 IS NOT NULL) "
        "ELSE asset_sha256 IS NULL END",
    )
    _kinds("metadata_accept_preview", ["album", "cover", "match"])


def downgrade() -> None:
    # The release before reads any other question as a recording lookup, so a
    # queued or retried cover job would send artists and titles to MusicBrainz.
    cover_jobs = "job WHERE kind = 'metadata_lookup' AND payload->>'question' = 'cover'"
    op.execute(
        "DELETE FROM metadata_lookup_item WHERE run_id::text IN "  # noqa: S608
        f"(SELECT payload->>'run_id' FROM {cover_jobs})"
    )
    op.execute(f"DELETE FROM {cover_jobs}")  # noqa: S608
    # As in 0021: deleting decisions one by one against this key takes minutes.
    op.drop_constraint(op.f(_DECISION_KEY), "batch_action", type_="foreignkey")
    op.execute(
        "DELETE FROM batch WHERE id IN "  # noqa: S608
        f"(SELECT batch_id FROM batch_action WHERE action_id IN ({_COVER_ACTIONS}))"
    )
    op.execute(f"DELETE FROM action WHERE id IN ({_COVER_ACTIONS})")  # noqa: S608
    op.execute("DELETE FROM metadata_accept_preview WHERE kind = 'cover'")
    op.execute("DELETE FROM metadata_decision WHERE kind = 'cover'")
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
    op.drop_constraint(
        op.f("ck_metadata_decision_cover_is_one_thing"), "metadata_decision", type_="check"
    )
    _kinds("metadata_decision", ["album", "field", "match", "reject"])
    _kinds("metadata_accept_preview", ["album", "match"])
    op.drop_column("metadata_decision", "asset_sha256")
    op.drop_table("release_cover")
