"""Job handlers.

Release 0.1 has exactly one, and it does nothing but sleep in checkpointed
steps. Its purpose is to prove the queue, the worker and the UI agree about a
job's lifecycle — enqueued, claimed, progressing, finished — and that the whole
chain from browser to worker and back works in the real deployment.

**It touches no files and reads no music.** That is the point: release 0.1 is a
deployment proof.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Protocol

from trackledger.logging import get_logger
from trackledger.persistence.models import JobKind

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = [
    "HANDLERS",
    "GaveWay",
    "JobAborted",
    "JobContext",
    "JobFailed",
    "handler_for",
    "synthetic_noop",
]

_logger = get_logger(__name__)

#: Bounds on what the synthetic job will accept. The endpoint that enqueues it
#: is unauthenticated in release 0.1, so an unbounded `steps` would be a trivial
#: way to occupy a worker indefinitely.
MAX_STEPS = 20
MAX_STEP_SECONDS = 2.0
DEFAULT_STEPS = 5
DEFAULT_STEP_SECONDS = 0.4


class JobAborted(Exception):  # noqa: N818 - not an error condition; a control signal
    """Raised by a handler that stopped at a safe boundary.

    Used for co-operative cancellation and for a lost lease. Not a failure: the
    worker finalises the job's state rather than recording an error.
    """


class GaveWay(Exception):  # noqa: N818 - a control signal
    """Raised by a handler that stopped so that waiting work can run first.

    The job goes back to the queue without spending an attempt (ADR-0105).
    """


class JobFailed(Exception):  # noqa: N818
    """A failure with a message for the owner, and whether trying again can help."""

    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


class JobContext(Protocol):
    """What a handler is given.

    Deliberately narrow. A handler gets its payload, a way to report progress,
    and a way to ask whether it should stop. It has no session, no engine and no
    filesystem helper, so a handler cannot quietly acquire capabilities the
    worker did not intend to give it.
    """

    @property
    def payload(self) -> dict[str, object]:
        """The job's payload."""
        ...

    def checkpoint(
        self, *, current: int | None = None, total: int | None = None, stage: str | None = None
    ) -> None:
        """Report progress and renew the lease.

        Raises:
            JobAborted: If the lease was lost, so the handler stops rather than
                continuing work whose result will be discarded.
        """
        ...

    @property
    def interrupted(self) -> bool:
        """True once ``should_stop`` has answered True because of a shutdown."""
        ...

    def should_stop(self) -> bool:
        """Whether the handler should stop at the next safe boundary."""
        ...

    def others_waiting(self) -> bool:
        """Whether another kind of job is due and waiting for this worker's pool."""
        ...


def _bounded_int(value: object, default: int, maximum: int) -> int:
    """Coerce a payload value to an int within bounds, falling back to default.

    Payloads are untrusted input: they arrive over HTTP and are stored as JSONB,
    so a handler must not assume types.
    """
    try:
        parsed = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return default
    return int(max(1, min(parsed, maximum)))


def _bounded_float(value: object, default: float, maximum: float) -> float:
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if parsed <= 0:
        return default
    return float(min(parsed, maximum))


def synthetic_noop(context: JobContext) -> dict[str, object]:
    """Sleep in checkpointed steps, doing nothing else.

    Accepts ``steps`` and ``step_seconds`` in the payload, both bounded. Stops
    co-operatively at a step boundary when cancellation is requested, which is
    the behaviour §5 requires of every job: "Pause/cancel cooperatively at safe
    item boundaries."
    """
    steps = _bounded_int(context.payload.get("steps"), DEFAULT_STEPS, MAX_STEPS)
    step_seconds = _bounded_float(
        context.payload.get("step_seconds"), DEFAULT_STEP_SECONDS, MAX_STEP_SECONDS
    )

    context.checkpoint(current=0, total=steps, stage="starting")

    for step in range(1, steps + 1):
        if context.should_stop():
            _logger.info("synthetic_job_stopping", completed_steps=step - 1, total_steps=steps)
            raise JobAborted("cancellation requested at a step boundary")

        time.sleep(step_seconds)
        context.checkpoint(current=step, total=steps, stage=f"step {step} of {steps}")

    context.checkpoint(current=steps, total=steps, stage="complete")
    return {"steps_completed": steps, "step_seconds": step_seconds}


#: Registry of handlers by job kind. A job whose kind is not here is failed
#: without retry, since retrying it would never succeed.
HANDLERS: dict[str, Callable[[JobContext], dict[str, object]]] = {
    JobKind.SYNTHETIC_NOOP.value: synthetic_noop,
}


def handler_for(kind: str) -> Callable[[JobContext], dict[str, object]] | None:
    """Return the handler for ``kind``, or ``None`` if there is none."""
    return HANDLERS.get(kind)
