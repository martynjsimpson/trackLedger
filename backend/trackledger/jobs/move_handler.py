"""The move-planning job: the queue's side of :mod:`trackledger.planning.moves`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from uuid import UUID

from trackledger.analysis import reservations
from trackledger.jobs.handlers import JobAborted, JobFailed
from trackledger.persistence.catalogue import Library
from trackledger.persistence.planning import PathPreview
from trackledger.planning import moves

if TYPE_CHECKING:
    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.jobs.handlers import JobContext

__all__ = ["make_move_handler"]


def make_move_handler(factory: sessionmaker[Session]) -> Any:
    def move_planning(context: JobContext) -> dict[str, object]:
        library_id = UUID(str(context.payload["library_id"]))
        preview_id = UUID(str(context.payload["preview_id"]))
        search = str(context.payload["search"]) or None
        context.checkpoint(stage="Planning moves")
        try:
            # One transaction: a job stopped or killed part way has written nothing.
            with factory.begin() as session:
                library = session.get_one(Library, library_id)
                preview = session.get(PathPreview, preview_id)
                if preview is None or preview.library_id != library_id:
                    raise JobFailed(
                        "This preview has been replaced. Preview again.", retryable=False
                    )
                if reservations.blocking_operation(session, library_id) is not None:
                    raise moves.PlanRefusedError("library_busy")
                result = moves.plan(
                    session,
                    library,
                    preview,
                    search,
                    expected_count=int(str(context.payload["expected_count"])),
                    expected_left=int(str(context.payload["expected_left"])),
                )
                if context.should_stop():
                    raise JobAborted("move planning stopped before anything was written")
        except moves.PlanRefusedError as refusal:
            raise JobFailed(refusal.message, retryable=False) from refusal
        return dict(result)

    return move_planning
