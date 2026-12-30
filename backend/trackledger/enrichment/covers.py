"""Which tracks want a cover, and what a file and its chosen release have (ADR-0096, ADR-0100)."""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import and_, case, cast, false, func, literal, or_, select
from sqlalchemy.dialects.postgresql import JSONPATH

from trackledger.enrichment.effective import effective_answers
from trackledger.enrichment.pictures import FRONT, Picture, front_of
from trackledger.persistence.catalogue import (
    Asset,
    File,
    FileArtwork,
    FileKind,
    FileRevision,
    FileState,
    FileTags,
    ParseStatus,
)
from trackledger.persistence.enrichment import MetadataRule, ReleaseCover
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionStatus,
    ActionType,
    Verdict,
)
from trackledger.planning.conflicts import favour_hash_joins, is_one_of
from trackledger.providers.coverart import CoverArtArchive
from trackledger.providers.musicbrainz import release_url

if TYPE_CHECKING:
    from collections.abc import Collection
    from uuid import UUID

    from sqlalchemy.orm import Session
    from sqlalchemy.sql.selectable import CTE

__all__ = [
    "COVER_PROVIDER",
    "REASON_WORDS",
    "CoverState",
    "cover_counts",
    "cover_states",
    "file_cover",
    "pictures_of",
    "reason_text",
    "without_release",
]

COVER_PROVIDER: Final = CoverArtArchive.key


class CoverState(StrEnum):
    TO_FIND = "to_find"
    READY = "ready"
    NOT_FOUND = "not_found"
    FAILED = "failed"
    COPY_OFFERS = "copy_offers"
    HAS_COVER = "has_cover"
    ANSWERED = "answered"
    NEEDS_ANOTHER_LOOK = "needs_another_look"


_NOT_FOUND_WORDS: Final = "The archive has no front cover for this release."
REASON_WORDS: Final[dict[str, str]] = {
    "too_large": "The image was too large.",
    "too_many_pixels": "The image was too large.",
    "not_an_image": "What arrived was not a usable picture.",
    "elsewhere": "The archive pointed somewhere TrackLedger does not trust.",
    "other_release": "The archive pointed somewhere TrackLedger does not trust.",
    "not_served": "The archive has a cover but could not supply it.",
    "unavailable": "The archive did not answer.",
    "not_stored": "The image could not be saved. Check the assets folder.",
}
_STRENGTH_WORDS: Final = {
    "named": "Found by a code in the file.",
    "agrees": "Artist, title, version and length all agree.",
    "partly": "The artist agrees only in part.",
}


def reason_text(state: str, reason: str | None) -> str | None:
    if state == CoverState.NOT_FOUND:
        return _NOT_FOUND_WORDS
    return REASON_WORDS.get(reason or "") if state == CoverState.FAILED else None


def _tracks(library_id: UUID) -> tuple[Any, ...]:
    return (
        File.library_id == library_id,
        File.state == FileState.PRESENT.value,
        File.kind == FileKind.AUDIO_SUPPORTED.value,
    )


def _proposals(library_id: UUID, file_ids: list[UUID] | None) -> CTE:
    """``(file_id, removed, offered)``: a proposed removal, or a picture from a copy."""
    removal = Action.type == ActionType.QUARANTINE_FILE.value
    statement = (
        select(
            Action.target_file_id.label("file_id"),
            func.bool_or(removal).label("removed"),
            func.bool_or(~removal).label("offered"),
        )
        .outerjoin(
            ActionDecision,
            and_(ActionDecision.action_id == Action.id, ActionDecision.revoked_at.is_(None)),
        )
        .where(
            Action.library_id == library_id,
            Action.status == ActionStatus.PROPOSED.value,
            ActionDecision.verdict.is_distinct_from(Verdict.REJECTED.value),
            or_(
                removal,
                # Only a proposal from a copy names the copies it rests on.
                and_(
                    Action.type == ActionType.SET_ARTWORK.value,
                    Action.evidence.has_key("group_keys"),
                ),
            ),
        )
        .group_by(Action.target_file_id)
    )
    if file_ids is not None:
        statement = statement.where(is_one_of(Action.target_file_id, file_ids))
    return statement.cte().prefix_with("MATERIALIZED")


