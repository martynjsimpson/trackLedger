"""Signs of poor audio (release 0.6.2).

Upgrading only lets the new readings be stored. Downgrading deletes them, and any
waiting run that would make them.
"""

from alembic import op

revision = "0024"
down_revision = "0023"
_NAME = "ck_audio_analysis_measure_is_known"
_BEFORE = ["key", "tempo"]
_ADDED = ["bandwidth", "clipping", "transcode"]


def _measures(values: list[str]) -> None:
    op.drop_constraint(op.f(_NAME), "audio_analysis", type_="check")
    op.create_check_constraint(
        op.f(_NAME),
        "audio_analysis",
        "measure IN (" + ", ".join(f"'{v}'" for v in sorted(values)) + ")",
    )


def upgrade() -> None:
    _measures(_BEFORE + _ADDED)


def downgrade() -> None:
    op.execute("DELETE FROM audio_analysis WHERE measure IN ('bandwidth', 'clipping', 'transcode')")
    # An older worker would take one of these for a run of tempo and key.
    op.execute(
        "DELETE FROM job WHERE kind = 'audio_measurement' AND state IN ('queued', 'running') "
        "AND payload->>'what' IN ('quality', 'all')"
    )
    _measures(_BEFORE)
