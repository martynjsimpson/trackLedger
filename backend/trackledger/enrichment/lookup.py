"""One lookup run: resumable, a file at a time (``metadata_lookup_item``).

A run asks which recording a file is, or which release its accepted recording's
album comes from. Any run answers the owner's searches by hand first, and a
``manual`` run does only that.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import delete, func, select

from trackledger.analysis.review import lock_review
from trackledger.enrichment import albums, manual, matching, question, results, rules, sound
from trackledger.enrichment.effective import effective_answers
from trackledger.jobs.handlers import JobAborted, JobFailed
from trackledger.persistence.catalogue import File, FileRevision, FileTags
from trackledger.persistence.enrichment import MetadataDecision, MetadataLookupItem
from trackledger.planning import projection
from trackledger.planning.conflicts import favour_hash_joins, is_one_of
from trackledger.planning.rules import RELEASE_FIELDS
from trackledger.providers import acoustid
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
    from collections.abc import Callable, Mapping, Sequence
    from uuid import UUID

    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.config import Settings
    from trackledger.providers.contract import (
        Provider,
        RecordingProvider,
        Reply,
        SoundProvider,
    )

__all__ = ["held_releases", "make_gates", "run_lookup"]

#: Files read at once. Reading the approved state costs seconds on a large library.
_BATCH: Final = 500
_ISRC_RECORDINGS: Final = 5
_MAX_REFUSED_IN_A_ROW: Final = 5
_MAX_PAGES: Final = 10
#: What is kept of a suggested or alternative release.
_KEPT: Final = (
    "id",
    "title",
    "credit",
    "date",
    "country",
    "format",
    "status",
    "group_id",
    "primary_type",
    "secondary_types",
    "disc",
    "track",
)
_STAGE: Final = "Asking MusicBrainz"
_BUSY_STAGE: Final = "MusicBrainz is busy, waiting to try again"
_SOUND_BUSY_STAGE: Final = "AcoustID is busy, waiting to try again"


class _RequestRefusedError(Exception):
    """The provider would not take this file's request."""


class _NeedsRequestError(Exception):
    """What is held does not settle this file's album."""


class _Run:
    """What a run keeps count of as files are finished."""

    def __init__(
        self,
        files: int,
        remaining: int,
        outcomes: tuple[str, ...],
        should_stop: Callable[[], bool],
        checkpoint: Callable[..., None],
        between: Callable[[], None],
    ) -> None:
        self._between = between
        self.files = files
        self.remaining = remaining
        self.found = dict.fromkeys((*outcomes, "failed"), 0)
        #: Still queued, but not to be asked again in this attempt.
        self.refused: list[UUID] = []
        self._in_a_row = 0
        self._should_stop = should_stop
        self._checkpoint = checkpoint

    def progress(self) -> None:
        self._checkpoint(current=self.files - self.remaining, total=self.files, stage=_STAGE)

    def before_a_file(self) -> None:
        if self._should_stop():
            raise JobAborted("stopped between files")
        self._between()

    def refuse(self, file_id: UUID) -> None:
        self.refused.append(file_id)
        self.found["failed"] += 1
        self._in_a_row += 1
        if self._in_a_row >= _MAX_REFUSED_IN_A_ROW:
            raise ProviderRefused("several requests in a row were refused") from None
        self.done()

    def saved(self, status: str) -> None:
        self._in_a_row = 0
        self.found[status] += 1
        self.done()

    def done(self) -> None:
        self.remaining -= 1
        self.progress()


