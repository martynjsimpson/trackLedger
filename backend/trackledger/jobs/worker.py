"""Worker process.

Runs one pool's jobs, writes a heartbeat so the API can report liveness, and
reaps leases abandoned by workers that died. The production stack runs two of
these — ``analysis`` and ``metadata`` — from the same image as the API, with a
different command (``TECHNICAL_ARCHITECTURE.md`` §3.1).

Three behaviours are worth knowing about:

**Transactions never span a job's work.** The claim commits, the handler runs
outside any transaction, and each checkpoint and the final result are separate
short transactions. §5 forbids holding locks across the work itself, and on a NAS
a job can take a long time.

**Shutdown is co-operative.** On ``SIGTERM`` — which is what Docker sends on
``docker stop`` and on redeployment — the worker finishes the item it is on,
records the job as interrupted, removes its heartbeat and exits. It does not
abandon a running job to a lease timeout, which would otherwise delay the retry
by the lease duration on every ordinary redeployment.

**A lost lease stops the handler.** If a checkpoint finds the lease gone, the
handler is aborted rather than left to complete work whose result will be
rejected.

**The heartbeat is written from inside long jobs too.** It used to be written
only between jobs, so a scan of a real library — hours, not seconds — left the
heartbeat untouched throughout and Settings reported "No live worker" while the
worker was demonstrably working. The job's own checkpoint now writes one when
it is due. The lease was always being renewed, so this was only ever a display
fault, but a liveness indicator that goes red during normal operation is worse
than none: it teaches you to ignore it.
"""

from __future__ import annotations

import os
import signal
import socket
import time
from types import FrameType
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from trackledger.analysis.reservations import (
    INTERRUPTED,
    close_interrupted_runs,
    close_job_runs,
)
from trackledger.enrichment.answers import prune_accept_previews
from trackledger.jobs import queue
from trackledger.jobs.analysis_handler import make_analysis_handler
from trackledger.jobs.handlers import HANDLERS, GaveWay, JobAborted, JobFailed, handler_for
from trackledger.jobs.probes import probe_assets_writable, probe_music_mount
from trackledger.jobs.scan_handler import make_scan_handler
from trackledger.logging import bind_context, clear_context, get_logger
from trackledger.persistence.engine import create_database_engine
from trackledger.persistence.models import JobKind
from trackledger.persistence.schema import migration_status
from trackledger.planning.batches import prune_discarded
from trackledger.planning.decisions import prune_previews
from trackledger.planning.previews import prune_path_previews
from trackledger.providers.acoustid import AcoustID
from trackledger.providers.coverart import CoverArtArchive
from trackledger.providers.gate import prune_cache
from trackledger.providers.musicbrainz import MusicBrainz

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.config import Settings
    from trackledger.jobs.queue import ClaimedJob
    from trackledger.providers.contract import Provider, SoundProvider

__all__ = ["Worker", "run_worker"]

_logger = get_logger(__name__)

#: How often to reap abandoned leases, relative to heartbeats. Every worker does
#: this, so it need not be frequent — one of them will get to it.
_REAP_EVERY_N_HEARTBEATS = 6

#: Heartbeat rows older than this multiple of the staleness threshold are pruned.
#: Comfortably beyond "stale" so a briefly slow worker is not deleted while the
#: status page is still legitimately reporting it as stale.
_HEARTBEAT_RETENTION_MULTIPLE = 10.0


class _Context:
    """Concrete :class:`~trackledger.jobs.handlers.JobContext` for one job."""

    def __init__(
        self,
        *,
        job: ClaimedJob,
        factory: sessionmaker[Session],
        lease_seconds: float,
        worker: Worker,
    ) -> None:
        self._job = job
        self._factory = factory
        self._lease_seconds = lease_seconds
        self._worker = worker
        #: Set once the handler has been told to stop because of a shutdown.
        self.interrupted = False

    @property
    def payload(self) -> dict[str, object]:
        return {**self._job.payload, "job_id": str(self._job.job_id)}

    def checkpoint(
        self, *, current: int | None = None, total: int | None = None, stage: str | None = None
    ) -> None:
        with self._factory() as session, session.begin():
            held = queue.checkpoint(
                session,
                self._job,
                current=current,
                total=total,
                stage=stage,
                lease_seconds=self._lease_seconds,
            )
        if not held:
            raise JobAborted("lease lost; another worker has taken this job over")
        # The heartbeat is the operator-visible liveness signal and is otherwise
        # only written between jobs. A long scan would leave it stale for hours.
        self._worker.heartbeat_if_due()

    def should_stop(self) -> bool:
        """True when shutdown was requested, or cancellation was."""
        if self._worker.shutting_down:
            self.interrupted = True
            return True
        with self._factory() as session:
            return queue.is_cancel_requested(session, self._job)

    def others_waiting(self) -> bool:
        with self._factory() as session:
            return queue.others_waiting(session, self._job)


