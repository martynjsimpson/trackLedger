"""Durable job infrastructure: queue, worker, handlers and filesystem probes.

Release 0.1 implements one handler, ``synthetic_noop``, which sleeps in
checkpointed steps and touches no files. It exists to prove the queue, the
worker and the UI agree about a job's lifecycle in the real deployment.
"""

from trackledger.jobs.handlers import HANDLERS, JobAborted, JobContext, handler_for
from trackledger.jobs.probes import (
    AssetsProbe,
    LibraryAccessMode,
    MusicProbe,
    probe_assets_writable,
    probe_music_mount,
)
from trackledger.jobs.worker import Worker, run_worker

__all__ = [
    "HANDLERS",
    "AssetsProbe",
    "JobAborted",
    "JobContext",
    "LibraryAccessMode",
    "MusicProbe",
    "Worker",
    "handler_for",
    "probe_assets_writable",
    "probe_music_mount",
    "run_worker",
]