def make_gates(
    factory: sessionmaker[Session],
    settings: Settings,
    provider: Provider,
    sound_provider: SoundProvider | None,
    *,
    should_stop: Callable[[], bool],
    checkpoint: Callable[..., None],
) -> tuple[Gate, sound.Listener | None]:
    """The gate to ask ``provider`` through, and what listens for it where it can."""
    gate = Gate(
        provider,
        factory,
        cache_days=settings.metadata_cache_days,
        empty_cache_days=settings.metadata_empty_cache_days,
        should_stop=should_stop,
        checkpoint=checkpoint,
        busy=lambda waiting: checkpoint(stage=_BUSY_STAGE if waiting else _STAGE),
    )
    if sound_provider is None:
        return gate, None
    listening = Gate(
        sound_provider,
        factory,
        cache_days=settings.metadata_cache_days,
        empty_cache_days=settings.metadata_empty_cache_days,
        should_stop=should_stop,
        checkpoint=checkpoint,
        busy=lambda waiting: checkpoint(stage=_SOUND_BUSY_STAGE if waiting else _STAGE),
        interval=acoustid.INTERVAL,
        busy_budget=acoustid.BUSY_BUDGET_SECONDS,
    )
    return gate, sound.Listener(factory, sound_provider, listening)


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
    question: str = "recording",
    states: Sequence[str] | None = None,
    sound_provider: SoundProvider | None = None,
) -> dict[str, int]:
    """Look up every file still queued for ``run_id`` and count what was found.

    ``question`` is ``recording``, ``album`` or ``manual``. An ``album`` run takes a file only while its album is in one of ``states``;
    None means the owner named it.

    Raises:
        JobAborted: If asked to stop. What is finished stays finished.
        JobFailed: If the provider cannot go on serving the run.
    """
    gate, listener = make_gates(
        factory,
        settings,
        provider,
        sound_provider,
        should_stop=should_stop,
        checkpoint=checkpoint,
    )
    mine = (MetadataLookupItem.library_id == library_id, MetadataLookupItem.run_id == run_id)
    remaining = 0
    if question != "manual":
        with factory.begin() as session:
            # A job left by a dead worker can come back after a newer lookup began.
            if results.replaced(session, library_id, job_id):
                raise JobFailed(results.REPLACED, retryable=False)
            session.execute(
                delete(MetadataLookupItem).where(
                    MetadataLookupItem.library_id == library_id,
                    MetadataLookupItem.run_id != run_id,
                )
            )
            remaining = session.scalar(select(func.count()).where(*mine)) or 0
            rules.apply_rules(session, library_id)

    outcomes = (
        ("clear", "review", "unresolved")
        if question == "album"
        else ("matched", "ambiguous", "unmatched")
    )
    run = _Run(
        files,
        remaining,
        outcomes,
        should_stop,
        checkpoint,
        lambda: manual.answer_waiting(factory, gate, library_id, listener),
    )

    def stopped(reason: str) -> str:
        """End the searches by hand, and say what the lookup has left."""
        manual.stop_waiting(factory, library_id, reason)
        return "Try the search again." if question == "manual" else _waiting(factory, mine)

    try:
        manual.answer_waiting(factory, gate, library_id, listener)
        if question == "album":
            _ask_albums(factory, gate, run, library_id, run_id, states)
        elif question == "recording":
            _ask_recordings(factory, gate, listener, run, provider.key, library_id, run_id)
        if question != "manual":
            with factory.begin() as session:
                rules.apply_rules(session, library_id)
        manual.close_run(factory, gate, library_id, job_id, listener)
        return run.found
    except Stopped as exc:
        stopped("stopped")
        raise JobAborted("stopped while waiting to ask") from exc
    except JobAborted:
        stopped("stopped")
        raise
    except ProviderUnavailable as exc:
        busy = isinstance(exc, ProviderBusy)
        what = "was too busy" if busy else "could not be reached"
        left = stopped("provider_busy" if busy else "unreachable")
        again = "" if question == "manual" else " Retry carries on from there."
        raise JobFailed(f"{provider.name} {what}. {left}{again}", retryable=True) from exc
    except ProviderDisabled as exc:
        raise JobFailed(
            f"{provider.name} was turned off. {stopped('provider_off')}", retryable=False
        ) from exc
    except ProviderRefused as exc:
        raise JobFailed(
            f"{provider.name} refused the requests. {stopped('provider_refused')}",
            retryable=False,
        ) from exc


def _queued(session: Session, library_id: UUID, run_id: UUID, set_aside: list[UUID]) -> list[UUID]:
    return list(
        session.scalars(
            select(MetadataLookupItem.file_id)
            .where(
                MetadataLookupItem.library_id == library_id,
                MetadataLookupItem.run_id == run_id,
                ~is_one_of(MetadataLookupItem.file_id, set_aside),
            )
            .order_by(MetadataLookupItem.file_id)
            .limit(_BATCH)
        )
    )