def _acoustid(settings: Settings) -> SoundProvider | None:
    """The adapter, or None where the owner has not given both keys."""
    app_key, user_key = settings.acoustid_app_key, settings.acoustid_user_key
    if app_key is None or user_key is None:
        return None
    return AcoustID(settings.version, app_key.get_secret_value(), user_key.get_secret_value())


class Worker:
    """A worker for one pool."""

    def __init__(
        self,
        settings: Settings,
        pool: str,
        *,
        engine: Engine | None = None,
        provider: Provider | None = None,
        sound_provider: SoundProvider | None = None,
        cover_provider: CoverArtArchive | None = None,
    ) -> None:
        self.settings = settings
        self.pool = pool
        self.worker_id: UUID = uuid4()
        self.hostname = socket.gethostname()
        self.pid = os.getpid()
        self.shutting_down = False

        # No statement limit: a job's set-wide statements grow with the library
        # and have no caller waiting. The job can still be cancelled between them.
        self._engine = (
            engine
            if engine is not None
            else create_database_engine(settings, statement_timeout_ms=0)
        )
        self._owns_engine = engine is None

        from sqlalchemy.orm import sessionmaker

        self._factory: sessionmaker[Session] = sessionmaker(
            bind=self._engine, expire_on_commit=False, autoflush=False
        )
        self._heartbeats = 0
        self._last_heartbeat: float | None = None

        # The scan and analysis handlers need a session factory and the assets
        # path, which the handler protocol deliberately does not provide.
        # Registering them here keeps that dependency with the worker that owns
        # both.
        self._handlers = dict(HANDLERS)
        from trackledger.jobs.keeper_batch import make_keeper_handler
        from trackledger.jobs.lookup_handler import make_lookup_handler
        from trackledger.jobs.move_handler import make_move_handler
        from trackledger.jobs.recording_review import make_review_handler
        from trackledger.jobs.simulation_handler import make_simulation_handler
        from trackledger.measurement.job import make_measurement_handler
        from trackledger.media.peaks import make_peak_handler

        self._handlers[JobKind.POLICY_SIMULATION.value] = make_simulation_handler(
            settings, self._factory
        )
        self._handlers[JobKind.MOVE_PLANNING.value] = make_move_handler(self._factory)
        self._handlers[JobKind.AUDIO_MEASUREMENT.value] = make_measurement_handler(
            settings, self._factory
        )
        self._handlers[JobKind.METADATA_LOOKUP.value] = make_lookup_handler(
            settings,
            self._factory,
            provider or MusicBrainz(settings.version),
            cover_provider or CoverArtArchive(settings.version),
            sound_provider or _acoustid(settings),
        )
        self._handlers["recording_review"] = make_review_handler(settings, self._factory)
        self._handlers["accept_keepers"] = make_keeper_handler(self._factory)
        self._handlers[JobKind.PEAK_ENVELOPE.value] = make_peak_handler(settings, self._factory)
        self._handlers[JobKind.LIBRARY_SCAN.value] = make_scan_handler(settings, self._factory)
        self._handlers[JobKind.DUPLICATE_ANALYSIS.value] = make_analysis_handler(
            settings, self._factory
        )

    # -- lifecycle ----------------------------------------------------------

    def request_shutdown(self, signum: int | None = None, _frame: FrameType | None = None) -> None:
        """Ask the worker to stop after the current item.

        Installed as the ``SIGTERM``/``SIGINT`` handler. Deliberately only sets a
        flag: doing real work in a signal handler is how shutdown paths become
        unreliable.
        """
        if not self.shutting_down:
            self.shutting_down = True
            _logger.info(
                "worker_shutdown_requested",
                signal=signum,
                detail="will finish the current item and exit",
            )

    def install_signal_handlers(self) -> None:
        """Handle the signals a container runtime actually sends."""
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, self.request_shutdown)

    def run(self) -> int:
        """Run until shutdown is requested. Returns a process exit code."""
        bind_context(worker_id=str(self.worker_id), pool=self.pool)
        _logger.info(
            "worker_starting",
            version=self.settings.version,
            hostname=self.hostname,
            pid=self.pid,
        )

        try:
            if not self._wait_for_schema():
                return 3

            self._heartbeat()

            while not self.shutting_down:
                worked = self._run_one()
                self.heartbeat_if_due()

                if not worked and not self.shutting_down:
                    time.sleep(self.settings.job_poll_interval_seconds)

            _logger.info("worker_stopped")
        finally:
            self._remove_heartbeat()
            if self._owns_engine:
                self._engine.dispose()
            clear_context()
        return 0

    # -- startup gate -------------------------------------------------------

    def _wait_for_schema(self) -> bool:
        """Wait until the schema is at the revision this build expects.

        The readiness gate from §3. The migration task should have finished
        first, but a worker must not assume it: on a NAS, container start order
        is not guaranteed, and the Compose condition that enforces it may not be
        honoured by every Portainer version (see docs/archive/PROGRESS.md, K1).
        Waiting
        rather than exiting means the stack converges on its own instead of
        crash-looping.
        """
        from trackledger.migrate import wait_for_database

        if not wait_for_database(self._engine, timeout_seconds=120):
            return False

        deadline = time.monotonic() + 300
        reported = False
        while time.monotonic() < deadline:
            status = migration_status(self._engine)
            if status.is_ready:
                _logger.info("worker_schema_ready", revision=status.current)
                return True
            if not reported:
                _logger.info(
                    "worker_waiting_for_migrations",
                    state=status.state.value,
                    current_revision=status.current,
                    expected_revision=status.expected,
                )
                reported = True
            if self.shutting_down:
                return False
            time.sleep(2.0)

        _logger.error(
            "worker_schema_never_became_ready",
            hint="Check that the migration task completed. Run 'trackledger migrate --status'.",
        )
        return False

    # -- the loop -----------------------------------------------------------

    def _run_one(self) -> bool:
        """Claim and run one job. Returns whether there was work to do."""
        with self._factory() as session, session.begin():
            job = queue.claim(
                session,
                pool=self.pool,
                worker_id=self.worker_id,
                lease_seconds=self.settings.job_lease_seconds,
            )
        if job is None:
            return False

        bind_context(job_id=str(job.job_id), job_kind=job.kind)
        try:
            self._execute(job)
        finally:
            bind_context(job_id=None, job_kind=None)
        return True

    def _execute(self, job: ClaimedJob) -> None:
        """Run a claimed job's handler and record the outcome."""
        handler = self._handlers.get(job.kind) or handler_for(job.kind)
        if handler is None:
            # Retrying cannot help: this image has no handler for this kind.
            _logger.error("job_kind_unknown", kind=job.kind)
            with self._factory() as session, session.begin():
                queue.fail(
                    session,
                    job,
                    worker_id=self.worker_id,
                    error=f"No handler registered for job kind '{job.kind}'.",
                    retryable=False,
                )
            return

        context = _Context(
            job=job,
            factory=self._factory,
            lease_seconds=self.settings.job_lease_seconds,
            worker=self,
        )

        started = time.monotonic()
        try:
            result = handler(context)
        except JobAborted as exc:
            self._finalise_aborted(job, str(exc), interrupted=context.interrupted)
            return
        except GaveWay:
            with self._factory() as session, session.begin():
                gave = queue.give_way(session, job, worker_id=self.worker_id)
            if not gave:
                self._finalise_aborted(job, "gave way")
            return
        except JobFailed as exc:
            with self._factory() as session, session.begin():
                failed = queue.fail(
                    session,
                    job,
                    worker_id=self.worker_id,
                    error=str(exc),
                    retryable=exc.retryable,
                )
            if not failed:
                self._finalise_aborted(job, "handler failed")
            return
        except Exception as exc:
            # Only the exception's type and message, never its full traceback or
            # arguments: a driver error can embed the whole DSN. Redaction would
            # catch it anyway, but the error column is also rendered in the UI.
            summary = f"{type(exc).__name__}: {exc}"
            _logger.exception("job_handler_raised", kind=job.kind)
            with self._factory() as session, session.begin():
                failed = queue.fail(session, job, worker_id=self.worker_id, error=summary)
            if not failed:
                self._finalise_aborted(job, "handler raised")
            return

        # A handler may return normally after being told to stop.
        if context.interrupted:
            self._finalise_aborted(job, "interrupted", interrupted=True)
            return

        elapsed = time.monotonic() - started
        with self._factory() as session, session.begin():
            if job.kind == JobKind.PEAK_ENVELOPE and result.get("status") == "failed":
                committed = queue.fail(
                    session,
                    job,
                    worker_id=self.worker_id,
                    error=f"Waveform unavailable ({result.get('reason')})",
                    retryable=False,
                )
            else:
                committed = queue.complete(session, job, worker_id=self.worker_id, result=result)
        if committed:
            _logger.info("job_finished", duration_seconds=round(elapsed, 3), result=result)
        else:
            # A handler that stopped for cancellation can also just return.
            self._finalise_aborted(job, "handler returned")

    def _finalise_aborted(self, job: ClaimedJob, reason: str, *, interrupted: bool = False) -> None:
        """Finalise a job the handler stopped at a safe boundary.

        The owner's cancellation is recorded as cancelled, even during a
        shutdown. A shutdown records the job and its runs as interrupted. A lost
        lease needs nothing, because whoever reaped it has already requeued it.
        """
        with self._factory() as session, session.begin():
            if queue.is_cancel_requested(session, job):
                queue.mark_cancelled(session, job, worker_id=self.worker_id)
                _logger.info("job_cancelled_at_boundary", reason=reason)
                return
            if interrupted and queue.interrupt(
                session, job, worker_id=self.worker_id, error=INTERRUPTED
            ):
                close_job_runs(session, job.job_id)
                return
        _logger.warning("job_abandoned", reason=reason)

    # -- heartbeat ----------------------------------------------------------

    def heartbeat_if_due(self) -> None:
        """Write a heartbeat if one is due.

        Called from the main loop between jobs *and* from a running job's
        checkpoint, so a job that takes longer than the staleness threshold does
        not make the worker look dead. Cheap when it is not due: one clock read.
        """
        if self._last_heartbeat is None:
            self._heartbeat()
            return
        if time.monotonic() - self._last_heartbeat >= self.settings.worker_heartbeat_seconds:
            self._heartbeat()

    def _heartbeat(self) -> None:
        """Write this worker's heartbeat, with fresh probe results."""
        # Recorded before the attempt, not after it: a heartbeat that fails must
        # wait a full interval before being retried. Recording it only on
        # success would turn a database blip into a write attempt per
        # checkpoint — fifty times a second during a scan.
        self._last_heartbeat = time.monotonic()
        probes = self._collect_probes()
        try:
            with self._factory() as session, session.begin():
                queue.record_heartbeat(
                    session,
                    worker_id=self.worker_id,
                    pool=self.pool,
                    hostname=self.hostname,
                    pid=self.pid,
                    version=self.settings.version,
                    probes=probes,
                )
        except Exception as exc:
            # A failed heartbeat must not kill the worker. The status page will
            # report it stale, which is the correct observable outcome.
            _logger.warning("heartbeat_write_failed", error=str(exc))
            return

        self._heartbeats += 1
        if self._heartbeats % _REAP_EVERY_N_HEARTBEATS == 0:
            self._maintain()

    def _collect_probes(self) -> dict[str, Any]:
        """Probe the mounts this worker can see.

        The assets write probe is here because the API cannot perform it: it
        mounts assets read-only by design (plan §2.3). The music probe never
        writes (ADR-0005).
        """
        if self.pool == "media":
            return {
                "checked_at": _now_iso(),
                "music": probe_music_mount(self.settings.music_dir).as_dict(),
            }
        assets = probe_assets_writable(self.settings.assets_dir)
        music = probe_music_mount(self.settings.music_dir)
        return {
            "checked_at": _now_iso(),
            "assets": assets.as_dict(),
            "music": music.as_dict(),
        }

    def _maintain(self) -> None:
        """Reap abandoned leases, close their runs and prune dead heartbeat rows."""
        try:
            with self._factory() as session, session.begin():
                reaped = queue.reap_expired_leases(session)
                # After the reap, which is what releases a dead worker's jobs.
                interrupted = close_interrupted_runs(session)
                pruned = queue.prune_heartbeats(
                    session,
                    older_than_seconds=self.settings.worker_heartbeat_stale_seconds
                    * _HEARTBEAT_RETENTION_MULTIPLE,
                )
                previews = prune_previews(session) + prune_accept_previews(session)
                path_previews = prune_path_previews(session)
                batches = prune_discarded(session)
                answers = prune_cache(session)
            if any((reaped, interrupted, pruned, previews, path_previews, batches, answers)):
                _logger.info(
                    "worker_maintenance",
                    leases_reaped=reaped,
                    runs_interrupted=interrupted,
                    heartbeats_pruned=pruned,
                    previews_pruned=previews,
                    path_previews_pruned=path_previews,
                    batches_pruned=batches,
                    provider_answers_pruned=answers,
                )
        except Exception as exc:
            _logger.warning("worker_maintenance_failed", error=str(exc))

    def _remove_heartbeat(self) -> None:
        """Remove this worker's heartbeat row on a clean shutdown.

        So the status page shows the worker gone immediately, rather than stale
        for the staleness window after every ordinary redeployment.
        """
        from sqlalchemy import delete

        from trackledger.persistence.models import WorkerHeartbeat

        try:
            with self._factory() as session, session.begin():
                session.execute(
                    delete(WorkerHeartbeat).where(WorkerHeartbeat.worker_id == self.worker_id)
                )
        except Exception as exc:
            _logger.debug("heartbeat_removal_failed", error=str(exc))


def _now_iso() -> str:
    from trackledger.persistence.base import utc_now

    return utc_now().isoformat()


def run_worker(settings: Settings, pool: str) -> int:
    """Run a worker for ``pool`` until it is asked to stop."""
    worker = Worker(settings, pool)
    worker.install_signal_handlers()
    return worker.run()
