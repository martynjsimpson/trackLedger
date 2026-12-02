"""Per-revision waveform cache and media worker pool (ADR-0023)."""

from alembic import op

revision = "0006"
down_revision = "0005"


def pools(values: str) -> None:
    for table in ("job", "worker_heartbeat"):
        name = op.f(f"ck_{table}_pool_is_known")
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"pool IN ({values})")


def upgrade() -> None:
    pools("'analysis','metadata','media'")
    op.execute("""CREATE TABLE file_peaks (
    id UUID NOT NULL,
    library_id UUID NOT NULL,
    file_id UUID NOT NULL,
    revision_id UUID NOT NULL,
    job_id UUID,
    status TEXT NOT NULL,
    generation INTEGER DEFAULT '1' NOT NULL,
    algorithm TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    peaks BYTEA,
    bucket_count INTEGER,
    sample_rate_hz INTEGER,
    source_channels INTEGER,
    sample_count BIGINT,
    duration_ms INTEGER,
    analysed_seconds DOUBLE PRECISION,
    truncated BOOLEAN DEFAULT false NOT NULL,
    detail JSONB DEFAULT '{}'::jsonb NOT NULL,
    requested_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    computed_at TIMESTAMP WITH TIME ZONE,
    compute_ms INTEGER,
    CONSTRAINT pk_file_peaks PRIMARY KEY (id),
    CONSTRAINT ck_file_peaks_status CHECK (status IN ('pending','ok','failed')),
    CONSTRAINT ck_file_peaks_payload CHECK ((status='ok') = (peaks IS NOT NULL)),
    CONSTRAINT fk_file_peaks_library_id_library FOREIGN KEY(library_id) REFERENCES library (id) ON DELETE CASCADE,
    CONSTRAINT fk_file_peaks_file_id_file FOREIGN KEY(file_id) REFERENCES file (id) ON DELETE CASCADE,
    CONSTRAINT uq_file_peaks_revision_id UNIQUE (revision_id),
    CONSTRAINT fk_file_peaks_revision_id_file_revision FOREIGN KEY(revision_id) REFERENCES file_revision (id) ON DELETE CASCADE,
    CONSTRAINT fk_file_peaks_job_id_job FOREIGN KEY(job_id) REFERENCES job (id) ON DELETE SET NULL
)""")
    op.execute("""CREATE INDEX ix_file_peaks_file_id ON file_peaks (file_id)""")
    op.execute(
        """CREATE INDEX ix_file_peaks_pending ON file_peaks (requested_at) WHERE status='pending'"""
    )


def downgrade() -> None:
    op.drop_table("file_peaks")
    op.execute("DELETE FROM job WHERE pool='media'")
    op.execute("DELETE FROM worker_heartbeat WHERE pool='media'")
    pools("'analysis','metadata'")
