"""Link legacy scan and analysis results to an unambiguous queue execution."""

from alembic import op

revision = "0006a"
down_revision = "0006"


def upgrade() -> None:
    for table, kind in (("scan_run", "library_scan"), ("analysis_run", "duplicate_analysis")):
        # Standalone runs have no queue row. Retain them when attribution is ambiguous.
        op.execute(f"""
            WITH matches AS (
                SELECT r.id, (array_agg(j.id))[1] AS job_id
                FROM {table} r JOIN job j ON j.kind='{kind}'
                    AND j.payload->>'library_id'=r.library_id::text
                    AND j.started_at <= r.started_at AND j.finished_at >= r.finished_at
                WHERE r.job_id IS NULL
                GROUP BY r.id HAVING count(*)=1
            )
            UPDATE {table} r SET job_id=m.job_id FROM matches m WHERE r.id=m.id
        """)  # noqa: S608


def downgrade() -> None:
    # Older versions support these foreign keys. Preserve the established links.
    pass
