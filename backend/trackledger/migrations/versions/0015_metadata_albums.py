"""Albums for accepted matches (release 0.5.2)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0015"
down_revision = "0014"

#: The proposals a chosen release makes.
_OF_A_RELEASE = "facet = 'release' AND evidence_class = 'metadata_match'"


def _kinds(known: str) -> None:
    op.drop_constraint(
        op.f("ck_metadata_decision_kind_is_known"), "metadata_decision", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_metadata_decision_kind_is_known"), "metadata_decision", f"kind IN ({known})"
    )


def upgrade() -> None:
    op.create_table(
        "metadata_album",
        sa.Column(
            "file_id", sa.Uuid, sa.ForeignKey("file.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "library_id",
            sa.Uuid,
            sa.ForeignKey("library.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("recording_id", sa.Uuid, nullable=False),
        sa.Column(
            "revision_id",
            sa.Uuid,
            sa.ForeignKey("file_revision.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("observed", JSONB, nullable=False),
        sa.Column("rules_version", sa.Integer, nullable=False),
        sa.Column("release", JSONB, nullable=True),
        sa.Column("alternatives", JSONB, nullable=False),
        sa.Column("release_count", sa.Integer, nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "judged_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('clear', 'review', 'unresolved')",
            name=op.f("ck_metadata_album_status_is_known"),
        ),
        sa.CheckConstraint(
            "status <> 'clear' OR release IS NOT NULL",
            name=op.f("ck_metadata_album_clear_has_release"),
        ),
    )
    op.create_index("ix_metadata_album_library_id", "metadata_album", ["library_id", "status"])
    op.create_index("ix_metadata_album_revision_id", "metadata_album", ["revision_id"])

    op.add_column("metadata_decision", sa.Column("release_id", sa.Uuid, nullable=True))
    _kinds("'album', 'field', 'match', 'reject'")
    op.create_check_constraint(
        op.f("ck_metadata_decision_album_names_one"),
        "metadata_decision",
        "kind <> 'album' OR recording_id IS NOT NULL",
    )
    op.add_column(
        "metadata_accept_preview",
        sa.Column("kind", sa.String(8), nullable=False, server_default=sa.text("'match'")),
    )
    op.create_check_constraint(
        op.f("ck_metadata_accept_preview_kind_is_known"),
        "metadata_accept_preview",
        "kind IN ('album', 'match')",
    )
    op.add_column("metadata_accept_preview_item", sa.Column("release_id", sa.Uuid, nullable=True))
    op.add_column("provider_cache", sa.Column("releases", JSONB, nullable=True))
    op.add_column("provider_cache", sa.Column("release_count", sa.Integer, nullable=True))


def downgrade() -> None:
    # A batch holding one of these cannot stay: its manifest would no longer match.
    op.execute(
        "DELETE FROM batch WHERE id IN (SELECT batch_id FROM batch_action JOIN action "  # noqa: S608
        f"ON action.id = batch_action.action_id WHERE {_OF_A_RELEASE})"
    )
    op.execute(f"DELETE FROM action WHERE {_OF_A_RELEASE}")  # noqa: S608
    op.execute("DELETE FROM metadata_decision WHERE kind = 'album'")
    op.execute("DELETE FROM metadata_accept_preview WHERE kind = 'album'")
    # Deferred key checks from the deletes would otherwise block altering the table.
    op.execute("SET CONSTRAINTS ALL IMMEDIATE")

    op.drop_column("provider_cache", "release_count")
    op.drop_column("provider_cache", "releases")
    op.drop_column("metadata_accept_preview_item", "release_id")
    op.drop_constraint(
        op.f("ck_metadata_accept_preview_kind_is_known"), "metadata_accept_preview", type_="check"
    )
    op.drop_column("metadata_accept_preview", "kind")
    op.drop_constraint(
        op.f("ck_metadata_decision_album_names_one"), "metadata_decision", type_="check"
    )
    _kinds("'field', 'match', 'reject'")
    op.drop_column("metadata_decision", "release_id")
    op.drop_table("metadata_album")
