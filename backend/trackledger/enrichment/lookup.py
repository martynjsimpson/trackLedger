"""One lookup run: resumable, a file at a time (``metadata_lookup_item``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import delete, func, select

from trackledger.enrichment import matching, question, results
from trackledger.jobs.handlers import JobAborted, JobFailed
from trackledger.persistence.catalogue import File, FileRevision, FileTags
from trackledger.persistence.enrichment import MetadataLookupItem
from trackledger.planning import projection
from trackledger.planning.conflicts import favour_hash_joins, is_one_of
from trackledger.providers.contract import Outcome
from trackledger.providers.gate import (
    Gate,
    ProviderBusy,
    ProviderDisabled,
    ProviderRefused,
    ProviderUnavailable,
    Stopped,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from uuid import UUID

    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.config import Settings
    from trackledger.providers.contract import Provider, RecordingProvider, Reply

__all__ = ["run_lookup"]

#: Files read at once. Reading the approved state costs seconds on a large library.
_BATCH: Final = 500
_ISRC_RECORDINGS: Final = 5
_MAX_REFUSED_IN_A_ROW: Final = 5
_STAGE: Final = "Asking MusicBrainz"
_BUSY_STAGE: Final = "MusicBrainz is busy, waiting to try again"


class _SearchRefusedError(Exception):
    """The provider would not take this file's search."""


def run_lookup(
    factory: sessionmaker[Session],
    settings: Settings,
    provider: Provider,
    *,
    library_id: UUID,
    run_id: UUID,
    job_id: UUID,
    files: int,
    should_stop: Callable[[], bool],
    checkpoint: Callable[..., None],
) -> dict[str, int]:
    """Look up every file still queued for ``run_id`` and count what was found.

    Raises:
        JobAborted: If asked to stop. What is finished stays finished.
        JobFailed: If the provider cannot go on serving the run.
    """
    gate = Gate(
        provider,
        factory,
        cache_days=settings.metadata_cache_days,
        empty_cache_days=settings.metadata_empty_cache_days,
        should_stop=should_stop,
        checkpoint=checkpoint,
        busy=lambda waiting: checkpoint(stage=_BUSY_STAGE if waiting else _STAGE),
    )
    mine = (MetadataLookupItem.library_id == library_id, MetadataLookupItem.run_id == run_id)
    with factory.begin() as session:
        # A job left by a dead worker can come back after a newer lookup began.
        if results.replaced(session, library_id, job_id):
            raise JobFailed(results.REPLACED, retryable=False)
        session.execute(
            delete(MetadataLookupItem).where(
                MetadataLookupItem.library_id == library_id, MetadataLookupItem.run_id != run_id
            )
        )
        remaining = session.scalar(select(func.count()).where(*mine)) or 0

    found = {"matched": 0, "ambiguous": 0, "unmatched": 0, "failed": 0}
    refused: list[UUID] = []
    in_a_row = 0
    try:
        while True:
            checkpoint(current=files - remaining, total=files, stage=_STAGE)
            with factory.begin() as session:
                ids = list(
                    session.scalars(
                        select(MetadataLookupItem.file_id)
                        .where(*mine, ~is_one_of(MetadataLookupItem.file_id, refused))
                        .order_by(MetadataLookupItem.file_id)
                        .limit(_BATCH)
                    )
                )
                if not ids:
                    if refused:
                        results.drop_item(session, run_id, *refused)
                    return found
                batch = _read(session, library_id, ids)
                gone = set(ids) - {facts["file_id"] for facts in batch}
                if gone:
                    results.drop_item(session, run_id, *gone)
                    remaining -= len(gone)

            for facts in batch:
                if should_stop():
                    raise JobAborted("stopped between files")
                file_id = facts.pop("file_id")
                try:
                    status, reason, candidates = _look_up(gate, facts.pop("file"), facts)
                except _SearchRefusedError:
                    refused.append(file_id)
                    found["failed"] += 1
                    in_a_row += 1
                    if in_a_row >= _MAX_REFUSED_IN_A_ROW:
                        raise ProviderRefused("several requests in a row were refused") from None
                else:
                    in_a_row = 0
                    facts.pop("frames")
                    with factory.begin() as session:
                        results.save(
                            session,
                            run_id=run_id,
                            library_id=library_id,
                            file_id=file_id,
                            provider=provider.key,
                            status=status,
                            reason=reason,
                            facts=facts,
                            candidates=candidates,
                        )
                    found[status] += 1
                remaining -= 1
                checkpoint(current=files - remaining, total=files, stage=_STAGE)
    except Stopped as exc:
        raise JobAborted("stopped while waiting to ask") from exc
    except ProviderUnavailable as exc:
        what = "was too busy" if isinstance(exc, ProviderBusy) else "could not be reached"
        raise JobFailed(
            f"{provider.name} {what}. {_waiting(factory, mine)} Retry carries on from there.",
            retryable=True,
        ) from exc
    except ProviderDisabled as exc:
        raise JobFailed(
            f"{provider.name} was turned off. {_waiting(factory, mine)}", retryable=False
        ) from exc
    except ProviderRefused as exc:
        raise JobFailed(
            f"{provider.name} refused the requests. {_waiting(factory, mine)}", retryable=False
        ) from exc


