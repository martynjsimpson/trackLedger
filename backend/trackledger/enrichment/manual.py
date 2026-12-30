"""Searching by hand: what the owner typed, and what it found (ADR-0083).

The request only queues; the lookup job asks, under the same limit and switch.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import delete, func, literal, select, update
from sqlalchemy.dialects.postgresql import JSONB

from trackledger.catalogue.text import clean
from trackledger.enrichment import matching, question
from trackledger.enrichment.answers import AnswerRefusedError
from trackledger.enrichment.sound import stored_fingerprints
from trackledger.persistence.analysis import FileEvidence
from trackledger.persistence.catalogue import File, FileRevision, FileState, FileTags
from trackledger.persistence.enrichment import MetadataManualSearch
from trackledger.persistence.models import Job
from trackledger.providers.contract import Outcome

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.enrichment.sound import Listener
    from trackledger.providers.contract import RecordingProvider

__all__ = [
    "REASON_WORDS",
    "admission_lock",
    "answer_waiting",
    "close_run",
    "read_recording",
    "request",
    "stop_waiting",
]

_ID: Final = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
_SITE: Final = r"(?i:(?:https?://)?(?:(?:www|beta)\.)?musicbrainz\.org)"
#: What may follow the ID: more of the address, or what was copied along with it.
_LINK: Final = re.compile(rf"(?:{_SITE}/recording/)?({_ID})(?:[/?#.,)\s].*)?")
_OTHER_LINK: Final = re.compile(rf"{_SITE}/([a-z-]+)/.*")
_OTHER_KINDS: Final = {
    "area": "an area",
    "artist": "an artist",
    "event": "an event",
    "genre": "a genre",
    "instrument": "an instrument",
    "label": "a label",
    "place": "a place",
    "release": "a release",
    "release-group": "a release group",
    "series": "a series",
    "work": "a work",
}
_LONGEST: Final = 256
_KEPT_FOR: Final = timedelta(days=30)

REASON_WORDS: Final = {
    "nothing_found": "MusicBrainz found nothing.",
    "no_such_recording": "MusicBrainz has no recording with that ID.",
    "provider_busy": "MusicBrainz was too busy.",
    "provider_refused": "MusicBrainz refused the request.",
    "provider_off": "MusicBrainz was turned off.",
    "unreachable": "MusicBrainz could not be reached.",
    "stopped": "The search was stopped before it was asked.",
    "file_changed": "The file has changed since this search. Search again.",
    "no_fingerprint": "This track has not been checked for duplicates yet. Check for duplicates, then try again.",
    "sound_nothing": "AcoustID does not know this recording.",
    "sound_off": "Identifying by sound was turned off.",
    "sound_refused": "AcoustID refused the key.",
    "sound_unavailable": "AcoustID could not be reached or was too busy.",
    "sound_unusable": "AcoustID could not use this track's fingerprint.",
}
#: How a search by sound ends when AcoustID named nothing: ``(status, reason)``.
_UNHEARD: Final = {
    None: ("stopped", "sound_off"),
    "no_fingerprint": ("failed", "no_fingerprint"),
    "nothing": ("done", "sound_nothing"),
    "refused": ("failed", "sound_refused"),
    "unavailable": ("failed", "sound_unavailable"),
    "unusable": ("failed", "sound_unusable"),
}


def read_recording(text: str) -> str:
    """The recording ID in a pasted ID or link. The link is never opened.

    Raises:
        AnswerRefusedError: It names no recording.
    """
    text = text.strip()
    if found := _LINK.fullmatch(text):
        return str(uuid.UUID(found[1]))
    other = _OTHER_LINK.match(text)
    if other is not None and other[1] != "recording":
        kind = _OTHER_KINDS.get(other[1])
        message = (
            "That is not a recording link."
            if kind is None
            else f"That link is for {kind}. Open the track on MusicBrainz and copy the "
            "recording link."
        )
        raise AnswerRefusedError("not_a_recording", message, invalid=True)
    raise AnswerRefusedError(
        "invalid_recording", "Paste a MusicBrainz recording ID or link.", invalid=True
    )


def _typed(value: str | None) -> str:
    text = clean(value)
    if text is None or len(text) > _LONGEST:
        raise AnswerRefusedError(
            "invalid_value", "Give an artist and a title to search for.", invalid=True
        )
    return text


def request(
    session: Session,
    library_id: UUID,
    file_id: UUID,
    *,
    artist: str | None = None,
    title: str | None = None,
    recording: str | None = None,
    sound: bool = False,
    answering: bool,
) -> None:
    """Queue one search for a file. ``answering`` says a job will take it.

    The caller holds the admission lock and has checked the switch.

    Raises:
        LookupError: No such file.
        AnswerRefusedError: The words or the link cannot be used, or one is waiting.
    """
    search = MetadataManualSearch
    found = session.execute(
        select(File.current_revision_id, File.state).where(
            File.id == file_id, File.library_id == library_id
        )
    ).first()
    if found is None or found.current_revision_id is None:
        raise LookupError("No such file.")
    revision_id = found.current_revision_id
    if found.state != FileState.PRESENT.value:
        raise AnswerRefusedError(
            "file_missing", "This file is missing, so it cannot be searched for."
        )
    values: dict[str, Any]
    if sound:
        analysed = stored_fingerprints().where(FileEvidence.revision_id == revision_id)
        seconds = session.scalar(
            select(FileRevision.duration_seconds).where(FileRevision.id == revision_id)
        )
        if not seconds or session.execute(analysed).first() is None:
            raise AnswerRefusedError("no_fingerprint", REASON_WORDS["no_fingerprint"])
        values = {"kind": "sound"}
    elif recording is None:
        values = {"kind": "words", "artist": _typed(artist), "title": _typed(title)}
    else:
        values = {"kind": "recording", "recording_id": uuid.UUID(read_recording(recording))}
    waiting = (search.file_id == file_id, search.status == "waiting")
    if session.scalar(select(search.id).where(*waiting)) is not None:
        if answering:
            raise AnswerRefusedError("already_waiting", "A search for this track is waiting.")
        # Left by a job that never ran.
        session.execute(
            update(search)
            .where(*waiting)
            .values(status="stopped", reason="stopped", answered_at=func.clock_timestamp())
        )
    session.add(
        search(
            library_id=library_id,
            file_id=file_id,
            revision_id=revision_id,
            status="waiting",
            requested_at=func.clock_timestamp(),
            **values,
        )
    )
    session.flush()


def admission_lock(session: Session, library_id: UUID) -> None:
    """Held while a lookup is queued, and while one ends (until the transaction does)."""
    key = func.hashtextextended(f"metadata-lookup:{library_id}", 0)
    session.execute(select(func.pg_advisory_xact_lock(key)))


def close_run(
    factory: sessionmaker[Session],
    gate: RecordingProvider,
    library_id: UUID,
    job_id: UUID,
    listener: Listener | None = None,
) -> None:
    """Answer what is waiting, then say the job will take no more."""
    search = MetadataManualSearch
    while True:
        answer_waiting(factory, gate, library_id, listener)
        with factory.begin() as session:
            admission_lock(session, library_id)
            more = session.scalar(
                select(search.id)
                .where(search.library_id == library_id, search.status == "waiting")
                .limit(1)
            )
            if more is None:
                session.execute(
                    update(Job)
                    .where(Job.id == job_id)
                    .values(payload=Job.payload.op("||")(literal({"closed": True}, JSONB)))
                )
                return


def stop_waiting(factory: sessionmaker[Session], library_id: UUID, reason: str) -> None:
    """The run is ending without them; the owner can try again."""
    search = MetadataManualSearch
    with factory.begin() as session:
        session.execute(
            update(search)
            .where(search.library_id == library_id, search.status == "waiting")
            .values(status="stopped", reason=reason, answered_at=func.clock_timestamp())
        )


def answer_waiting(
    factory: sessionmaker[Session],
    gate: RecordingProvider,
    library_id: UUID,
    listener: Listener | None = None,
) -> None:
    """Ask every search that is waiting, oldest first."""
    search = MetadataManualSearch
    while True:
        with factory() as session:
            found = session.execute(
                select(
                    search.id,
                    search.file_id,
                    search.revision_id,
                    search.kind,
                    search.artist,
                    search.title,
                    search.recording_id,
                    File.relative_path,
                    FileRevision.duration_seconds,
                    FileTags.artist.label("file_artist"),
                    FileTags.title.label("file_title"),
                )
                .join(File, File.id == search.file_id)
                .outerjoin(FileRevision, FileRevision.id == search.revision_id)
                .outerjoin(FileTags, FileTags.revision_id == search.revision_id)
                .where(search.library_id == library_id, search.status == "waiting")
                .order_by(search.requested_at, search.id)
                .limit(1)
            ).first()
        if found is None:
            return
        status, reason, candidates = _ask(gate, listener, found)
        with factory.begin() as session:
            session.execute(
                update(search)
                .where(search.id == found.id, search.status == "waiting")
                .values(
                    status=status,
                    reason=reason,
                    candidates=candidates,
                    answered_at=func.clock_timestamp(),
                )
            )
            _prune(session, found.file_id)


def _prune(session: Session, file_id: UUID) -> None:
    """Keep a file's newest search and those still recent."""
    search = MetadataManualSearch
    newest = (
        select(search.id)
        .where(search.file_id == file_id)
        .order_by(search.requested_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    session.execute(
        delete(search)
        .where(
            search.file_id == file_id,
            search.id != newest,
            search.requested_at < func.now() - _KEPT_FOR,
        )
        .execution_options(synchronize_session=False)
    )


def _ask(
    gate: RecordingProvider, listener: Listener | None, asked: Any
) -> tuple[str, str | None, list[dict[str, Any]]]:
    """``(status, reason, candidates)`` for one search."""
    seconds = asked.duration_seconds
    if asked.kind == "sound":
        return _ask_by_sound(gate, listener, asked)
    if asked.kind == "recording":
        reply = gate.recording(str(asked.recording_id))
        source = "recording_id"
        file = matching.FileFacts(asked.file_artist, asked.file_title, seconds, asked.relative_path)
    else:
        source = "search"
        # Compared with what was typed: the tags may be why the owner is searching.
        file = matching.FileFacts(asked.artist, asked.title, seconds, asked.relative_path)
        queries = list(question.search_queries(asked.artist, asked.title, seconds))
        if seconds:
            queries += question.search_queries(asked.artist, asked.title, None)
        if not queries:
            return "done", "nothing_found", []
        reply = gate.search(queries[0])
        for query in queries[1:]:
            if reply.outcome is Outcome.PERMANENT or reply.recordings:
                break
            reply = gate.search(query)
    if reply.outcome is Outcome.PERMANENT:
        return "failed", "provider_refused", []
    if not reply.recordings:
        reason = "no_such_recording" if source == "recording_id" else "nothing_found"
        return "done", reason, []
    judged = [
        (matching.judge(file, recording, source), reply.fetched_at)
        for recording in reply.recordings
    ]
    return "done", None, _stored(judged)


def _ask_by_sound(
    gate: RecordingProvider, listener: Listener | None, asked: Any
) -> tuple[str, str | None, list[dict[str, Any]]]:
    seconds = asked.duration_seconds
    answer, named = (None, []) if listener is None else listener.asked(asked.revision_id, seconds)
    if answer != "heard":
        return *_UNHEARD[answer], []
    file = matching.FileFacts(asked.file_artist, asked.file_title, seconds, asked.relative_path)
    judged: list[tuple[matching.Candidate, datetime | None]] = []
    for recording_id in named:
        reply = gate.recording(recording_id)
        judged.extend(
            (matching.judge(file, recording, "sound", heard=True), reply.fetched_at)
            for recording in reply.recordings
        )
    if not judged:
        return "done", "nothing_found", []
    return "done", None, _stored(judged)


def _stored(judged: list[tuple[matching.Candidate, datetime | None]]) -> list[dict[str, Any]]:
    """The candidates as a search keeps them, best first."""
    _status, _reason, best = matching.status_of([c for c, _at in judged], asked=True)
    fetched = {id(candidate): at or datetime.now(UTC) for candidate, at in judged}
    return [
        {
            "provider": "musicbrainz",
            "recording_id": c.recording.recording_id,
            "title": c.recording.title,
            "version": matching.candidate_version(c.recording),
            "artist_credit": c.recording.artist_credit,
            "length_ms": c.recording.length_ms,
            "isrcs": c.recording.isrcs,
            "releases": c.recording.releases,
            "source": c.source,
            "comparison": c.comparison,
            "verdict": c.verdict,
            "heard": c.heard,
            "fetched_at": fetched[id(c)].isoformat(),
        }
        for c in best
    ]