def _drop_gone(
    session: Session,
    run: _Run,
    run_id: UUID,
    ids: list[UUID],
    batch: list[dict[str, Any]],
) -> None:
    gone = set(ids) - {facts["file_id"] for facts in batch}
    if gone:
        results.drop_item(session, run_id, *gone)
        run.remaining -= len(gone)


def _ask_recordings(
    factory: sessionmaker[Session],
    gate: Gate,
    listener: sound.Listener | None,
    run: _Run,
    provider: str,
    library_id: UUID,
    run_id: UUID,
) -> None:
    while True:
        run.progress()
        with factory.begin() as session:
            ids = _queued(session, library_id, run_id, run.refused)
            if not ids:
                if run.refused:
                    results.drop_item(session, run_id, *run.refused)
                return
            batch = _read(session, library_id, ids)
            _drop_gone(session, run, run_id, ids, batch)

        for facts in batch:
            run.before_a_file()
            file_id = facts.pop("file_id")
            try:
                status, reason, candidates = _look_up(gate, facts.pop("file"), facts, listener)
            except _RequestRefusedError:
                run.refuse(file_id)
                continue
            facts.pop("frames")
            facts.pop("rejected", None)
            with factory.begin() as session:
                results.save(
                    session,
                    run_id=run_id,
                    library_id=library_id,
                    file_id=file_id,
                    provider=provider,
                    status=status,
                    reason=reason,
                    facts=facts,
                    candidates=candidates,
                )
            run.saved(status)


def _ask_albums(
    factory: sessionmaker[Session],
    gate: Gate,
    run: _Run,
    library_id: UUID,
    run_id: UUID,
    states: Sequence[str] | None,
) -> None:
    """Judge what needs no request first: a busy provider then delays only the rest."""
    #: ``(recording id, file id)`` of what has to be asked about.
    deferred: list[tuple[str, UUID]] = []
    set_aside: list[UUID] = []

    def take(facts: dict[str, Any], asking: Gate | None) -> None:
        run.before_a_file()
        file_id = facts.pop("file_id")
        try:
            values = _album_of(asking, facts)
        except _NeedsRequestError:
            deferred.append((facts["recording_id"], file_id))
            set_aside.append(file_id)
        except _RequestRefusedError:
            run.refuse(file_id)
        else:
            with factory.begin() as session:
                results.save_album(
                    session,
                    run_id=run_id,
                    file_id=file_id,
                    values={"library_id": library_id, **values},
                )
            run.saved(values["status"])

    while True:
        run.progress()
        with factory.begin() as session:
            ids = _queued(session, library_id, run_id, set_aside)
            if not ids:
                break
            batch = _read_albums(session, library_id, ids, states)
            _drop_gone(session, run, run_id, ids, batch)
        for facts in batch:
            take(facts, None)

    # By recording, so that tracks sharing one are asked about together.
    in_order = [file_id for _recording_id, file_id in sorted(deferred)]
    for start in range(0, len(in_order), _BATCH):
        ids = in_order[start : start + _BATCH]
        with factory.begin() as session:
            batch = _read_albums(session, library_id, ids, states)
            _drop_gone(session, run, run_id, ids, batch)
        found = {facts["file_id"]: facts for facts in batch}
        for file_id in ids:
            if file_id in found:
                take(found[file_id], gate)
    if run.refused:
        with factory.begin() as session:
            results.drop_item(session, run_id, *run.refused)


def _read_albums(
    session: Session, library_id: UUID, ids: list[UUID], states: Sequence[str] | None
) -> list[dict[str, Any]]:
    """What is needed about each of ``ids`` whose album is still to be looked for."""
    # Waits for an answer still being saved.
    lock_review(session, library_id)
    favour_hash_joins(session)
    source = results.album_states(library_id, file_ids=ids)
    wanted = select(source.c.file_id)
    if states is not None:
        wanted = wanted.where(source.c.state.in_(states))
    eligible = list(session.scalars(wanted))
    decision = effective_answers(library_id)
    rows = session.execute(
        select(
            File.id,
            File.current_revision_id,
            decision.c.recording_id,
            decision.c.snapshot,
            *(getattr(FileTags, name) for name in RELEASE_FIELDS),
        )
        .join(decision, (decision.c.file_id == File.id) & (decision.c.kind == "match"))
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .where(is_one_of(File.id, eligible))
        .order_by(File.id)
    )
    return [
        {
            "file_id": row.id,
            "revision_id": row.current_revision_id,
            "recording_id": str(row.recording_id),
            "observed": [getattr(row, name) for name in RELEASE_FIELDS],
            "snapshot": row.snapshot,
        }
        for row in rows
    ]


