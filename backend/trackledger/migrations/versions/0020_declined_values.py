"""Lasting declines (release 0.5.7).

Values declined before the upgrade are copied into the new log, and then cover
every copy of the same audio. Suggestions are left as they are, so no proposal or
approval changes. Downgrading drops the log; the old answers are still on the
suggestions.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0020"
down_revision = "0019"

# A decline followed by a later Accept of the same value for either file is not copied.
_CARRY_OVER = """
WITH audio AS (
  SELECT revision_id, mechanism || ':' || comparison_domain || ':' || value AS key
  FROM file_evidence WHERE status = 'ok' AND mechanism IN ('payload', 'decoded')
  UNION ALL
  SELECT id, 'bytes:sha256:' || sha256 FROM file_revision WHERE parse_status <> 'unreadable'
), old AS (
  SELECT library_id, field, coalesce(proposed_asset_sha256, btrim(proposed_value)) AS value,
         target_file_id, source_file_id, target_revision_id, source_revision_id,
         max(coalesce(decided_at, created_at)) AS decided_at
  FROM inheritance_suggestion
  WHERE intent = 'declined' AND coalesce(proposed_asset_sha256, btrim(proposed_value)) <> ''
  GROUP BY 1, 2, 3, 4, 5, 6, 7
)
INSERT INTO declined_value
  (id, library_id, field, value, audio, target_file_id, source_file_id, decided_at)
SELECT gen_random_uuid(), o.library_id, o.field, o.value, array_agg(DISTINCT a.key),
       o.target_file_id, o.source_file_id, o.decided_at
FROM old o JOIN audio a ON a.revision_id IN (o.target_revision_id, o.source_revision_id)
WHERE NOT EXISTS (
  SELECT 1 FROM inheritance_suggestion y
  WHERE y.intent = 'accepted' AND y.library_id = o.library_id AND y.field = o.field
    AND coalesce(y.proposed_asset_sha256, btrim(y.proposed_value)) = o.value
    AND y.decided_at > o.decided_at
    AND (y.target_file_id IN (o.target_file_id, o.source_file_id)
         OR y.source_file_id IN (o.target_file_id, o.source_file_id)))
GROUP BY o.library_id, o.field, o.value, o.target_file_id, o.source_file_id,
         o.target_revision_id, o.source_revision_id, o.decided_at
"""


def _key(name: str, target: str, *, ondelete: str, nullable: bool) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid, sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "declined_value",
        sa.Column("id", sa.Uuid, primary_key=True),
        _key("library_id", "library.id", ondelete="CASCADE", nullable=False),
        sa.Column("field", sa.String(32), nullable=False),
        sa.Column("value", sa.Text, nullable=False),
        sa.Column("audio", postgresql.ARRAY(sa.Text), nullable=False),
        _key("target_file_id", "file.id", ondelete="SET NULL", nullable=True),
        _key("source_file_id", "file.id", ondelete="SET NULL", nullable=True),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoke_reason", sa.String(16), nullable=True),
        sa.CheckConstraint("btrim(value) <> ''", name=op.f("ck_declined_value_value_is_not_blank")),
        sa.CheckConstraint(
            "cardinality(audio) > 0", name=op.f("ck_declined_value_audio_is_not_empty")
        ),
        sa.CheckConstraint(
            "(revoked_at IS NULL) = (revoke_reason IS NULL)",
            name=op.f("ck_declined_value_revocation_has_reason"),
        ),
        sa.CheckConstraint(
            "revoke_reason IN ('accepted', 'owner_revoked')",
            name=op.f("ck_declined_value_revoke_reason_is_known"),
        ),
        comment="Values declined for a track's audio. Never deleted; revoked.",
    )
    op.create_index(
        "ix_declined_value_active",
        "declined_value",
        ["library_id"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.execute(_CARRY_OVER)


def downgrade() -> None:
    op.drop_table("declined_value")