def _waiting(factory: sessionmaker[Session], mine: tuple[Any, ...]) -> str:
    with factory() as session:
        count = session.scalar(select(func.count()).where(*mine)) or 0
    return (
        f"{count} track is still waiting." if count == 1 else f"{count} tracks are still waiting."
    )


def _read(session: Session, library_id: UUID, ids: list[UUID]) -> list[dict[str, Any]]:
    """What is needed about each of ``ids`` that can still be looked up."""
    # Approvals first: a change in between then shows as out of date, never as current.
    favour_hash_joins(session)
    approved = results.approvals(library_id, ids)
    approval_ids = dict(session.execute(select(approved.c.file_id, approved.c.ids)).all())
    selection = projection.enrichment_selection(session, library_id).where(File.id.in_(ids))
    rows = session.execute(selection.order_by(File.id)).all()
    revisions = [row.revision_id for row in rows]
    observed = {
        row.id: row
        for row in session.execute(
            select(
                FileRevision.id,
                FileRevision.duration_seconds,
                FileTags.artist,
                FileTags.title,
                FileTags.raw_frames,
            )
            .outerjoin(FileTags, FileTags.revision_id == FileRevision.id)
            .where(FileRevision.id.in_(revisions))
        )
    }
    batch = []
    for row in rows:
        read = observed.get(row.revision_id)
        if read is None:
            continue
        batch.append(
            {
                "file_id": row.file_id,
                "file": matching.FileFacts(
                    row.artist, row.title, read.duration_seconds, row.relative_path
                ),
                "frames": read.raw_frames or [],
                "revision_id": row.revision_id,
                "observed_artist": read.artist,
                "observed_title": read.title,
                "approval_ids": approval_ids.get(row.file_id, []),
                "asked_artist": row.artist,
                "asked_title": row.title,
                "asked_duration_seconds": read.duration_seconds,
            }
        )
    return batch


def _look_up(
    provider: RecordingProvider, file: matching.FileFacts, facts: dict[str, Any]
) -> tuple[str, str, list[tuple[matching.Candidate, Any]]]:
    """Ask by identifier, then by search, stopping once something holds up."""
    recording_id, isrc = question.identifiers(facts["frames"])
    queries = question.search_queries(file.artist, file.title, file.duration_seconds)
    judged: list[tuple[matching.Candidate, Any]] = []

    def take(reply: Reply, source: str) -> None:
        judged.extend(
            (matching.judge(file, recording, source), reply.fetched_at)
            for recording in reply.recordings
        )

    def settled() -> bool:
        return any(candidate.verdict == "holds_up" for candidate, _at in judged)

    if recording_id is not None:
        take(provider.recording(recording_id), "recording_id")
    if not settled() and isrc is not None:
        # The ISRC answer has no releases, so each recording is asked for.
        for recording in provider.by_isrc(isrc).recordings[:_ISRC_RECORDINGS]:
            take(provider.recording(recording.recording_id), "isrc")
    for query in queries:
        if settled():
            break
        reply = provider.search(query)
        if reply.outcome is Outcome.PERMANENT:
            raise _SearchRefusedError
        take(reply, "search")

    asked = recording_id is not None or isrc is not None or bool(queries)
    status, reason, kept = matching.status_of([c for c, _at in judged], asked=asked)
    fetched = {id(candidate): at for candidate, at in judged}
    return status, reason, [(candidate, fetched[id(candidate)]) for candidate in kept]