def held_releases(snapshot: Mapping[str, Any]) -> tuple[list[dict[str, Any]] | None, bool]:
    """The releases kept with an accepted match, and whether the list is whole.

    None for a list made before releases held what choosing an album needs.
    """
    releases = snapshot["releases"]
    if any("artist_ids" not in release for release in releases):
        return None, False
    searched = snapshot["source"] == "search" or snapshot.get("found_by") == "words"
    limit = results.SEARCH_LIMIT if searched else results.LOOKUP_LIMIT
    return releases, len(releases) < limit


def _album_of(gate: Gate | None, facts: Mapping[str, Any]) -> dict[str, Any]:
    """A file's album suggestion, from what is held where that is enough.

    Raises:
        _NeedsRequestError: It is not enough and there is no ``gate``.
    """
    snapshot, recording_id = facts["snapshot"], facts["recording_id"]
    artists = [part["artist_id"] for part in snapshot["artist_credit"] if part["artist_id"]]
    held, whole = held_releases(snapshot)
    fetched_at = datetime.fromisoformat(snapshot["fetched_at"])
    positions = _positions(held or [])
    releases, paged, total = held or [], False, None
    if not (held is not None and whole and albums.settles(held, artists)):
        if gate is None:
            raise _NeedsRequestError
        listed = None
        if held is None or len(held) < results.LOOKUP_LIMIT:
            reply = _taken(gate.recording(recording_id))
            found = reply.recordings[0].releases if reply.recordings else []
            positions |= _positions(found)
            fetched_at = reply.fetched_at or fetched_at
            if len(found) < results.LOOKUP_LIMIT:
                listed = found
        if listed is None:
            listed, total, fetched_at = _pages(gate, recording_id)
            paged = True
        releases = listed

    if total is None:
        releases = [_placed(release, positions) for release in releases]
        status, reason, suggestion = albums.choose(releases, artists)
    else:
        releases, status, reason, suggestion = [], "unresolved", "list_incomplete", None

    if paged and suggestion is not None and suggestion["track"] is None:
        assert gate is not None  # noqa: S101
        reply = _taken(gate.release(suggestion["id"]))
        places = [
            (disc, track)
            for listed_id, disc, track in (reply.releases[0]["tracks"] if reply.releases else [])
            if listed_id == recording_id
        ]
        if len(places) == 1:
            suggestion = suggestion | {"disc": places[0][0], "track": places[0][1]}
        else:
            status, reason = "review", "track_unclear"

    present = dict(zip(RELEASE_FIELDS, facts["observed"], strict=True))
    if status == "clear" and suggestion is not None and albums.disagrees(suggestion, present):
        status, reason = "review", "disagrees_with_file"

    def kept(release: dict[str, Any]) -> dict[str, Any]:
        return {name: release.get(name) for name in _KEPT}

    return {
        "recording_id": recording_id,
        "revision_id": facts["revision_id"],
        "status": status,
        "reason": reason,
        "observed": facts["observed"],
        "release": None if suggestion is None else kept(suggestion),
        "alternatives": [kept(r) for r in albums.alternatives(releases, artists, suggestion)],
        "release_count": len(releases) if total is None else total,
        "fetched_at": fetched_at,
    }


def _taken(reply: Reply) -> Reply:
    if reply.outcome is Outcome.PERMANENT:
        raise _RequestRefusedError
    return reply