def cover_states(library_id: UUID, *, file_ids: list[UUID] | None = None) -> CTE:
    """Tracks whose chosen release is settled, and where each stands with its cover.

    ``file_id, revision_id, release_id, recording_id, state, reason, asset_sha256``;
    the last two are what the archive gave for the release. Tracks proposed for
    removal are left out. Call ``favour_hash_joins`` before reading it (ADR-0040).
    """
    answers = effective_answers(library_id)
    wanted = select(answers)
    if file_ids is not None:
        wanted = wanted.where(is_one_of(answers.c.file_id, file_ids))
    answered = wanted.cte().prefix_with("MATERIALIZED")
    match, album, cover = answered.alias(), answered.alias(), answered.alias()
    other = _proposals(library_id, file_ids)
    pictured = select(FileArtwork.revision_id).distinct()
    if file_ids is not None:
        pictured = pictured.join(File, File.current_revision_id == FileArtwork.revision_id).where(
            is_one_of(File.id, file_ids)
        )
    with_picture = pictured.cte().prefix_with("MATERIALIZED")
    # A picture in the file that could not be stored.
    unread = FileTags.raw_frames.contains([{"kind": "picture"}])
    found = ReleaseCover
    looked_at = and_(
        cover.c.file_id.is_not(None),
        ~cover.c.locked,
        or_(
            cover.c.revision_id != File.current_revision_id,
            and_(
                cover.c.asset_sha256.is_not(None),
                or_(
                    cover.c.release_id != album.c.release_id,
                    cover.c.recording_id != album.c.recording_id,
                ),
            ),
        ),
    )
    state = case(
        (looked_at, CoverState.NEEDS_ANOTHER_LOOK.value),
        (cover.c.file_id.is_not(None), CoverState.ANSWERED.value),
        (
            or_(
                with_picture.c.revision_id.is_not(None),
                func.coalesce(unread, false()),
                FileRevision.parse_status != ParseStatus.OK.value,
            ),
            CoverState.HAS_COVER.value,
        ),
        (other.c.offered, CoverState.COPY_OFFERS.value),
        (found.outcome == "found", CoverState.READY.value),
        (found.outcome == "failed", CoverState.FAILED.value),
        (found.expires_at > func.now(), CoverState.NOT_FOUND.value),
        else_=CoverState.TO_FIND.value,
    )
    statement = (
        select(
            File.id.label("file_id"),
            File.current_revision_id.label("revision_id"),
            album.c.release_id,
            album.c.recording_id,
            state.label("state"),
            found.reason,
            found.asset_sha256,
        )
        .join(FileRevision, FileRevision.id == File.current_revision_id)
        .join(
            match,
            and_(
                match.c.file_id == File.id,
                match.c.kind == "match",
                match.c.revision_id == File.current_revision_id,
            ),
        )
        .join(
            album,
            and_(
                album.c.file_id == File.id,
                album.c.kind == "album",
                album.c.release_id.is_not(None),
                album.c.revision_id == File.current_revision_id,
                album.c.recording_id == match.c.recording_id,
            ),
        )
        .outerjoin(cover, and_(cover.c.file_id == File.id, cover.c.kind == "cover"))
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .outerjoin(with_picture, with_picture.c.revision_id == File.current_revision_id)
        .outerjoin(other, other.c.file_id == File.id)
        .outerjoin(
            found,
            and_(found.provider == COVER_PROVIDER, found.release_id == album.c.release_id),
        )
        .where(*_tracks(library_id), other.c.removed.is_not(True))
    )
    if file_ids is not None:
        statement = statement.where(is_one_of(File.id, file_ids))
    return statement.cte("cover_state")


