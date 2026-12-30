"""Database models for release 0.1.

Four tables, and deliberately nothing resembling the catalogue schema — that
belongs to release 0.2 (``PRD.md`` §8). These exist to prove the stack works:

======================= ========================================================
``deployment_marker``   Installation identity. Proves persistence survived.
``worker_heartbeat``    Which workers are alive, and what their probes found.
``job``                 The durable queue (``TECHNICAL_ARCHITECTURE.md`` §5).
``job_event``           Append-only job lifecycle, so the UI shows real history.
======================= ========================================================

**Text columns with CHECK constraints rather than native PostgreSQL enums.**
This applies to job state and pool. A native enum is marginally stricter but
``ALTER TYPE`` is awkward inside a migration, whereas these columns need to grow:
release 0.7 adds an ``execution`` pool and the ``pause_requested``/``paused``
states that interrupting an execution batch safely requires. See
[ADR-0007](../../../docs/adr/0007-library-access-mode-detection.md). Values are
validated in Python by a ``StrEnum`` and in the database by a ``CHECK``, so the
constraint is real either way.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Final
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from trackledger.persistence.base import Base, JsonDict, utcnow_column

__all__ = [
    "DeploymentMarker",
    "Job",
    "JobEvent",
    "JobEventKind",
    "JobKind",
    "JobState",
    "WorkerHeartbeat",
]


class JobState(StrEnum):
    """Job lifecycle states implemented in release 0.1.

    ``TECHNICAL_ARCHITECTURE.md`` §5 also specifies ``pause_requested`` and
    ``paused``. They are deliberately absent: nothing in 0.1 can usefully pause,
    and an untested state in a CHECK constraint is a liability rather than
    foresight. Adding them is a one-line migration when execution needs them.
    """

    QUEUED = "queued"
    RUNNING = "running"
    CANCEL_REQUESTED = "cancel_requested"
    CANCELLED = "cancelled"
    SUCCEEDED = "succeeded"
    FAILED = "failed"

    @classmethod
    def terminal(cls) -> frozenset[JobState]:
        """States from which a job will not transition again."""
        return frozenset({cls.CANCELLED, cls.SUCCEEDED, cls.FAILED})

    @classmethod
    def claimable(cls) -> frozenset[JobState]:
        """States from which a worker may claim a job."""
        return frozenset({cls.QUEUED})


class JobKind(StrEnum):
    """Job handlers implemented so far."""

    #: Release 0.1. Sleeps in checkpointed steps; touches nothing. Retained
    #: because it is the quickest way to prove a deployment's whole chain works.
    SYNTHETIC_NOOP = "synthetic_noop"

    #: Release 0.2. Walks the library read-only and records what is there.
    LIBRARY_SCAN = "library_scan"

    #: Release 0.3. Derives duplicate evidence from catalogued revisions,
    #: groups the equality relations, compares candidate pairs and recommends
    #: keepers. Owner-initiated only, like the scan, and separate from it: a
    #: scan records what exists, and this interprets it.
    DUPLICATE_ANALYSIS = "duplicate_analysis"
    PEAK_ENVELOPE = "peak_envelope"

    #: Release 0.4. Turns evidence and decisions into proposals.
    POLICY_SIMULATION = "policy_simulation"

    #: Release 0.5. Asks a metadata provider about chosen files.
    METADATA_LOOKUP = "metadata_lookup"

    #: Release 0.5.8. Writes move proposals from a stored path preview.
    MOVE_PLANNING = "move_planning"

    #: Release 0.6.1. Measures tempo and key from the audio (ADR-0105).
    AUDIO_MEASUREMENT = "audio_measurement"


class JobEventKind(StrEnum):
    """Lifecycle events recorded against a job."""

    ENQUEUED = "enqueued"
    CLAIMED = "claimed"
    PROGRESS = "progress"
    LEASE_RENEWED = "lease_renewed"
    LEASE_EXPIRED = "lease_expired"
    RETRY_SCHEDULED = "retry_scheduled"
    CANCEL_REQUESTED = "cancel_requested"
    CANCELLED = "cancelled"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


#: Worker pools in release 0.1. Both are placeholders running the synthetic
#: handler. ``execution`` is absent because release 0.1 implements no execution;
#: the column is text with a CHECK so adding it later is a one-line migration.
WORKER_POOLS: Final = ("analysis", "metadata", "media")


def _enum_check(column: str, values: tuple[str, ...] | list[str], name: str) -> CheckConstraint:
    """Build a CHECK constraint restricting ``column`` to ``values``."""
    rendered = ", ".join(f"'{value}'" for value in sorted(values))
    return CheckConstraint(f"{column} IN ({rendered})", name=name)


class DeploymentMarker(Base):
    """Installation identity, written once and never updated.

    This is the persistence proof required by ``PRD.md`` §8.1: store a marker and
    verify it survives container restart and stack removal and recreation.

    A single row, enforced by :attr:`singleton`. Its ``id`` and ``created_at``
    outlive every container, so if the status page shows the same values after a
    stack is destroyed and recreated against the same host paths, the data
    genuinely persisted. If they change, the volume was lost — which is precisely
    the failure this table exists to make visible, and which a passing health
    check would otherwise hide.
    """

    __tablename__ = "deployment_marker"
    __table_args__ = (
        CheckConstraint("singleton = 1", name="singleton_is_one"),
        {"comment": "Installation identity; one row, immutable. Proves data persistence."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)

    #: Always 1, uniquely, so a second row cannot be inserted.
    singleton: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, unique=True, server_default=text("1")
    )

    created_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=utcnow_column(),
        comment="When this installation was first initialised. Never updated.",
    )
    created_by_version: Mapped[str] = mapped_column(
        String(32), nullable=False, comment="Application version that initialised the installation."
    )
    created_by_build_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class WorkerHeartbeat(Base):
    """Liveness and probe results for one worker process.

    One row per worker process, keyed by an identifier the worker generates at
    startup. ``last_seen_at`` is written by the database clock rather than the
    worker's, because comparing freshness across containers against a client
    clock is meaningless if their clocks differ.

    :attr:`probes` carries results the API cannot obtain itself. The assets mount
    is the motivating case: the API holds it read-only by design, so it cannot
    demonstrate writability, and the worker that does hold it writable records
    the outcome here instead. See
    ``docs/adr/0022-the-worker-proves-the-assets-mount-writable.md``.
    """

    __tablename__ = "worker_heartbeat"
    __table_args__ = (
        _enum_check("pool", WORKER_POOLS, "pool_is_known"),
        Index("ix_worker_heartbeat_pool_last_seen_at", "pool", "last_seen_at"),
        {"comment": "One row per live worker process, with its latest probe results."},
    )

    #: Generated by the worker at startup. A fresh value per process, so a
    #: restarted worker does not inherit a stale row's history.
    worker_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)

    pool: Mapped[str] = mapped_column(String(32), nullable=False)
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    pid: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)

    started_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    last_seen_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=utcnow_column(),
        comment="Stamped by the database clock on every heartbeat.",
    )

    probes: Mapped[dict[str, Any] | None] = mapped_column(
        JsonDict,
        nullable=True,
        comment="Latest probe results, such as the assets-mount write probe.",
    )


class Job(Base):
    """A durable background job.

    Implements the queue described in ``TECHNICAL_ARCHITECTURE.md`` §5. The
    claim protocol lives in :mod:`trackledger.jobs` (work item W4); this is the
    shape it operates on.

    The fields that matter for correctness are :attr:`lease_token` and
    :attr:`lease_expires_at`. §5 requires that "completion requires matching
    lease token; stale workers cannot commit results" — so a worker whose lease
    expired while it was still running cannot commit a result over the top of the
    retry that replaced it.
    """

    __tablename__ = "job"
    __table_args__ = (
        _enum_check("state", [state.value for state in JobState], "state_is_known"),
        _enum_check("pool", WORKER_POOLS, "pool_is_known"),
        CheckConstraint("attempts >= 0", name="attempts_not_negative"),
        CheckConstraint("max_attempts >= 1", name="max_attempts_positive"),
        CheckConstraint(
            "progress_total IS NULL OR progress_total >= 0", name="progress_total_not_negative"
        ),
        CheckConstraint(
            "progress_current IS NULL OR progress_current >= 0",
            name="progress_current_not_negative",
        ),
        # A lease is meaningful only while a job runs, and a running job must
        # have one: the pair is how a stale worker is fenced off.
        CheckConstraint(
            "(lease_token IS NULL) = (lease_expires_at IS NULL)", name="lease_fields_consistent"
        ),
        # Claim query: the hot path. Partial so the index covers only claimable
        # rows rather than the whole table's history.
        Index(
            "ix_job_claimable",
            "pool",
            text("priority DESC"),
            "not_before",
            postgresql_where=text("state = 'queued'"),
        ),
        # Reaping expired leases.
        Index(
            "ix_job_expired_leases",
            "lease_expires_at",
            postgresql_where=text("state = 'running'"),
        ),
        Index("ix_job_state_created_at", "state", "created_at"),
        {"comment": "Durable job queue. Claimed with FOR UPDATE SKIP LOCKED."},
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)

    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    pool: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'queued'"))

    payload: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, server_default=text("'{}'::jsonb")
    )

    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("3"))

    #: Earliest time this job may be claimed. Carries exponential backoff with
    #: jitter between attempts (§5).
    not_before: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())

    #: Fencing token. A result is accepted only when the committing worker
    #: presents the token it was given at claim time.
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(nullable=True)
    claimed_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    progress_current: Mapped[int | None] = mapped_column(Integer, nullable=True)
    progress_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    progress_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)

    #: Sanitised failure summary. Never a raw exception with connection details;
    #: redaction is applied before anything is written here.
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: Deduplicates logically identical work (§5). Unique when present.
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)

    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    started_at: Mapped[datetime | None] = mapped_column(nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(nullable=True)

    events: Mapped[list[JobEvent]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobEvent.id"
    )


class JobEvent(Base):
    """One entry in a job's lifecycle history.

    Append-only: rows are inserted, never updated or deleted, so the UI can show
    what actually happened to a job rather than only its current state. Nothing
    in the codebase updates or deletes these rows; the constraint is a convention
    enforced by review, not by the database, because per-service database roles
    are deferred to release 0.2
    ([ADR-0004](../../../docs/adr/0004-single-database-role-in-0-1.md)).

    A monotonic ``BIGINT`` identity rather than a UUID, because the only access
    pattern is "this job's events in the order they happened", and a sequence
    gives that ordering for free.
    """

    __tablename__ = "job_event"
    __table_args__ = (
        _enum_check("event", [kind.value for kind in JobEventKind], "event_is_known"),
        Index("ix_job_event_job_id_id", "job_id", "id"),
        {"comment": "Append-only job lifecycle history. Never updated or deleted."},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    job_id: Mapped[UUID] = mapped_column(ForeignKey("job.id", ondelete="CASCADE"), nullable=False)
    event: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=utcnow_column())
    worker_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JsonDict, nullable=True)

    job: Mapped[Job] = relationship(back_populates="events")


class FilePeaks(Base):
    """Versioned display data for one physical revision (ADR-0023)."""

    __tablename__ = "file_peaks"
    __table_args__ = (
        CheckConstraint("status IN ('pending','ok','failed')", name="status"),
        CheckConstraint("(status='ok') = (peaks IS NOT NULL)", name="payload"),
        Index("ix_file_peaks_pending", "requested_at", postgresql_where=text("status='pending'")),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    library_id: Mapped[UUID] = mapped_column(ForeignKey("library.id", ondelete="CASCADE"))
    file_id: Mapped[UUID] = mapped_column(ForeignKey("file.id", ondelete="CASCADE"), index=True)
    revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("file_revision.id", ondelete="CASCADE"), unique=True
    )
    job_id: Mapped[UUID | None] = mapped_column(ForeignKey("job.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(Text)
    generation: Mapped[int] = mapped_column(server_default="1")
    algorithm: Mapped[str] = mapped_column(Text)
    algorithm_version: Mapped[str] = mapped_column(Text)
    config_hash: Mapped[str] = mapped_column(Text)
    peaks: Mapped[bytes | None]
    bucket_count: Mapped[int | None]
    sample_rate_hz: Mapped[int | None]
    source_channels: Mapped[int | None]
    sample_count: Mapped[int | None] = mapped_column(BigInteger)
    duration_ms: Mapped[int | None]
    analysed_seconds: Mapped[float | None]
    truncated: Mapped[bool] = mapped_column(server_default=text("false"))
    detail: Mapped[dict[str, Any]] = mapped_column(JsonDict, server_default=text("'{}'::jsonb"))
    requested_at: Mapped[datetime] = mapped_column(server_default=text("now()"))
    computed_at: Mapped[datetime | None]
    compute_ms: Mapped[int | None]