def _pages(gate: Gate, recording_id: str) -> tuple[list[dict[str, Any]], int | None, datetime]:
    """Every release of a recording, a page at a time.

    The second value is None for a complete list, else how many the provider
    says there are (ADR-0065).
    """
    found: dict[str, dict[str, Any]] = {}
    counts: set[int] = set()
    offsets: list[int] = []
    offset = 0
    fetched: list[datetime] = []
    for _page in range(_MAX_PAGES):
        reply = _taken(gate.releases(recording_id, offset))
        offsets.append(offset)
        fetched.append(reply.fetched_at or datetime.now(UTC))
        # No count at all is the provider knowing no such recording.
        count = reply.release_count or 0
        counts.add(count)
        found.update((release["id"], release) for release in reply.releases)
        offset += len(reply.releases)
        if not reply.releases or offset >= count:
            break
    if len(counts) == 1 and len(found) == max(counts):
        return list(found.values()), None, min(fetched)
    # Kept, the next search would repeat the failure until they expired.
    gate.forget_releases(recording_id, offsets)
    return [], max(counts), min(fetched)


def _positions(releases: Sequence[Mapping[str, Any]]) -> dict[str, tuple[Any, Any]]:
    return {
        r["id"]: (r.get("disc"), r.get("track")) for r in releases if r.get("track") is not None
    }


def _placed(release: dict[str, Any], positions: Mapping[str, tuple[Any, Any]]) -> dict[str, Any]:
    """With the disc and track another answer gave for the same release."""
    release = {"disc": None, "track": None} | release
    if release["track"] is None and release["id"] in positions:
        release["disc"], release["track"] = positions[release["id"]]
    return release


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
    rejected: dict[UUID, set[str]] = {}
    for file_id, rejected_id in session.execute(
        select(MetadataDecision.file_id, MetadataDecision.recording_id).where(
            MetadataDecision.file_id.in_(ids),
            MetadataDecision.kind == "reject",
            MetadataDecision.revoked_at.is_(None),
        )
    ):
        rejected.setdefault(file_id, set()).add(str(rejected_id))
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
                "rejected": rejected.get(row.file_id, set()),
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
    provider: RecordingProvider,
    file: matching.FileFacts,
    facts: dict[str, Any],
    listener: sound.Listener | None = None,
) -> tuple[str, str, list[tuple[matching.Candidate, Any]]]:
    """Ask by identifier, then by search, stopping once something holds up.

    A file those do not settle is then asked about by sound. ``facts["sound"]``
    is set to what that came to.
    """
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
        take(_taken(reply), "search")

    asked = recording_id is not None or isrc is not None or bool(queries)
    status, reason, kept = matching.status_of([c for c, _at in judged], asked=asked)
    facts["sound"] = None
    rejected = facts.pop("rejected", set())

    def left() -> list[matching.Candidate]:
        return [c for c, _at in judged if c.recording.recording_id not in rejected]

    # A match the owner rejected settles nothing; what is stored still counts it,
    # and is judged again without it wherever it is read (``results._rejudged``).
    if listener is not None and matching.status_of(left(), asked=asked)[0] != "matched":
        answer, named = listener.listen(facts["revision_id"], facts["asked_duration_seconds"])
        facts["sound"] = answer
        _add_heard(provider, file, judged, named, rejected)
        # AcoustID having answered is a question asked, even of a file with no tags.
        asked = asked or answer in ("heard", "nothing")
        status, reason, kept = matching.status_of([c for c, _at in judged], asked=asked)
    fetched = {id(candidate): at for candidate, at in judged}
    return status, reason, [(candidate, fetched[id(candidate)]) for candidate in kept]


def _add_heard(
    provider: RecordingProvider,
    file: matching.FileFacts,
    judged: list[tuple[matching.Candidate, Any]],
    named: list[str],
    rejected: set[str],
) -> None:
    """Mark what AcoustID also names, and fetch the rest only if nothing holds up."""
    heard = set(named)

    def mark() -> None:
        judged[:] = [
            (matching.judge(file, c.recording, c.source, heard=True), at)
            if c.recording.recording_id in heard
            else (c, at)
            for c, at in judged
        ]

    mark()
    if any(
        c.verdict == "holds_up" and c.recording.recording_id not in rejected for c, _at in judged
    ):
        return
    held = {candidate.recording.recording_id for candidate, _at in judged}
    for recording_id in named:
        if recording_id in held:
            continue
        reply = provider.recording(recording_id)
        for recording in reply.recordings:
            # MusicBrainz answers for a merged recording with the one it joined.
            heard.add(recording.recording_id)
            candidate = matching.judge(file, recording, "sound", heard=True)
            judged.append((candidate, reply.fetched_at))
    mark()