def cover_counts(session: Session, library_id: UUID) -> dict[str, int]:
    favour_hash_joins(session)
    source = cover_states(library_id)
    found: dict[str, int] = dict(
        session.execute(select(source.c.state, func.count()).group_by(source.c.state)).all()
    )
    return {state.value: found.get(state.value, 0) for state in CoverState}


def without_release(session: Session, library_id: UUID) -> int:
    """Tracks with no picture and no chosen release, so nothing is looked for."""
    favour_hash_joins(session)
    source = cover_states(library_id)
    other = _proposals(library_id, None)
    pictured = select(FileArtwork.revision_id).distinct().cte().prefix_with("MATERIALIZED")
    count = session.scalar(
        select(func.count())
        .select_from(File)
        .join(FileRevision, FileRevision.id == File.current_revision_id)
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .outerjoin(pictured, pictured.c.revision_id == File.current_revision_id)
        .outerjoin(source, source.c.file_id == File.id)
        .outerjoin(other, other.c.file_id == File.id)
        .where(
            *_tracks(library_id),
            FileRevision.parse_status == ParseStatus.OK.value,
            pictured.c.revision_id.is_(None),
            ~func.coalesce(FileTags.raw_frames.contains([{"kind": "picture"}]), false()),
            source.c.file_id.is_(None),
            other.c.removed.is_not(True),
        )
    )
    return count or 0


def pictures_of(
    session: Session, revision_ids: Collection[UUID]
) -> dict[UUID, tuple[list[Picture], bool]]:
    """``(pictures, readable)`` for each revision; a picture not stored has no hash."""
    ids = list(revision_ids)
    declared = func.jsonb_array_length(
        func.jsonb_path_query_array(
            FileTags.raw_frames, cast(literal('$[*] ? (@.kind == "picture")'), JSONPATH)
        )
    )
    stored: dict[UUID, list[Picture]] = {revision_id: [] for revision_id in ids}
    for row in session.execute(
        select(
            FileArtwork.revision_id,
            FileArtwork.asset_sha256,
            FileArtwork.picture_type,
            FileArtwork.position,
            Asset.width,
            Asset.height,
        )
        .join(Asset, Asset.sha256 == FileArtwork.asset_sha256)
        .where(is_one_of(FileArtwork.revision_id, ids))
        .order_by(FileArtwork.revision_id, FileArtwork.position)
    ):
        stored[row.revision_id].append(
            Picture(row.asset_sha256, row.picture_type, row.position, row.width, row.height)
        )
    found = {}
    for row in session.execute(
        select(FileRevision.id, FileRevision.parse_status, declared.label("declared"))
        .outerjoin(FileTags, FileTags.revision_id == FileRevision.id)
        .where(is_one_of(FileRevision.id, ids))
    ):
        pictures = stored[row.id]
        pictures += [Picture(None)] * max(0, (row.declared or 0) - len(pictures))
        found[row.id] = (pictures, row.parse_status == ParseStatus.OK.value)
    return found


def _sure(session: Session, album: Any, match: Any) -> str:
    if album.rule_id is not None:
        name = session.get_one(MetadataRule, album.rule_id).name
        said = f"Your rule {name} chose this release."
    elif album.source == "bulk":
        said = "You accepted this release with others."
    else:
        said = "You chose this release."
    snapshot = match.snapshot or {}
    source, artist = snapshot.get("source"), (snapshot.get("comparison") or {}).get("artist")
    strength = None
    if source in ("isrc", "recording_id"):
        strength = "named"
    elif source in ("search", "sound") and artist in ("agrees", "partly"):
        strength = artist
    return said if strength is None else f"{said} {_STRENGTH_WORDS[strength]}"


def _unexpired(session: Session, held: ReleaseCover) -> bool:
    now = session.scalar(select(func.now()))
    return held.outcome == "not_found" and bool(now and held.expires_at and held.expires_at > now)


