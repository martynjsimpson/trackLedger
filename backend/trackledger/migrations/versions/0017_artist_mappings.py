"""One chosen name for each artist (release 0.5.4)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0017"
down_revision = "0016"

_CLASSES = (
    "'bytes', 'decoded', 'owner_confirmed', 'payload', 'rule_accepted', "
    "'metadata_match', 'owner_typed', 'credit_format'"
)


def _evidence_classes(classes: str) -> None:
    name = op.f("ck_action_evidence_class_is_known")
    op.drop_constraint(name, "action", type_="check")
    op.create_check_constraint(name, "action", f"evidence_class IN ({classes})")


def _key(name: str, target: str) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid, sa.ForeignKey(target, ondelete="CASCADE"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "track_artist",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        _key("library_id", "library.id"),
        _key("run_id", "simulation_run.id"),
        _key("file_id", "file.id"),
        _key("revision_id", "file_revision.id"),
        sa.Column("field", sa.String(16), nullable=False),
        sa.Column("written", sa.Text, nullable=True),
        sa.Column("provider", sa.String(32), nullable=True),
        sa.Column("artist_id", sa.Uuid, nullable=True),
        sa.Column("credited", sa.Text, nullable=True),
        sa.Column("provider_name", sa.Text, nullable=True),
        sa.Column("disambiguation", sa.Text, nullable=True),
        sa.Column("recording_id", sa.Uuid, nullable=True),
        sa.CheckConstraint(
            "field IN ('album_artist', 'artist', 'title')",
            name=op.f("ck_track_artist_field_is_known"),
        ),
    )
    op.create_index(
        "ix_track_artist_artist", "track_artist", ["library_id", "provider", "artist_id"]
    )
    op.create_index("ix_track_artist_written", "track_artist", ["library_id", "written"])
    for column in ("run_id", "file_id", "revision_id"):
        op.create_index(f"ix_track_artist_{column}", "track_artist", [column])

    op.create_table(
        "artist_mapping",
        sa.Column("id", sa.Uuid, primary_key=True),
        _key("library_id", "library.id"),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("artist_id", sa.Uuid, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("change", postgresql.JSONB, nullable=False),
        sa.Column("keep", postgresql.JSONB, nullable=False),
        sa.Column("unmatched", postgresql.JSONB, nullable=False),
        sa.Column("snapshot", postgresql.JSONB, nullable=False),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoke_reason", sa.String(16), nullable=True),
        sa.CheckConstraint("btrim(name) <> ''", name=op.f("ck_artist_mapping_name_is_not_blank")),
        sa.CheckConstraint(
            "(revoked_at IS NULL) = (revoke_reason IS NULL)",
            name=op.f("ck_artist_mapping_revocation_has_reason"),
        ),
        sa.CheckConstraint(
            "revoke_reason IS NULL OR revoke_reason IN ('owner_revoked', 'replaced')",
            name=op.f("ck_artist_mapping_revoke_reason_is_known"),
        ),
    )
    op.create_index(
        "uq_artist_mapping_active",
        "artist_mapping",
        ["library_id", "provider", "artist_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_index(
        "ix_artist_mapping_artist", "artist_mapping", ["library_id", "provider", "artist_id"]
    )
    _evidence_classes(f"{_CLASSES}, 'artist_mapping'")


def downgrade() -> None:
    op.drop_table("track_artist")
    op.drop_table("artist_mapping")
    # A batch holding one of these cannot stay: its manifest would no longer match.
    op.execute(
        "DELETE FROM batch WHERE id IN (SELECT batch_id FROM batch_action JOIN action "
        "ON action.id = batch_action.action_id WHERE action.evidence_class = 'artist_mapping')"
    )
    op.execute("DELETE FROM action WHERE evidence_class = 'artist_mapping'")
    # Deferred key checks from the deletes would otherwise block altering the table.
    op.execute("SET CONSTRAINTS ALL IMMEDIATE")
    _evidence_classes(_CLASSES)
