"""The policy-simulation job: the queue's side of :mod:`trackledger.planning.simulate`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from uuid import UUID

from trackledger.jobs.handlers import JobAborted
from trackledger.persistence.planning import SimulationStatus
from trackledger.planning.simulate import run_simulation

if TYPE_CHECKING:
    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.config import Settings
    from trackledger.jobs.handlers import JobContext

__all__ = ["make_simulation_handler"]


def make_simulation_handler(settings: Settings, factory: sessionmaker[Session]) -> Any:
    def policy_simulation(context: JobContext) -> dict[str, object]:
        library_id = context.payload.get("library_id")
        if not library_id:
            raise ValueError("policy_simulation requires 'library_id' in its payload")
        job_id = context.payload.get("job_id")

        def report(done: int, total: int) -> None:
            stage = "Publishing proposals" if done == total else "Simulating rules"
            context.checkpoint(current=done, total=total, stage=stage)

        result = run_simulation(
            factory,
            settings,
            UUID(str(library_id)),
            job_id=None if job_id is None else UUID(str(job_id)),
            should_stop=context.should_stop,
            on_progress=report,
        )
        if result.status is SimulationStatus.CANCELLED:
            raise JobAborted("simulation stopped at a batch boundary")
        return {"simulation_run_id": str(result.run_id), **result.counters}

    return policy_simulation