def _why(
    session: Session, choice: str, answer: Any, match: Any, album: Any, revision_id: UUID
) -> str | None:
    """Why a cover answer no longer counts. A changed release outweighs a changed file."""
    if choice == "keep":
        return None
    if choice == "use":
        # The release is compared whatever revision it was chosen for, so that a
        # file change alone is not reported as a change of release.
        chosen = (None, None) if album is None else (album.release_id, album.recording_id)
        if (
            chosen != (answer.release_id, answer.recording_id)
            or match is None
            or match.recording_id != answer.recording_id
        ):
            return "release_changed"
        held = session.get(ReleaseCover, (COVER_PROVIDER, answer.release_id))
        if held is None or held.asset_sha256 != answer.asset_sha256:
            return "release_changed"
    return None if answer.revision_id == revision_id else "file_changed"


def file_cover(session: Session, library_id: UUID, file_id: UUID) -> dict[str, Any] | None:
    """One file's cover: what it holds, what was found and what was answered."""
    favour_hash_joins(session)
    file = session.scalar(select(File).where(File.id == file_id, *_tracks(library_id)))
    if file is None or file.current_revision_id is None:
        return None
    revision_id = file.current_revision_id
    pictures, readable = pictures_of(session, [revision_id])[revision_id]
    front, picture = front_of(pictures, readable=readable)

    states = cover_states(library_id, file_ids=[file_id])
    state = session.scalar(select(states.c.state))
    answered = effective_answers(library_id)
    answers = {
        row.kind: row
        for row in session.execute(
            select(answered).where(
                answered.c.file_id == file_id, answered.c.kind.in_(("match", "album", "cover"))
            )
        )
    }
    match, album, answer = answers.get("match"), answers.get("album"), answers.get("cover")
    settled = (
        match is not None
        and album is not None
        and album.release_id is not None
        and album.revision_id == match.revision_id == revision_id
        and album.recording_id == match.recording_id
    )
    release = sure = found = reason = None
    if settled:
        assert match is not None and album is not None  # noqa: S101
        release = {
            "id": str(album.release_id),
            "title": album.snapshot["title"],
            "credit": album.snapshot["credit"],
            "url": release_url(album.release_id),
        }
        sure = _sure(session, album, match)
        held = session.get(ReleaseCover, (COVER_PROVIDER, album.release_id), populate_existing=True)
        if held is not None:
            if held.outcome == "failed":
                reason = reason_text(CoverState.FAILED, held.reason)
            elif _unexpired(session, held):
                reason = _NOT_FOUND_WORDS
            if held.asset_sha256 is not None:
                asset = session.get_one(Asset, held.asset_sha256)
                found = {
                    "asset_sha256": asset.sha256,
                    "width": asset.width,
                    "height": asset.height,
                    "size_bytes": asset.size_bytes,
                    "fetched_at": held.fetched_at,
                }
    described = None
    if answer is not None:
        choice = "keep" if answer.locked else "use" if answer.asset_sha256 else "remove"
        why = _why(session, choice, answer, match, album, revision_id)
        described = {"id": str(answer.id), "choice": choice, "current": why is None, "why": why}
    proposal_id = session.scalar(
        select(Action.id)
        .where(
            Action.library_id == library_id,
            Action.target_file_id == file_id,
            Action.type == ActionType.SET_ARTWORK.value,
            Action.status == ActionStatus.PROPOSED.value,
        )
        .order_by(Action.id)
        .limit(1)
    )
    return {
        "state": state,
        "front": front,
        "pictures": [
            {
                "asset_sha256": p.asset_sha256,
                "width": p.width,
                "height": p.height,
                "front": p == picture if front == "one" else p.picture_type == FRONT,
            }
            for p in pictures
        ],
        "release": release,
        "sure": sure,
        "found": found,
        "reason_text": reason,
        "answer": described,
        "can": {
            "use": found is not None
            and front != "unclear"
            and all(p.asset_sha256 != found["asset_sha256"] for p in pictures),
            "keep": True,
            "remove": front == "one",
        },
        "proposal_id": None if proposal_id is None else str(proposal_id),
    }
