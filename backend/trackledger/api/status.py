"""System status assembly.

Backs the "Coming Soon" page's connectivity report. Every indicator is computed
per request against the real system: there are no hard-coded states and no
simulated successes, which the assignment requires explicitly.

Two rules shape this module.

**Report, never raise.** A status endpoint that returns 500 when the database is
down has told the operator nothing except that it is broken too. Each probe
catches its own failure and reports it, so a degraded stack still produces a
page that says *which part* is degraded.

**No secrets, no host paths.** Responses carry the container-internal paths and
a redacted database URL only. Host paths are deployment configuration belonging
to the operator, and credentials belong nowhere near a response. `PRD.md` §8.1
requires diagnostics to expose non-sensitive detail only.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select

from trackledger.jobs.probes import LibraryAccessMode, probe_music_mount
from trackledger.logging import get_logger
from trackledger.persistence.engine import ping, server_version
from trackledger.persistence.markers import read_deployment_marker
from trackledger.persistence.models import WORKER_POOLS, WorkerHeartbeat
from trackledger.persistence.schema import MigrationState, migration_status

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import Session

    from trackledger.config import Settings

__all__ = ["CheckState", "SystemStatus", "assemble_status"]

_logger = get_logger(__name__)

#: The access mode release 0.1 requires of the music mount.
#:
#: Policy, deliberately separate from detection — see
#: ``docs/adr/0007-library-access-mode-detection.md``. A future release will
#: accept ``READ_WRITE`` as an opt-in for execution; 0.1 does not, because it has
#: no execution capability and a writable mount would be risk without benefit.
REQUIRED_MUSIC_ACCESS = LibraryAccessMode.READ_ONLY


class CheckState(StrEnum):
    """Outcome of one check.

    ``UNKNOWN`` is a first-class result, not a failure mode —
    ``PRD.md`` §4 invariant 5: "Unknown is a valid answer." It must never be
    rendered as a pass.
    """

    OK = "ok"
    DEGRADED = "degraded"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass
class Check:
    """One status indicator."""

    name: str
    state: CheckState
    summary: str
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "state": self.state.value,
            "summary": self.summary,
            "detail": self.detail,
        }


@dataclass
class SystemStatus:
    """The whole report."""

    state: CheckState
    version: str
    build_sha: str | None
    checks: list[Check]

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "version": self.version,
            "build_sha": self.build_sha,
            "checks": [check.as_dict() for check in self.checks],
        }

    def check(self, name: str) -> Check | None:
        return next((c for c in self.checks if c.name == name), None)


def _worst(states: list[CheckState]) -> CheckState:
    """Aggregate check states into one overall state.

    ``FAILED`` dominates, then ``DEGRADED``, then ``UNKNOWN``. Unknown is ranked
    above OK deliberately: a stack with an unmeasurable component is not a stack
    anyone should call healthy.
    """
    for candidate in (CheckState.FAILED, CheckState.DEGRADED, CheckState.UNKNOWN):
        if candidate in states:
            return candidate
    return CheckState.OK


def _check_database(engine: Engine, settings: Settings) -> Check:
    """Connectivity, server version and round-trip latency."""
    started = time.monotonic()
    connected = ping(engine)
    latency_ms = round((time.monotonic() - started) * 1000, 1)

    if not connected:
        return Check(
            name="database",
            state=CheckState.FAILED,
            summary="PostgreSQL is not reachable.",
            detail={"url": settings.safe_database_url, "latency_ms": None},
        )

    return Check(
        name="database",
        state=CheckState.OK,
        summary="PostgreSQL is reachable.",
        detail={
            "url": settings.safe_database_url,
            "server_version": server_version(engine),
            "latency_ms": latency_ms,
        },
    )


def _check_migrations(engine: Engine) -> Check:
    """Whether the schema is at the revision this build expects."""
    status = migration_status(engine)
    detail = {
        "state": status.state.value,
        "current_revision": status.current,
        "expected_revision": status.expected,
    }

    if status.is_ready:
        return Check(
            name="migrations",
            state=CheckState.OK,
            summary=f"Schema is at revision {status.current}.",
            detail=detail,
        )
    if status.state is MigrationState.UNKNOWN:
        return Check(
            name="migrations",
            state=CheckState.UNKNOWN,
            summary="Migration state could not be determined.",
            detail=detail,
        )
    if status.state is MigrationState.AHEAD:
        return Check(
            name="migrations",
            state=CheckState.FAILED,
            summary=(
                "The database is at a revision this build does not know about. "
                "Deploy the matching version, or restore the matching backup."
            ),
            detail=detail,
        )
    return Check(
        name="migrations",
        state=CheckState.FAILED,
        summary=f"Migrations are {status.state.value}; expected {status.expected}.",
        detail=detail,
    )


def _check_workers(session: Session, settings: Settings) -> Check:
    """Per-pool worker liveness, from heartbeat freshness.

    Staleness is computed with the database clock on both sides, so it does not
    depend on the API container's clock agreeing with the workers'.
    """
    age = func.extract("epoch", func.now() - WorkerHeartbeat.last_seen_at)
    rows = session.execute(
        select(
            WorkerHeartbeat.pool,
            WorkerHeartbeat.worker_id,
            WorkerHeartbeat.hostname,
            WorkerHeartbeat.version,
            age.label("age_seconds"),
            WorkerHeartbeat.probes,
        ).order_by(WorkerHeartbeat.pool, age)
    ).all()

    threshold = settings.worker_heartbeat_stale_seconds
    pools: dict[str, dict[str, Any]] = {}
    for pool in WORKER_POOLS:
        pools[pool] = {"present": False, "live": 0, "stale": 0, "youngest_age_seconds": None}

    for row in rows:
        entry = pools.setdefault(
            row.pool, {"present": False, "live": 0, "stale": 0, "youngest_age_seconds": None}
        )
        seconds = float(row.age_seconds)
        entry["present"] = True
        if seconds <= threshold:
            entry["live"] = int(entry["live"]) + 1
        else:
            entry["stale"] = int(entry["stale"]) + 1
        current = entry["youngest_age_seconds"]
        if current is None or seconds < float(current):
            entry["youngest_age_seconds"] = round(seconds, 1)

    missing = [pool for pool in WORKER_POOLS if pools[pool]["live"] == 0]
    detail: dict[str, Any] = {
        "pools": pools,
        "stale_after_seconds": threshold,
        "expected_pools": list(WORKER_POOLS),
    }

    if not missing:
        return Check(
            name="workers",
            state=CheckState.OK,
            summary="All worker pools are reporting heartbeats.",
            detail=detail,
        )
    return Check(
        name="workers",
        state=CheckState.FAILED,
        summary=f"No live worker in: {', '.join(missing)}.",
        detail=detail,
    )


def _check_music_mount(settings: Settings) -> Check:
    """Music mount accessibility and effective access mode.

    **Never writes to the music library**, in any configuration. The access mode
    is read from the kernel's own mount flags (ADR-0005), and reported as a
    detected mode rather than a pass/fail (ADR-0007). The release 0.1 policy is
    applied here, separately from the detection.
    """
    probe = probe_music_mount(settings.music_dir)
    detail = probe.as_dict()
    detail["required_access_mode"] = REQUIRED_MUSIC_ACCESS.value

    if not probe.exists:
        return Check(
            name="music_mount",
            state=CheckState.FAILED,
            summary="Music directory is not mounted inside the container.",
            detail=detail,
        )
    if not probe.readable:
        return Check(
            name="music_mount",
            state=CheckState.FAILED,
            summary="Music directory is mounted but not readable.",
            detail=detail,
        )

    if probe.access_mode is LibraryAccessMode.READ_ONLY:
        return Check(
            name="music_mount",
            state=CheckState.OK,
            summary="Music directory is readable and mounted read-only.",
            detail=detail,
        )
    if probe.access_mode is LibraryAccessMode.READ_WRITE:
        # Not a crash, but a safety problem: release 0.1 has no execution
        # capability, so a writable mount is risk with no corresponding benefit.
        return Check(
            name="music_mount",
            state=CheckState.FAILED,
            summary=(
                "Music directory is mounted READ-WRITE. Release 0.1 requires a "
                "read-only mount; change the volume to ':ro' and redeploy."
            ),
            detail=detail,
        )
    return Check(
        name="music_mount",
        state=CheckState.UNKNOWN,
        summary=(
            "Music directory is readable, but its access mode could not be "
            "determined from the kernel's mount flags."
        ),
        detail=detail,
    )


def _check_assets_storage(session: Session, settings: Settings) -> Check:
    """Persistent application storage.

    Readability is probed here; **writability is reported from the worker**. The
    API mounts assets read-only by design, so it cannot demonstrate writability
    for itself — see
    ``docs/adr/0022-the-worker-proves-the-assets-mount-writable.md``.
    The worker performs a
    write, fsync, read-back and delete, and records the outcome with its
    heartbeat.
    """
    import os

    path = settings.assets_dir
    detail: dict[str, Any] = {"path": str(path), "api_readable": False}
    try:
        detail["exists"] = path.exists()
        detail["api_readable"] = path.is_dir() and os.access(path, os.R_OK)
    except OSError as exc:
        detail["exists"] = False
        detail["error"] = f"{type(exc).__name__}: {exc.strerror or exc}"

    worker_probe = _latest_worker_assets_probe(session)
    detail["worker_probe"] = worker_probe

    if not detail.get("exists"):
        return Check(
            name="assets_storage",
            state=CheckState.FAILED,
            summary="Persistent application storage is not mounted.",
            detail=detail,
        )
    if worker_probe is None:
        return Check(
            name="assets_storage",
            state=CheckState.UNKNOWN,
            summary=(
                "Storage is readable by the API. Writability is unknown until a "
                "worker reports its probe."
            ),
            detail=detail,
        )
    if worker_probe.get("writable") is True:
        return Check(
            name="assets_storage",
            state=CheckState.OK,
            summary="Persistent application storage is readable and writable by workers.",
            detail=detail,
        )
    return Check(
        name="assets_storage",
        state=CheckState.FAILED,
        summary="Workers cannot write to persistent application storage.",
        detail=detail,
    )


def _latest_worker_assets_probe(session: Session) -> dict[str, Any] | None:
    """Most recent assets probe reported by any worker."""
    row = session.execute(
        select(WorkerHeartbeat.probes)
        .where(WorkerHeartbeat.probes.is_not(None), WorkerHeartbeat.pool != "media")
        .order_by(WorkerHeartbeat.last_seen_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if not isinstance(row, dict):
        return None
    assets = row.get("assets")
    return assets if isinstance(assets, dict) else None


def _check_installation(session: Session) -> Check:
    """Installation identity — the persistence proof.

    Unchanged values across container replacement and stack recreation are
    direct evidence the data survived (``PRD.md`` §8.1). If this identifier
    changes after a redeployment, the volume was lost.
    """
    marker = read_deployment_marker(session)
    if marker is None:
        return Check(
            name="installation",
            state=CheckState.UNKNOWN,
            summary="No installation marker yet; migrations may not have run.",
            detail={},
        )
    return Check(
        name="installation",
        state=CheckState.OK,
        summary="Installation marker found.",
        detail={
            "installation_id": str(marker.installation_id),
            "first_seen_at": marker.created_at.isoformat(),
            "created_by_version": marker.created_by_version,
            "age_seconds": round(marker.age_seconds, 1),
        },
    )


def assemble_status(settings: Settings, engine: Engine, session: Session | None) -> SystemStatus:
    """Run every probe and aggregate the result.

    ``session`` is ``None`` when the database is unreachable; the checks that
    need it then report accordingly rather than failing the whole response.
    """
    checks: list[Check] = [_check_database(engine, settings)]

    database_ok = checks[0].state is CheckState.OK
    if database_ok:
        checks.append(_check_migrations(engine))
    else:
        checks.append(
            Check(
                name="migrations",
                state=CheckState.UNKNOWN,
                summary="Cannot be determined while the database is unreachable.",
                detail={},
            )
        )

    if session is not None and database_ok:
        checks.append(_check_workers(session, settings))
        checks.append(_check_installation(session))
        checks.append(_check_assets_storage(session, settings))
    else:
        for name in ("workers", "installation", "assets_storage"):
            checks.append(
                Check(
                    name=name,
                    state=CheckState.UNKNOWN,
                    summary="Cannot be determined while the database is unreachable.",
                    detail={},
                )
            )

    checks.append(_check_music_mount(settings))

    return SystemStatus(
        state=_worst([check.state for check in checks]),
        version=settings.version,
        build_sha=settings.build_sha,
        checks=checks,
    )
