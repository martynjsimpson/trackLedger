"""One run that fetches covers: items are per file, requests per release (ADR-0099)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import and_, delete, false, func, select
from sqlalchemy.dialects.postgresql import insert

from trackledger.catalogue.artwork import ArtworkStore
from trackledger.catalogue.readers.base import ArtworkObservation
from trackledger.enrichment import manual, results
from trackledger.enrichment.covers import COVER_PROVIDER, cover_states
from trackledger.enrichment.pictures import FRONT
from trackledger.jobs.handlers import JobAborted, JobFailed
from trackledger.logging import get_logger
from trackledger.persistence.enrichment import MetadataLookupItem, ReleaseCover
from trackledger.planning.conflicts import favour_hash_joins
from trackledger.providers.contract import Outcome
from trackledger.providers.coverart import BUSY_BUDGET_SECONDS, MAX_TRIES, CoverReply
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
    from trackledger.enrichment.sound import Listener
    from trackledger.providers.contract import Reply
    from trackledger.providers.coverart import CoverArtArchive

__all__ = ["run_cover_lookup"]

_logger = get_logger(__name__)

#: Releases the archive did not answer for, one after another, before the run gives up.
_MAX_UNAVAILABLE_IN_A_ROW: Final = 3
_STAGE: Final = "Asking the Cover Art Archive"
_BUSY_STAGE: Final = "The Cover Art Archive is busy, waiting to try again"


def run_cover_lookup(
    factory: sessionmaker[Session],
    settings: Settings,
    provider: CoverArtArchive,
    searching: Gate,
    listener: Listener | None,
    *,
    library_id: UUID,
    run_id: UUID,
    job_id: UUID,
    files: int,
    should_stop: Callable[[], bool],
    checkpoint: Callable[..., None],
) -> dict[str, int]:
    """Fetch the cover of every release the queued files still have chosen.

    ``searching`` and ``listener`` answer the owner's searches by hand between
    releases.

    Raises:
        JobAborted: If asked to stop. What is finished stays finished.
        JobFailed: If the archive cannot go on serving the run.
    """
    gate = Gate(
        provider,
        factory,
        cache_days=settings.metadata_cache_days,
        empty_cache_days=settings.metadata_empty_cache_days,
        should_stop=should_stop,
        checkpoint=checkpoint,
        busy=lambda waiting: checkpoint(stage=_BUSY_STAGE if waiting else _STAGE),
        busy_budget=BUSY_BUDGET_SECONDS,
        max_tries=MAX_TRIES,
    )
    store = ArtworkStore(Path(settings.assets_dir))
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
        wanted = _queued(session, library_id, run_id)
    remaining = sum(map(len, wanted.values()))
    found = {"covers_found": 0, "covers_not_found": 0, "failed": 0}
    #: Releases the archive did not answer for. Their tracks stay queued until
    #: another release shows the archive is there.
    unanswered: list[list[UUID]] = []

    def progress() -> None:
        checkpoint(current=files - remaining, total=files, stage=_STAGE)

    def done(ids: list[UUID], outcome: str, session: Session) -> None:
        nonlocal remaining
        results.drop_item(session, run_id, *ids)
        found[_COUNTED[outcome]] += len(ids)
        remaining -= len(ids)

    def give_up_on_unanswered() -> None:
        with factory.begin() as session:
            for ids in unanswered:
                done(ids, "failed", session)
        unanswered.clear()

    def answer_searches() -> None:
        """A search by hand is MusicBrainz's; its trouble is not the covers'."""
        try:
            manual.answer_waiting(factory, searching, library_id, listener)
        except (ProviderUnavailable, ProviderDisabled, ProviderRefused) as exc:
            manual.stop_waiting(factory, library_id, _search_reason(exc))

    def ended() -> str:
        manual.stop_waiting(factory, library_id, "stopped")
        with factory() as session:
            count = session.scalar(select(func.count()).where(*mine)) or 0
        return (
            f"{count} track is still waiting."
            if count == 1
            else f"{count} tracks are still waiting."
        )

    try:
        for release_id, queued in wanted.items():
            if should_stop():
                raise JobAborted("stopped between releases")
            answer_searches()
            progress()
            with factory.begin() as session:
                ids = _still_wanted(session, library_id, release_id, queued)
                if gone := list(set(queued) - set(ids)):
                    results.drop_item(session, run_id, *gone)
                    remaining -= len(gone)
                held = _held(session, release_id)
                if ids and held is not None:
                    done(ids, held, session)
            if not ids or held is not None:
                continue
            try:
                reply = gate.send(provider.front_request(str(release_id)))
            except ProviderUnavailable as exc:
                with factory.begin() as session:
                    _save(session, store, release_id, None, settings)
                unanswered.append(ids)
                if len(unanswered) >= _MAX_UNAVAILABLE_IN_A_ROW:
                    busy = isinstance(exc, ProviderBusy)
                    what = "was too busy" if busy else "could not be reached"
                    raise JobFailed(
                        f"{provider.name} {what}. {ended()} Retry carries on from there.",
                        retryable=True,
                    ) from exc
                continue
            if reply.outcome in (Outcome.FOUND, Outcome.NO_MATCH):
                gate.clear_refusal()
            give_up_on_unanswered()
            with factory.begin() as session:
                done(ids, _save(session, store, release_id, reply, settings), session)
        give_up_on_unanswered()
        progress()
        while True:
            try:
                manual.close_run(factory, searching, library_id, job_id, listener)
                return found
            except (ProviderUnavailable, ProviderDisabled, ProviderRefused) as exc:
                manual.stop_waiting(factory, library_id, _search_reason(exc))
    except Stopped as exc:
        ended()
        raise JobAborted("stopped while waiting to ask") from exc
    except JobAborted:
        ended()
        raise
    except ProviderDisabled as exc:
        raise JobFailed(f"{provider.name} was turned off. {ended()}", retryable=False) from exc
    except ProviderRefused as exc:
        raise JobFailed(
            f"{provider.name} refused the requests. {ended()}", retryable=False
        ) from exc


_COUNTED: Final = {"found": "covers_found", "not_found": "covers_not_found", "failed": "failed"}


def _search_reason(exc: Exception) -> str:
    if isinstance(exc, ProviderBusy):
        return "provider_busy"
    if isinstance(exc, ProviderUnavailable):
        return "unreachable"
    return "provider_off" if isinstance(exc, ProviderDisabled) else "provider_refused"


def _queued(session: Session, library_id: UUID, run_id: UUID) -> dict[UUID, list[UUID]]:
    """The queued files by their chosen release, dropping those with none now.

    Worked out once for the run: it reads the whole library. Releases that failed
    last time come last, so that a few which always fail cannot keep a Retry from
    the rest.
    """
    favour_hash_joins(session)
    states = cover_states(library_id)
    item = MetadataLookupItem
    rows = session.execute(
        select(item.file_id, states.c.release_id)
        .outerjoin(states, states.c.file_id == item.file_id)
        .outerjoin(
            ReleaseCover,
            and_(
                ReleaseCover.provider == COVER_PROVIDER,
                ReleaseCover.release_id == states.c.release_id,
            ),
        )
        .where(item.library_id == library_id, item.run_id == run_id)
        .order_by(
            func.coalesce(ReleaseCover.outcome == "failed", false()),
            states.c.release_id,
            item.file_id,
        )
    ).all()
    wanted: dict[UUID, list[UUID]] = {}
    gone = []
    for row in rows:
        if row.release_id is None:
            gone.append(row.file_id)
        else:
            wanted.setdefault(row.release_id, []).append(row.file_id)
    if gone:
        results.drop_item(session, run_id, *gone)
    return wanted


def _still_wanted(
    session: Session, library_id: UUID, release_id: UUID, file_ids: list[UUID]
) -> list[UUID]:
    favour_hash_joins(session)
    states = cover_states(library_id, file_ids=file_ids)
    return list(session.scalars(select(states.c.file_id).where(states.c.release_id == release_id)))


def _held(session: Session, release_id: UUID) -> str | None:
    """The stored outcome where it still answers: found, or not found and unexpired."""
    cover = ReleaseCover
    return session.scalar(
        select(cover.outcome).where(
            cover.provider == COVER_PROVIDER,
            cover.release_id == release_id,
            (cover.outcome == "found") | (cover.expires_at > func.now()),
        )
    )


def _save(
    session: Session,
    store: ArtworkStore,
    release_id: UUID,
    reply: Reply | None,
    settings: Settings,
) -> str:
    """Keep one release's outcome and return it. ``reply`` is None for no answer at all."""
    outcome: str = "failed"
    reason: str | None = "unavailable"
    sha256: str | None = None
    if isinstance(reply, CoverReply):
        digest = hashlib.sha256(reply.data).hexdigest()
        asset = store.store(
            session,
            ArtworkObservation(
                data=reply.data,
                sha256=digest,
                mime_type=reply.mime_type,
                picture_type=FRONT,
                description=None,
                position=0,
                source=COVER_PROVIDER,
            ),
        )
        if asset is None or asset.thumbnail_key is None:
            reason = "not_stored"
        else:
            outcome, reason, sha256 = "found", None, digest
    elif reply is not None and reply.outcome is Outcome.NO_MATCH:
        outcome, reason = "not_found", None
    elif reply is not None:
        reason = reply.detail
    if outcome == "failed":
        _logger.warning("cover_not_fetched", release_id=str(release_id), reason=reason)
    expires = None
    if outcome == "not_found":
        expires = func.now() + func.make_interval(0, 0, 0, settings.metadata_empty_cache_days)
    values: dict[str, Any] = {
        "outcome": outcome,
        "reason": reason,
        "asset_sha256": sha256,
        "fetched_at": func.now(),
        "expires_at": expires,
    }
    session.execute(
        insert(ReleaseCover)
        .values(provider=COVER_PROVIDER, release_id=release_id, **values)
        .on_conflict_do_update(
            index_elements=["provider", "release_id"],
            set_=values,
            # A cover already held is never lost to a later failure.
            where=ReleaseCover.outcome != "found",
        )
    )
    return outcome
