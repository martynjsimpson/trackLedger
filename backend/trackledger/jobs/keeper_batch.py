"""Apply frozen keeper suggestions with independently durable outcomes."""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from trackledger.analysis.review import (
    DecisionRefusedError,
    apply_decisions,
    bulk_acceptable,
    group_members,
    lock_review,
    recommendation_for,
)
from trackledger.jobs.handlers import JobAborted, JobContext
from trackledger.persistence.analysis import KeeperBatch, KeeperBatchItem, ReviewDisposition
from trackledger.persistence.catalogue import File


def make_keeper_handler(factory: sessionmaker[Session]) -> Any:
    def run(context: JobContext) -> dict[str, Any]:
        batch_id = UUID(str(context.payload["batch_id"]))
        while True:
            if context.should_stop():
                raise JobAborted("Cancelled")
            with factory.begin() as session:
                batch = session.get_one(KeeperBatch, batch_id, with_for_update=True)
                if batch.processed == batch.total:
                    return {"saved": batch.saved, "skipped": batch.processed - batch.saved}
                item = session.get_one(KeeperBatchItem, (batch.id, batch.processed))
                try:
                    with session.begin_nested():
                        apply_item(session, batch, item)
                except DecisionRefusedError as exc:
                    item.skip_reason = str(exc)
                else:
                    batch.saved += 1
                batch.processed += 1
                processed, total, saved = batch.processed, batch.total, batch.saved
            context.checkpoint(
                current=processed, total=total, stage=f"{saved} saved · {processed - saved} skipped"
            )

    return run


def apply_item(session: Session, batch: KeeperBatch, item: KeeperBatchItem) -> None:
    lock_review(session, batch.library_id)
    current = {
        str(fid): str(rev)
        for fid, rev in session.execute(
            select(File.id, File.current_revision_id)
            .where(File.id.in_([UUID(key) for key in item.members]))
            .order_by(File.id)
            .with_for_update()
        )
    }
    eligible, skips = bulk_acceptable(session, batch.library_id, [item.group_key])
    if not eligible:
        raise DecisionRefusedError(skips[0]["reason"])
    members = {
        str(fid): str(rev) for fid, rev in group_members(session, batch.library_id, item.group_key)
    }
    rec = recommendation_for(session, batch.library_id, item.group_key)
    if (
        members != item.members
        or current != members
        or rec is None
        or rec.recommended_file_id != item.keeper_id
    ):
        raise DecisionRefusedError("Members or keeper changed since preview")
    wanted = {
        UUID(fid): ReviewDisposition.KEEPER
        if UUID(fid) == item.keeper_id
        else ReviewDisposition.UNWANTED
        for fid in members
    }
    apply_decisions(
        session,
        batch.library_id,
        item.group_key,
        wanted,
        source="bulk_accept",
        rationale="Accepted the previewed suggested keeper.",
    )
