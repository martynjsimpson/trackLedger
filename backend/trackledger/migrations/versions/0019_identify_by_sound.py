"""Identifying tracks by how they sound (release 0.5.6).

Upgrading changes no result, answer or approval: nothing has been asked by sound.
Downgrading drops the results that rest on a candidate found by sound, what rules
accepted for those tracks, and the searches by sound.
"""

import sqlalchemy as sa
from alembic import op


revision = "0019"
down_revision = "0018"

_SOURCE = ("metadata_candidate", "source_is_known")
_KIND = ("metadata_manual_search", "kind_is_known")
_HEARD = "SELECT file_id FROM metadata_candidate WHERE source = 'sound'"


def _check(table: str, name: str, condition: str) -> None:
    op.create_check_constraint(op.f(f"ck_{table}_{name}"), table, condition)


def _drop_check(table: str, name: str) -> None:
    op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")


def upgrade() -> None:
    _drop_check(*_SOURCE)
    _check(*_SOURCE, "source IN ('isrc', 'recording_id', 'search', 'sound')")
    op.add_column(
        "metadata_candidate",
        sa.Column("heard", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column("metadata_result", sa.Column("sound", sa.String(16), nullable=True))
    _check(
        "metadata_result",
        "sound_is_known",
        "sound IN ('heard', 'no_fingerprint', 'nothing', 'refused', 'unavailable', 'unusable')",
    )
    _drop_check(*_KIND)
    _check(*_KIND, "kind IN ('recording', 'sound', 'words')")
    op.add_column(
        "provider_throttle", sa.Column("refused_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("provider_throttle", sa.Column("refused_for", sa.String(32), nullable=True))


def downgrade() -> None:
    op.drop_column("provider_throttle", "refused_for")
    op.drop_column("provider_throttle", "refused_at")

    op.execute("DELETE FROM metadata_manual_search WHERE kind = 'sound'")
    _drop_check(*_KIND)
    _check(*_KIND, "kind IN ('recording', 'words')")

    # Candidates go with their result; a rule's answer does not.
    op.execute(f"DELETE FROM metadata_rule_answer WHERE file_id IN ({_HEARD})")  # noqa: S608
    op.execute(f"DELETE FROM metadata_result WHERE file_id IN ({_HEARD})")  # noqa: S608
    _drop_check("metadata_result", "sound_is_known")
    op.drop_column("metadata_result", "sound")
    op.drop_column("metadata_candidate", "heard")
    _drop_check(*_SOURCE)
    _check(*_SOURCE, "source IN ('isrc', 'recording_id', 'search')")
