"""The owner's answers about matches and albums: record, undo, re-confirm and bulk accept.

Every write takes the review lock first and ends the answer it replaces rather
than changing it (ADR-0059). Callers own the transaction.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import (
    String,
    Uuid,
    and_,
    case,
    cast,
    column,
    delete,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB

from trackledger.analysis.declines import declined_for, same
from trackledger.analysis.review import lock_review
from trackledger.catalogue.text import clean, column_limit
from trackledger.enrichment import results
from trackledger.enrichment.albums import (
    ALBUM_RULES_VERSION,
    agrees,
    unchanged,
    valid_album,
    values_of,
)
from trackledger.enrichment.covers import COVER_PROVIDER, CoverState, cover_states, pictures_of
from trackledger.enrichment.effective import effective_answers, strength_of
from trackledger.enrichment.matching import compared, credit
from trackledger.enrichment.pictures import front_of
from trackledger.persistence.catalogue import Asset, File, FileTags
from trackledger.persistence.enrichment import (
    MetadataAcceptPreview,
    MetadataAcceptPreviewItem,
    MetadataAlbum,
    MetadataCandidate,
    MetadataDecision,
    MetadataManualSearch,
    MetadataResult,
    ReleaseCover,
)
from trackledger.planning import portable
from trackledger.planning.conflicts import favour_hash_joins, is_one_of
from trackledger.planning.rules import RELEASE_FIELDS
from trackledger.providers.musicbrainz import recording_url, release_url

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from uuid import UUID

    from sqlalchemy import Select
    from sqlalchemy.orm import Session

__all__ = [
    "SKIP_MEANING",
    "AnswerRefusedError",
    "accept",
    "album_fields",
    "album_snapshot",
    "answered_fields",
    "candidate_snapshot",
    "choose_album",
    "compared",
    "confirm_preview",
    "create_album_preview",
    "create_cover_preview",
    "create_preview",
    "fits_column",
    "keep_cover",
    "leave_out",
    "lock",
    "no_match",
    "prune_accept_previews",
    "reject",
    "remove_cover",
    "settled_fields",
    "still_right",
    "type_value",
    "undo",
    "use_cover",
]

PREVIEW_LIFETIME: Final = timedelta(minutes=30)

#: Why a bulk acceptance left a track alone, in the order they are checked.
SKIP_MEANING: Final[dict[str, str]] = {
    "file_changed": "The file has changed.",
    "already_answered": "You have already answered for this track.",
    "no_longer_matched": "This is no longer the one match for the track.",
    "has_album": "The track already has an album.",
    "album_appeared": "The track has an album now.",
    "field_locked": "A field that would change is locked.",
    "typed_disagrees": "You typed a value that does not agree with the release.",
    "suggestion_changed": "This is no longer the suggested album.",
    "rule_accepted": "A rule has accepted this track since the preview.",
    "match_changed": "What is offered for this track has changed since the preview.",
    "cover_appeared": "The track has a cover now.",
    "cover_changed": "The cover or the chosen release has changed since the preview.",
    "copy_offers_cover": "A copy offers a cover for this track.",
    "cover_declined": "You declined this image for this track.",
}

_PREVIEW_ITEM: Final = ("file_id", "position", "revision_id", "recording_id")

_RESPELLABLE: Final = ("artist", "title")
_STRENGTHS: Final = (None, "partly", "agrees", "named")
_YEAR: Final = re.compile(r"\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?)?")
_NUMBER_OF: Final = re.compile(r"\d+(/\d+)?")
_DECIMAL: Final = re.compile(r"\d+(\.\d+)?")


class AnswerRefusedError(Exception):
    """Nothing was written. ``invalid`` marks a value that could never be accepted."""

    def __init__(self, code: str, message: str, *, invalid: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.invalid = invalid


def _checked_revision(session: Session, library_id: UUID, file_id: UUID, revision_id: UUID) -> None:
    lock_review(session, library_id)
    row = session.execute(
        select(File.current_revision_id).where(File.id == file_id, File.library_id == library_id)
    ).first()
    if row is None:
        raise LookupError("No such file.")
    if row.current_revision_id != revision_id:
        raise AnswerRefusedError("file_changed", "The file has changed. Look at it again.")


def _active(session: Session, file_id: UUID, kind: str, subject: str = "") -> Any:
    return session.scalar(
        select(MetadataDecision)
        .where(
            MetadataDecision.file_id == file_id,
            MetadataDecision.kind == kind,
            MetadataDecision.subject == subject,
            MetadataDecision.revoked_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )


def _end(session: Session, decision: MetadataDecision, reason: str) -> None:
    decision.revoked_at = func.clock_timestamp()
    decision.revoke_reason = reason
    # Before any insert: one active answer per slot.
    session.flush()


def _record(
    session: Session,
    library_id: UUID,
    file_id: UUID,
    revision_id: UUID,
    kind: str,
    *,
    subject: str = "",
    **values: Any,
) -> None:
    """Replace the answer in this slot. The same answer again changes nothing."""
    previous = _active(session, file_id, kind, subject)
    compared_by = ("recording_id", "release_id", "asset_sha256", "value", "locked", "fields")
    values = dict.fromkeys(compared_by) | {"locked": False, "fields": []} | values
    if previous is not None:
        if previous.revision_id == revision_id and all(
            getattr(previous, name) == values[name] for name in compared_by
        ):
            return
        _end(session, previous, "replaced")
    session.add(
        MetadataDecision(
            library_id=library_id,
            file_id=file_id,
            revision_id=revision_id,
            kind=kind,
            subject=subject,
            source="owner",
            # After the lock, unlike now(): a simulation compares against it.
            decided_at=func.clock_timestamp(),
            **values,
        )
    )
    session.flush()


def _end_album(session: Session, file_id: UUID, recording_id: UUID | None) -> None:
    """An album was chosen for one recording, so it ends with any other (ADR-0068)."""
    album = _active(session, file_id, "album")
    if album is not None and album.recording_id != recording_id:
        _end(session, album, "replaced")


def candidate_snapshot() -> Any:
    """A candidate as it was shown, built from its row."""
    candidate = MetadataCandidate
    names = (
        "title",
        "version",
        "artist_credit",
        "length_ms",
        "isrcs",
        "releases",
        "source",
        "fetched_at",
        "comparison",
    )
    pairs: list[Any] = [
        item for name in names for item in (literal(name), getattr(candidate, name))
    ]
    url = func.concat(literal(recording_url("")), cast(candidate.recording_id, String))
    return func.jsonb_build_object(*pairs, literal("url"), url)


def _gone() -> AnswerRefusedError:
    return AnswerRefusedError("candidate_gone", "That match is no longer offered.")


def _offered(session: Session, file_id: UUID, recording_id: UUID) -> Any:
    """``(candidate, snapshot)`` of the last lookup, or None."""
    return session.execute(
        select(MetadataCandidate, candidate_snapshot().label("snapshot")).where(
            MetadataCandidate.file_id == file_id,
            MetadataCandidate.recording_id == recording_id,
        )
    ).first()


def _candidate(session: Session, file_id: UUID, recording_id: UUID) -> Any:
    found = _offered(session, file_id, recording_id)
    if found is None:
        raise _gone()
    return found


def _searched(
    session: Session, file_id: UUID, revision_id: UUID, recording_id: UUID
) -> tuple[str, dict[str, Any]] | None:
    """``(provider, snapshot)`` from the newest answered search by hand (ADR-0083)."""
    search = session.scalar(
        select(MetadataManualSearch)
        .where(MetadataManualSearch.file_id == file_id, MetadataManualSearch.status == "done")
        .order_by(MetadataManualSearch.requested_at.desc())
        .limit(1)
    )
    if search is None or search.revision_id != revision_id:
        return None
    names = (
        "title",
        "version",
        "artist_credit",
        "length_ms",
        "isrcs",
        "releases",
        "fetched_at",
        "comparison",
    )
    for found in search.candidates:
        if found["recording_id"] == str(recording_id):
            snapshot = {name: found[name] for name in names} | {
                "source": "manual",
                "found_by": search.kind,
                "url": recording_url(recording_id),
            }
            return found["provider"], snapshot
    return None


def _locked_fields(session: Session, file_id: UUID) -> set[str]:
    return set(
        session.scalars(
            select(MetadataDecision.subject).where(
                MetadataDecision.file_id == file_id,
                MetadataDecision.kind == "field",
                MetadataDecision.locked,
                MetadataDecision.revoked_at.is_(None),
            )
        )
    )


def fits_column(name: str, value: str) -> bool:
    limit = column_limit(FileTags, name)
    return limit is None or len(value) < limit


def accept(
    session: Session,
    library_id: UUID,
    file_id: UUID,
    revision_id: UUID,
    recording_id: UUID,
    chosen: Mapping[str, str],
) -> None:
    """``chosen`` maps ``artist`` and ``title`` to ``fill`` or ``replace``."""
    _checked_revision(session, library_id, file_id, revision_id)
    result = session.get(MetadataResult, file_id)
    out_of_date = result is not None and result.revision_id != revision_id
    looked_up = None if out_of_date else _offered(session, file_id, recording_id)
    searched = None
    if looked_up is None:
        searched = _searched(session, file_id, revision_id, recording_id)
    if looked_up is not None:
        found, snapshot = looked_up
        provider, title, artist_credit = found.provider, found.title, found.artist_credit
    elif searched is not None:
        provider, snapshot = searched
        title, artist_credit = snapshot["title"], snapshot["artist_credit"]
    elif out_of_date:
        raise AnswerRefusedError(
            "result_out_of_date", "The file has changed since the lookup. Look it up again."
        )
    else:
        raise _gone()
    if _locked_fields(session, file_id) & set(chosen):
        raise AnswerRefusedError("field_locked", "That field is locked.")
    offered = {"artist": credit(artist_credit), "title": title}
    fields = []
    for name in _RESPELLABLE:
        value = clean(offered[name])
        if name not in chosen or value is None:
            continue
        if not fits_column(name, value):
            raise AnswerRefusedError("too_long", f"The {name} is too long.", invalid=True)
        fields.append({"field": name, "value": value, "replace": chosen[name] == "replace"})
    rejection = _active(session, file_id, "reject", str(recording_id))
    if rejection is not None:
        _end(session, rejection, "replaced")
    _end_album(session, file_id, recording_id)
    _record(
        session,
        library_id,
        file_id,
        revision_id,
        "match",
        provider=provider,
        recording_id=recording_id,
        fields=fields,
        snapshot=snapshot,
    )


def reject(
    session: Session,
    library_id: UUID,
    file_id: UUID,
    revision_id: UUID,
    recording_id: UUID,
) -> None:
    _checked_revision(session, library_id, file_id, revision_id)
    found, snapshot = _candidate(session, file_id, recording_id)
    # An album goes with the match it was chosen for, whoever accepted that.
    accepted = _effective(session, library_id, file_id, "match")
    if accepted is not None and accepted.recording_id == recording_id:
        _end_album(session, file_id, None)
    acceptance = _active(session, file_id, "match")
    if acceptance is not None and acceptance.recording_id == recording_id:
        _end(session, acceptance, "replaced")
    _record(
        session,
        library_id,
        file_id,
        revision_id,
        "reject",
        subject=str(recording_id),
        provider=found.provider,
        recording_id=recording_id,
        snapshot=snapshot,
    )


def no_match(session: Session, library_id: UUID, file_id: UUID, revision_id: UUID) -> None:
    """None of these."""
    _checked_revision(session, library_id, file_id, revision_id)
    _end_album(session, file_id, None)
    _record(session, library_id, file_id, revision_id, "match")


def _value(name: str, text: str) -> str:
    value = clean(text)
    if value is None:
        raise AnswerRefusedError("invalid_value", "A value cannot be blank.", invalid=True)
    if not fits_column(name, value):
        raise AnswerRefusedError("too_long", "That value is too long.", invalid=True)
    wrong = None
    if name == "year" and not _YEAR.fullmatch(value):
        wrong = "Write a year as YYYY, YYYY-MM or YYYY-MM-DD."
    elif name in ("track_number", "disc_number") and not _NUMBER_OF.fullmatch(value):
        wrong = "Write a number, or a number of a total such as 3/12."
    elif name == "bpm" and not (_DECIMAL.fullmatch(value) and float(value) > 0):
        wrong = "Write a number above zero."
    if wrong is not None:
        raise AnswerRefusedError("invalid_value", wrong, invalid=True)
    return value


def type_value(
    session: Session,
    library_id: UUID,
    file_id: UUID,
    revision_id: UUID,
    name: str,
    text: str,
) -> None:
    _checked_revision(session, library_id, file_id, revision_id)
    value = _value(name, text)
    path, versions = session.execute(
        select(File.relative_path, FileTags.tag_versions)
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .where(File.id == file_id)
    ).one()
    if not portable.fits(path, name, value, versions or ()):
        raise AnswerRefusedError(
            "does_not_fit_format", portable.refusal(path, name, value), invalid=True
        )
    _record(session, library_id, file_id, revision_id, "field", subject=name, value=value)


def lock(session: Session, library_id: UUID, file_id: UUID, revision_id: UUID, name: str) -> None:
    _checked_revision(session, library_id, file_id, revision_id)
    _record(session, library_id, file_id, revision_id, "field", subject=name, locked=True)


def _named(session: Session, library_id: UUID, file_id: UUID, decision_id: UUID) -> Any:
    decision = session.get(MetadataDecision, decision_id, populate_existing=True)
    if decision is None or (decision.library_id, decision.file_id) != (library_id, file_id):
        raise LookupError("No such answer.")
    if decision.revoked_at is not None:
        raise AnswerRefusedError("not_active", "That answer has already been withdrawn.")
    return decision


def undo(session: Session, library_id: UUID, file_id: UUID, decision_id: UUID) -> None:
    """Withdraw an answer. What it had replaced does not come back."""
    lock_review(session, library_id)
    decision = _named(session, library_id, file_id, decision_id)
    _end(session, decision, "owner_revoked")
    if decision.kind == "match":
        _end_album(session, file_id, None)


def still_right(
    session: Session,
    library_id: UUID,
    file_id: UUID,
    decision_id: UUID,
    revision_id: UUID,
) -> None:
    """Give the same answer again for the file as it is now."""
    _checked_revision(session, library_id, file_id, revision_id)
    decision = _named(session, library_id, file_id, decision_id)
    fields = decision.fields
    if decision.kind == "cover":
        if decision.locked:
            raise AnswerRefusedError("not_confirmable", "That answer cannot be confirmed again.")
        if decision.asset_sha256 is None:
            remove_cover(session, library_id, file_id, revision_id)
        else:
            # ``use_cover`` checks the release and image; the same release chosen
            # for another recording is a change too.
            match = _effective(session, library_id, file_id, "match")
            if match is None or match.recording_id != decision.recording_id:
                raise _release_changed()
            use_cover(
                session,
                library_id,
                file_id,
                revision_id,
                decision.release_id,
                decision.asset_sha256,
            )
        return
    if decision.kind == "album":
        _accepted_match(session, library_id, file_id, revision_id, decision.recording_id)
        if decision.release_id is not None:
            fields = _same_release_again(session, decision, revision_id)
    elif decision.value is None and (decision.kind != "match" or decision.recording_id is None):
        raise AnswerRefusedError("not_confirmable", "That answer cannot be confirmed again.")
    _record(
        session,
        library_id,
        file_id,
        revision_id,
        decision.kind,
        subject=decision.subject,
        provider=decision.provider,
        recording_id=decision.recording_id,
        release_id=decision.release_id,
        value=decision.value,
        fields=fields,
        snapshot=decision.snapshot,
    )


# ---------------------------------------------------------------------------
# Covers (ADR-0100)
# ---------------------------------------------------------------------------


def _front(session: Session, revision_id: UUID) -> str:
    pictures, readable = pictures_of(session, [revision_id])[revision_id]
    return front_of(pictures, readable=readable)[0]


def _release_changed() -> AnswerRefusedError:
    return AnswerRefusedError(
        "release_changed", "The chosen release has changed. Look at it again."
    )


def _unclear() -> AnswerRefusedError:
    return AnswerRefusedError(
        "cover_unclear",
        "This file has more than one picture that could be its front cover, "
        "or one that cannot be read. You can only keep what it has.",
    )


def use_cover(
    session: Session,
    library_id: UUID,
    file_id: UUID,
    revision_id: UUID,
    release_id: UUID,
    asset_sha256: str,
) -> None:
    """Use the cover found for the chosen release, which the caller saw as these two."""
    _checked_revision(session, library_id, file_id, revision_id)
    match = _effective(session, library_id, file_id, "match")
    album = _effective(session, library_id, file_id, "album")
    if (
        match is None
        or album is None
        or album.release_id != release_id
        or not album.revision_id == match.revision_id == revision_id
        or album.recording_id != match.recording_id
    ):
        raise _release_changed()
    if _front(session, revision_id) == "unclear":
        raise _unclear()
    held = session.get(ReleaseCover, (COVER_PROVIDER, release_id), populate_existing=True)
    if held is None or held.asset_sha256 != asset_sha256:
        raise AnswerRefusedError(
            "cover_changed", "This is no longer the cover found for that release."
        )
    asset = session.get_one(Asset, asset_sha256)
    _record(
        session,
        library_id,
        file_id,
        revision_id,
        "cover",
        provider=COVER_PROVIDER,
        recording_id=match.recording_id,
        release_id=release_id,
        asset_sha256=asset_sha256,
        snapshot={
            "title": album.snapshot["title"],
            "credit": album.snapshot["credit"],
            "url": release_url(release_id),
            "width": asset.width,
            "height": asset.height,
        },
    )


def keep_cover(session: Session, library_id: UUID, file_id: UUID, revision_id: UUID) -> None:
    _checked_revision(session, library_id, file_id, revision_id)
    _record(session, library_id, file_id, revision_id, "cover", locked=True)


def remove_cover(session: Session, library_id: UUID, file_id: UUID, revision_id: UUID) -> None:
    _checked_revision(session, library_id, file_id, revision_id)
    front = _front(session, revision_id)
    if front == "unclear":
        raise _unclear()
    if front != "one":
        raise AnswerRefusedError("no_cover", "This file has no front cover to remove.")
    _record(session, library_id, file_id, revision_id, "cover")


def _offered_covers(
    session: Session, library_id: UUID, chosen: list[UUID]
) -> tuple[dict[UUID, dict[str, Any]], dict[UUID, str]]:
    """What adding the found cover to ``chosen`` would record now, and why not for the rest."""
    states = cover_states(library_id, file_ids=chosen)
    rows = session.execute(
        select(states).join(File, File.id == states.c.file_id).order_by(File.relative_path, File.id)
    ).all()
    declined = declined_for(
        session, library_id, [r.revision_id for r in rows if r.state == CoverState.READY]
    )
    offered: dict[UUID, dict[str, Any]] = {}
    left_out = dict.fromkeys(set(chosen) - {row.file_id for row in rows}, "cover_changed")
    for row in rows:
        image = ("artwork", same("artwork", row.asset_sha256 or ""))
        if row.state == CoverState.HAS_COVER:
            left_out[row.file_id] = "cover_appeared"
        elif row.state == CoverState.COPY_OFFERS:
            left_out[row.file_id] = "copy_offers_cover"
        elif row.state != CoverState.READY:
            left_out[row.file_id] = "cover_changed"
        elif image in declined.get(row.revision_id, ()):
            left_out[row.file_id] = "cover_declined"
        else:
            offered[row.file_id] = {
                "file_id": str(row.file_id),
                "position": len(offered),
                "revision_id": str(row.revision_id),
                "recording_id": str(row.recording_id),
                "release_id": str(row.release_id),
                "fields": [],
                "offered": {"asset_sha256": row.asset_sha256},
            }
    return offered, left_out


def create_cover_preview(
    session: Session,
    library_id: UUID,
    *,
    files: Select[UUID],
    filters: dict[str, Any],
) -> tuple[MetadataAcceptPreview, dict[str, int]]:
    """Store what adding the found cover to ``files``, all in state ready, would record.

    No existing picture is replaced. Returns the preview and how many tracks
    were left out, by reason.
    """
    lock_review(session, library_id)
    favour_hash_joins(session)
    chosen = list(session.scalars(files))
    offered, skipped = _offered_covers(session, library_id, chosen)
    left_out: dict[str, int] = {}
    for code in skipped.values():
        left_out[code] = left_out.get(code, 0) + 1
    preview = _store_preview(
        session,
        list(offered.values()),
        (*_PREVIEW_ITEM, "release_id", "fields", "offered"),
        library_id=library_id,
        kind="cover",
        filters=filters,
        respell=[],
        matched=len(chosen),
    )
    return preview, left_out


def _accept_covers(
    session: Session, library_id: UUID, preview: MetadataAcceptPreview, now: Any
) -> tuple[int, int]:
    item = MetadataAcceptPreviewItem
    rows = session.execute(
        select(item.file_id, item.recording_id, item.release_id, item.offered).where(
            item.preview_id == preview.id, ~item.left_out
        )
    ).all()
    offered, left_out = _offered_covers(session, library_id, [row.file_id for row in rows])
    changed: dict[str, list[UUID]] = {}
    for row in rows:
        current = offered.get(row.file_id)
        code = left_out.get(row.file_id)
        if current is not None and (
            current["recording_id"],
            current["release_id"],
            current["offered"],
        ) != (str(row.recording_id), str(row.release_id), row.offered):
            code = "cover_changed"
        if code is not None:
            changed.setdefault(code, []).append(row.file_id)
    skipped = _skip(
        session,
        preview,
        case(
            (_changed_file(), "file_changed"),
            (_answered("cover"), "already_answered"),
            *((is_one_of(item.file_id, ids), code) for code, ids in changed.items()),
        ),
    )

    album = effective_answers(library_id)
    snapshot = func.jsonb_build_object(
        literal("title"),
        album.c.snapshot["title"].astext,
        literal("credit"),
        album.c.snapshot["credit"].astext,
        literal("url"),
        literal(release_url("")) + cast(item.release_id, String),
        literal("width"),
        Asset.width,
        literal("height"),
        Asset.height,
    )
    asset = item.offered["asset_sha256"].astext
    inserted = session.execute(
        insert(MetadataDecision).from_select(
            [
                "id",
                "library_id",
                "file_id",
                "revision_id",
                "kind",
                "provider",
                "recording_id",
                "release_id",
                "asset_sha256",
                "snapshot",
                "source",
                "preview_id",
                "decided_at",
            ],
            select(
                func.gen_random_uuid(),
                literal(library_id, Uuid),
                item.file_id,
                item.revision_id,
                literal("cover"),
                literal(COVER_PROVIDER),
                item.recording_id,
                item.release_id,
                asset,
                snapshot,
                literal("bulk"),
                item.preview_id,
                literal(now),
            )
            .join(Asset, Asset.sha256 == asset)
            .join(album, and_(album.c.file_id == item.file_id, album.c.kind == "album"))
            .where(item.preview_id == preview.id, ~item.left_out, item.skip_reason.is_(None)),
            include_defaults=False,
        ),
        execution_options={"preserve_rowcount": True},
    )
    return int(getattr(inserted, "rowcount", 0) or 0), skipped


# ---------------------------------------------------------------------------
# Albums (ADR-0068)
# ---------------------------------------------------------------------------


def _effective(session: Session, library_id: UUID, file_id: UUID, kind: str) -> Any:
    """The answer that counts for one file, the owner's or a rule's."""
    source = effective_answers(library_id)
    return session.execute(
        select(source).where(source.c.file_id == file_id, source.c.kind == kind)
    ).first()


def _accepted_match(
    session: Session,
    library_id: UUID,
    file_id: UUID,
    revision_id: UUID,
    recording_id: UUID | None = None,
) -> Any:
    """The match in force, if it is for ``recording_id`` or any recording."""
    match = _effective(session, library_id, file_id, "match")
    if (
        match is None
        or match.recording_id is None
        or match.revision_id != revision_id
        or recording_id not in (None, match.recording_id)
    ):
        raise AnswerRefusedError("no_accepted_match", "Accept a match for this track first.")
    return match


def _observed(session: Session, revision_id: UUID) -> dict[str, str | None]:
    row = session.execute(
        select(*(getattr(FileTags, name) for name in RELEASE_FIELDS)).where(
            FileTags.revision_id == revision_id
        )
    ).first()
    return {name: None if row is None else getattr(row, name) for name in RELEASE_FIELDS}


def _typed(session: Session, file_id: UUID) -> dict[str, str]:
    """Typed values given for the file as it is now."""
    rows = session.execute(
        select(MetadataDecision.subject, MetadataDecision.value)
        .join(File, File.id == MetadataDecision.file_id)
        .where(
            MetadataDecision.file_id == file_id,
            MetadataDecision.kind == "field",
            MetadataDecision.value.is_not(None),
            MetadataDecision.revision_id == File.current_revision_id,
            MetadataDecision.revoked_at.is_(None),
        )
    )
    return {row.subject: row.value for row in rows}


def _field(name: str, value: str, present: str) -> dict[str, Any]:
    return {"field": name, "value": value, "replace": bool(present) and present != value}


def _chosen_fields(
    session: Session,
    file_id: UUID,
    observed: Mapping[str, str | None],
    release: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """What choosing ``release`` for one track records."""
    typed, locked = _typed(session, file_id), _locked_fields(session, file_id)
    fields = []
    for name, value in values_of(release).items():
        if value is None:
            continue
        present = (observed[name] or "").strip()
        if not fits_column(name, value):
            raise AnswerRefusedError("too_long", f"The {name} is too long.", invalid=True)
        if name in typed and not agrees(name, typed[name], value):
            raise AnswerRefusedError(
                "typed_disagrees", "You typed a value that does not agree with this release."
            )
        if name in locked and not unchanged(name, present, value):
            raise AnswerRefusedError("field_locked", "A field that would change is locked.")
        fields.append(_field(name, value, present))
    return fields


def _same_release_again(
    session: Session, decision: MetadataDecision, revision_id: UUID
) -> list[dict[str, Any]]:
    """The release's values for the file as it is now, replacing nothing new.

    The owner agreed to replace what the file held then, and nothing else.
    """
    assert decision.snapshot is not None  # noqa: S101
    then, now = _observed(session, decision.revision_id), _observed(session, revision_id)
    agreed = {field["field"]: field for field in decision.fields}
    fields = []
    for field in _chosen_fields(session, decision.file_id, now, decision.snapshot):
        name = field["field"]
        if now[name] == then[name] and name in agreed:
            fields.append(agreed[name])
        elif field["replace"]:
            raise AnswerRefusedError(
                "would_replace",
                "The file now has other details, which this release would replace."
                " Undo this answer, then find the album again to see them.",
            )
        else:
            fields.append(field)
    return fields


def _recorded_match(match: Any) -> dict[str, Any]:
    return {name: match.snapshot[name] for name in ("title", "artist_credit", "url")}


def choose_album(
    session: Session,
    library_id: UUID,
    file_id: UUID,
    revision_id: UUID,
    release_id: UUID | None,
) -> None:
    """Use a suggested or listed release, or with None leave the album blank."""
    _checked_revision(session, library_id, file_id, revision_id)
    match = _accepted_match(session, library_id, file_id, revision_id)
    snapshot: dict[str, Any] = {"recording": _recorded_match(match)}
    fields: list[dict[str, Any]] = []
    if release_id is not None:
        stored = session.get(MetadataAlbum, file_id, populate_existing=True)
        observed = _observed(session, revision_id)
        if (
            stored is None
            or stored.recording_id != match.recording_id
            or stored.revision_id != revision_id
            or stored.rules_version != ALBUM_RULES_VERSION
            or stored.observed != list(observed.values())
        ):
            raise AnswerRefusedError("result_out_of_date", "Search for this album again.")
        offered = [stored.release, *stored.alternatives]
        release = next((r for r in offered if r and r["id"] == str(release_id)), None)
        if release is None:
            raise AnswerRefusedError("release_gone", "That release is no longer offered.")
        fields = _chosen_fields(session, file_id, observed, release)
        reason = stored.reason if release == stored.release else None
        snapshot |= release | {"reason": reason}
    _record(
        session,
        library_id,
        file_id,
        revision_id,
        "album",
        provider=match.provider,
        recording_id=match.recording_id,
        release_id=release_id,
        fields=fields,
        snapshot=snapshot,
    )


# ---------------------------------------------------------------------------
# Accepting matches in bulk (ADR-0063)
# ---------------------------------------------------------------------------


def _rejected(file_id: Any, recording_id: Any) -> Any:
    return (
        exists()
        .where(
            MetadataDecision.file_id == file_id,
            MetadataDecision.kind == "reject",
            MetadataDecision.recording_id == recording_id,
            MetadataDecision.revoked_at.is_(None),
        )
        # Inside another EXISTS, the caller's table would otherwise be joined again here.
        .correlate_except(MetadataDecision)
    )


def _held_by_rules(
    session: Session, library_id: UUID, kind: str, chosen: list[UUID]
) -> dict[UUID, Any]:
    """The rule answers of ``kind`` that count for ``chosen``."""
    source = effective_answers(library_id)
    rows = session.execute(
        select(source.c.file_id, source.c.recording_id, source.c.release_id, source.c.fields).where(
            source.c.kind == kind,
            source.c.rule_id.is_not(None),
            is_one_of(source.c.file_id, chosen),
        )
    )
    return {row.file_id: row for row in rows}


def _offered_matches(
    session: Session, library_id: UUID, chosen: list[UUID], respell: Sequence[str]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """What accepting ``chosen`` would record now, and how many differ only in spelling."""
    settled = answered_fields(session, library_id)
    ruled = _held_by_rules(session, library_id, "match", chosen)
    candidate = MetadataCandidate
    rows = session.execute(
        select(
            File.id,
            File.current_revision_id,
            FileTags.artist,
            FileTags.title,
            candidate.recording_id,
            candidate.title.label("new_title"),
            candidate.artist_credit,
            strength_of(candidate.source, candidate.comparison["artist"].astext).label("strength"),
        )
        .join(candidate, candidate.file_id == File.id)
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .where(
            is_one_of(File.id, chosen),
            candidate.verdict == "holds_up",
            ~_rejected(candidate.file_id, candidate.recording_id),
        )
        .order_by(File.relative_path, File.id)
    )
    respelled = dict.fromkeys(_RESPELLABLE, 0)
    items: list[dict[str, Any]] = []
    for row in rows:
        rule = ruled.get(row.id)
        if rule is not None and rule.recording_id != row.recording_id:
            continue
        offered = {"artist": credit(row.artist_credit), "title": row.new_title}
        present = {"artist": row.artist, "title": row.title}
        kept = {} if rule is None else {f["field"]: f for f in rule.fields}
        fields = []
        for name in _RESPELLABLE:
            value = clean(offered[name])
            if (
                value is not None
                and (row.id, name) not in settled
                and compared(present[name], value) == "spelling"
                and fits_column(name, value)
            ):
                respelled[name] += 1
                if name in respell:
                    kept[name] = {"field": name, "value": value, "replace": True}
            if name in kept:
                fields.append(kept[name])
        items.append(
            {
                "file_id": str(row.id),
                "position": len(items),
                "revision_id": str(row.current_revision_id),
                "recording_id": str(row.recording_id),
                "fields": fields,
                "strength": row.strength,
                "offered": {**offered, "ruled": rule is not None},
            }
        )
    return items, respelled


def create_preview(
    session: Session,
    library_id: UUID,
    *,
    files: Select[UUID],
    filters: dict[str, Any],
    respell: Sequence[str],
) -> tuple[MetadataAcceptPreview, dict[str, int]]:
    """Store what accepting ``files`` would record.

    Each is in state matched, or accepted by a rule whose fields it then keeps.
    Returns the preview and how many tracks differ only in spelling, per field.
    Nothing but spelling is ever changed in bulk, and never a locked or typed field.
    """
    lock_review(session, library_id)
    favour_hash_joins(session)
    chosen = list(session.scalars(files))
    items, respelled = _offered_matches(session, library_id, chosen, respell)

    preview = _store_preview(
        session,
        items,
        (*_PREVIEW_ITEM, "fields", "strength", "offered"),
        library_id=library_id,
        filters=filters,
        respell=sorted(respell),
        matched=len(chosen),
    )
    return preview, respelled


def _store_preview(
    session: Session,
    items: list[dict[str, Any]],
    names: tuple[str, ...],
    **values: Any,
) -> MetadataAcceptPreview:
    preview = MetadataAcceptPreview(
        eligible=len(items),
        expires_at=func.clock_timestamp() + PREVIEW_LIFETIME,
        **values,
    )
    session.add(preview)
    session.flush()
    if items:
        item = MetadataAcceptPreviewItem
        # One parameter however many rows there are.
        given = func.jsonb_to_recordset(literal(items, JSONB)).table_valued(
            *(column(name, getattr(item, name).type) for name in names)
        )
        source = given.render_derived(with_types=True)
        session.execute(
            insert(item).from_select(
                ["preview_id", *names],
                select(literal(preview.id, Uuid), *(source.c[name] for name in names)),
                include_defaults=False,
            )
        )
    session.refresh(preview)
    return preview


def settled_fields(
    session: Session, library_id: UUID
) -> dict[UUID, tuple[set[str], dict[str, str]]]:
    """``(locked fields, typed values)`` for each file with either in force."""
    found: dict[UUID, tuple[set[str], dict[str, str]]] = {}
    decision = MetadataDecision
    for row in session.execute(
        select(decision.file_id, decision.subject, decision.value)
        .join(File, File.id == decision.file_id)
        .where(
            decision.library_id == library_id,
            decision.kind == "field",
            decision.revoked_at.is_(None),
            or_(decision.locked, decision.revision_id == File.current_revision_id),
        )
    ):
        locked, typed = found.setdefault(row.file_id, (set(), {}))
        if row.value is None:
            locked.add(row.subject)
        else:
            typed[row.subject] = row.value
    return found


def _held_back(
    fields: Sequence[Mapping[str, Any]], locked: set[str], typed: Mapping[str, str]
) -> str | None:
    """Why a lock or a typed value keeps these fields from being accepted in bulk."""
    if any(chosen["field"] in locked for chosen in fields):
        return "field_locked"
    if any(
        (name := chosen["field"]) in typed and not agrees(name, typed[name], chosen["value"])
        for chosen in fields
    ):
        return "typed_disagrees"
    return None


def answered_fields(session: Session, library_id: UUID) -> set[tuple[UUID, str]]:
    """``(file_id, field)`` for every lock and typed value in force, which bulk leaves."""
    rows = session.execute(
        select(MetadataDecision.file_id, MetadataDecision.subject).where(
            MetadataDecision.library_id == library_id,
            MetadataDecision.kind == "field",
            MetadataDecision.revoked_at.is_(None),
        )
    )
    return {(row.file_id, row.subject) for row in rows}


def album_fields(
    row: Any, release: Mapping[str, Any], locked: set[str], typed: Mapping[str, str]
) -> tuple[list[dict[str, Any]], str | None]:
    """What accepting ``release`` in bulk records, and why it would be left alone.

    Only blanks and placeholder albums are filled (ADR-0069). ``row`` holds the
    file's values under their field names.
    """
    present = {name: (getattr(row, name) or "").strip() for name in RELEASE_FIELDS}
    fields = [
        _field(name, value, present[name])
        for name, value in values_of(release).items()
        if value is not None and (not present[name] or name == "album") and fits_column(name, value)
    ]
    if valid_album(present["album"]) or valid_album(typed.get("album")):
        return fields, "has_album"
    return fields, _held_back(fields, locked, typed)


def album_snapshot(match: Any) -> Any:
    """A release as it is stored with an answer, with the match it was chosen for."""
    stored = MetadataAlbum
    recording = func.jsonb_build_object(
        *(
            part
            for name in ("title", "artist_credit", "url")
            for part in (literal(name), match[name])
        )
    )
    return stored.release.op("||")(
        func.jsonb_build_object("reason", stored.reason, "recording", recording)
    )


def _offered_albums(
    session: Session, library_id: UUID, chosen: list[UUID]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """What accepting the suggestion for ``chosen`` would record now, and what it leaves."""
    settled = settled_fields(session, library_id)
    ruled = _held_by_rules(session, library_id, "album", chosen)
    stored = MetadataAlbum
    rows = session.execute(
        select(
            File.id,
            File.current_revision_id,
            stored.recording_id,
            stored.release,
            *(getattr(FileTags, name) for name in RELEASE_FIELDS),
        )
        .join(stored, stored.file_id == File.id)
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .where(is_one_of(File.id, chosen))
        .order_by(File.relative_path, File.id)
    )
    items: list[dict[str, Any]] = []
    left_out: dict[str, int] = {}
    for row in rows:
        fields, code = album_fields(row, row.release, *settled.get(row.id, (set(), {})))
        rule = ruled.get(row.id)
        if rule is not None and str(rule.release_id) == row.release["id"]:
            fields, code = rule.fields, None
        if code is not None:
            left_out[code] = left_out.get(code, 0) + 1
            continue
        items.append(
            {
                "file_id": str(row.id),
                "position": len(items),
                "revision_id": str(row.current_revision_id),
                "recording_id": str(row.recording_id),
                "release_id": row.release["id"],
                "fields": fields,
                "offered": {"ruled": rule is not None},
            }
        )
    return items, left_out


def create_album_preview(
    session: Session,
    library_id: UUID,
    *,
    files: Select[UUID],
    filters: dict[str, Any],
) -> tuple[MetadataAcceptPreview, dict[str, int]]:
    """Store what accepting the suggestion for ``files``, all in state clear, would record.

    Only blanks and placeholder albums are filled (ADR-0069). Returns the
    preview and how many tracks were left out, by reason.
    """
    lock_review(session, library_id)
    favour_hash_joins(session)
    chosen = list(session.scalars(files))
    items, left_out = _offered_albums(session, library_id, chosen)
    preview = _store_preview(
        session,
        items,
        (*_PREVIEW_ITEM, "release_id", "fields", "offered"),
        library_id=library_id,
        kind="album",
        filters=filters,
        respell=[],
        matched=len(chosen),
    )
    return preview, left_out


def confirm_preview(
    session: Session, library_id: UUID, preview_id: UUID, expected_count: int
) -> MetadataAcceptPreview:
    """Accept what a preview stored, skipping what has changed since.

    A preview already confirmed is returned as it was recorded.

    Raises:
        LookupError: No such preview.
        AnswerRefusedError: The count differs, it has expired or nothing is eligible.
    """
    favour_hash_joins(session)
    lock_review(session, library_id)
    preview = session.scalar(
        select(MetadataAcceptPreview)
        .where(
            MetadataAcceptPreview.id == preview_id,
            MetadataAcceptPreview.library_id == library_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if preview is None:
        raise LookupError("No such preview.")
    if preview.confirmed_at is not None:
        return preview
    now = session.execute(select(func.clock_timestamp())).scalar_one()
    if preview.expires_at <= now:
        raise AnswerRefusedError("preview_expired", "This preview has expired. Take a new one.")
    if expected_count != preview.eligible:
        raise AnswerRefusedError(
            "expected_count_mismatch",
            f"This preview would accept {preview.eligible}, not {expected_count}.",
        )
    if not preview.eligible:
        raise AnswerRefusedError("nothing_eligible", "There is nothing to accept.")

    accepted = {"album": _accept_albums, "cover": _accept_covers}.get(preview.kind, _accept_matches)
    applied, skipped = accepted(session, library_id, preview, now)
    if applied + skipped != preview.eligible:
        raise RuntimeError("A bulk acceptance did not account for every item; nothing was written.")
    preview.confirmed_at = now
    preview.applied = applied
    preview.skipped = skipped
    session.flush()
    return preview


def _skip(session: Session, preview: MetadataAcceptPreview, code: Any) -> int:
    """Mark the items ``code`` gives a reason for, returning how many."""
    item = MetadataAcceptPreviewItem
    marked = session.execute(
        update(item)
        .where(item.preview_id == preview.id, ~item.left_out, code.is_not(None))
        .values(skip_reason=code)
        .execution_options(synchronize_session=False, preserve_rowcount=True)
    )
    return int(getattr(marked, "rowcount", 0) or 0)


def _changed_file() -> Any:
    item = MetadataAcceptPreviewItem
    return exists().where(
        File.id == item.file_id, File.current_revision_id.is_distinct_from(item.revision_id)
    )


def _answered(kind: str) -> Any:
    item = MetadataAcceptPreviewItem
    return exists().where(
        MetadataDecision.file_id == item.file_id,
        MetadataDecision.kind == kind,
        MetadataDecision.revoked_at.is_(None),
    )


def _rule_accepted(session: Session, library_id: UUID, kind: str) -> list[UUID]:
    answered = effective_answers(library_id)
    return list(
        session.scalars(
            select(answered.c.file_id).where(
                answered.c.kind == kind, answered.c.rule_id.is_not(None)
            )
        )
    )


def _skip_changed(session: Session, library_id: UUID, preview: MetadataAcceptPreview) -> int:
    """Skip each item that is no longer what was shown, returning how many."""
    item = MetadataAcceptPreviewItem
    rows = session.execute(
        select(
            item.file_id,
            item.recording_id,
            item.release_id,
            item.fields,
            item.strength,
            item.offered,
        ).where(item.preview_id == preview.id, ~item.left_out, item.skip_reason.is_(None))
    ).all()
    chosen = [row.file_id for row in rows]
    ruled = _held_by_rules(session, library_id, preview.kind, chosen)
    settled = answered_fields(session, library_id)
    if preview.kind == "album":
        offered, _left_out = _offered_albums(session, library_id, chosen)
    else:
        offered, _respelled = _offered_matches(session, library_id, chosen, preview.respell)
    now = {one["file_id"]: one for one in offered}
    changed: dict[str, list[UUID]] = {"rule_accepted": [], "match_changed": []}
    for row in rows:
        current = now.get(str(row.file_id))
        if row.file_id in ruled and not row.offered["ruled"]:
            changed["rule_accepted"].append(row.file_id)
        elif current is None or not (
            current["recording_id"] == str(row.recording_id)
            and current.get("release_id") == (row.release_id and str(row.release_id))
            and current["offered"] == row.offered
            and _STRENGTHS.index(current.get("strength")) >= _STRENGTHS.index(row.strength)
            # A field locked or typed since is left alone, and is no change to the offer.
            and current["fields"]
            == [f for f in row.fields if (row.file_id, f["field"]) not in settled]
        ):
            changed["match_changed"].append(row.file_id)
    if not any(changed.values()):
        return 0
    return _skip(
        session,
        preview,
        case(*((is_one_of(item.file_id, ids), name) for name, ids in changed.items())),
    )


def _accept_albums(
    session: Session, library_id: UUID, preview: MetadataAcceptPreview, now: Any
) -> tuple[int, int]:
    item, stored = MetadataAcceptPreviewItem, MetadataAlbum
    state = results.album_states(library_id)
    in_state: dict[str, list[UUID]] = {}
    for row in session.execute(
        select(state.c.file_id, state.c.state).where(
            state.c.state.in_((results.AlbumState.CLEAR.value, results.AlbumState.HAS_ALBUM.value))
        )
    ):
        in_state.setdefault(row.state, []).append(row.file_id)
    # One a rule accepted can be made the owner's own.
    in_state.setdefault("clear", []).extend(_rule_accepted(session, library_id, "album"))

    # A field locked or typed since the preview. Few tracks have either.
    settled = settled_fields(session, library_id)
    held: dict[str, list[UUID]] = {"field_locked": [], "typed_disagrees": []}
    for row in session.execute(
        select(item.file_id, item.fields).where(
            item.preview_id == preview.id, is_one_of(item.file_id, list(settled))
        )
    ):
        code = _held_back(row.fields, *settled[row.file_id])
        if code is not None:
            held[code].append(row.file_id)

    suggested = exists().where(
        stored.file_id == item.file_id,
        stored.release["id"].astext == cast(item.release_id, String),
    )
    skip = case(
        (_changed_file(), "file_changed"),
        (_answered("album"), "already_answered"),
        (is_one_of(item.file_id, in_state.get("has_album", [])), "album_appeared"),
        *((is_one_of(item.file_id, ids), name) for name, ids in held.items()),
        (
            ~and_(suggested, is_one_of(item.file_id, in_state.get("clear", []))),
            "suggestion_changed",
        ),
    )
    skipped = _skip(session, preview, skip)
    skipped += _skip_changed(session, library_id, preview)

    match = effective_answers(library_id)
    snapshot = album_snapshot(match.c.snapshot)
    inserted = session.execute(
        insert(MetadataDecision).from_select(
            [
                "id",
                "library_id",
                "file_id",
                "revision_id",
                "kind",
                "provider",
                "recording_id",
                "release_id",
                "fields",
                "snapshot",
                "source",
                "preview_id",
                "decided_at",
            ],
            select(
                func.gen_random_uuid(),
                literal(library_id, Uuid),
                item.file_id,
                item.revision_id,
                literal("album"),
                match.c.provider,
                item.recording_id,
                item.release_id,
                item.fields,
                snapshot,
                literal("bulk"),
                item.preview_id,
                literal(now),
            )
            .join(stored, stored.file_id == item.file_id)
            .join(match, and_(match.c.file_id == item.file_id, match.c.kind == "match"))
            .where(item.preview_id == preview.id, ~item.left_out, item.skip_reason.is_(None)),
            include_defaults=False,
        ),
        execution_options={"preserve_rowcount": True},
    )
    return int(getattr(inserted, "rowcount", 0) or 0), skipped


def _accept_matches(
    session: Session, library_id: UUID, preview: MetadataAcceptPreview, now: Any
) -> tuple[int, int]:
    item, candidate = MetadataAcceptPreviewItem, MetadataCandidate
    state = results.states(library_id)
    matched = list(
        session.scalars(select(state.c.file_id).where(state.c.state == results.State.MATCHED.value))
    )
    matched += _rule_accepted(session, library_id, "match")
    offered = exists().where(
        candidate.file_id == item.file_id,
        candidate.recording_id == item.recording_id,
        candidate.verdict == "holds_up",
        ~_rejected(item.file_id, item.recording_id),
    )
    code = case(
        (_changed_file(), "file_changed"),
        (_answered("match"), "already_answered"),
        (~and_(offered, is_one_of(item.file_id, matched)), "no_longer_matched"),
    )
    skipped = _skip(session, preview, code)
    skipped += _skip_changed(session, library_id, preview)

    # A field locked or typed since the preview is left alone. Gathered first: looked
    # up per row, it would scan the table the rows are being written to.
    settled = (
        select(
            MetadataDecision.file_id,
            func.array_agg(MetadataDecision.subject).label("names"),
        )
        .where(
            MetadataDecision.library_id == library_id,
            MetadataDecision.kind == "field",
            MetadataDecision.revoked_at.is_(None),
        )
        .group_by(MetadataDecision.file_id)
        .cte("settled")
        .prefix_with("MATERIALIZED")
    )
    element = func.jsonb_array_elements(item.fields).table_valued(column("value", JSONB))
    unsettled = (
        select(func.coalesce(func.jsonb_agg(element.c.value), literal([], JSONB)))
        .select_from(element)
        .where(element.c.value.op("->>")("field") != func.all(settled.c.names))
        .scalar_subquery()
        .correlate(item, settled)
    )
    kept = case((settled.c.names.is_(None), item.fields), else_=unsettled)
    applied_rows = session.execute(
        insert(MetadataDecision).from_select(
            [
                "id",
                "library_id",
                "file_id",
                "revision_id",
                "kind",
                "provider",
                "recording_id",
                "fields",
                "snapshot",
                "source",
                "preview_id",
                "decided_at",
            ],
            select(
                func.gen_random_uuid(),
                literal(library_id, Uuid),
                item.file_id,
                item.revision_id,
                literal("match"),
                candidate.provider,
                item.recording_id,
                kept,
                candidate_snapshot(),
                literal("bulk"),
                item.preview_id,
                literal(now),
            )
            .join(
                candidate,
                and_(
                    candidate.file_id == item.file_id,
                    candidate.recording_id == item.recording_id,
                ),
            )
            .outerjoin(settled, settled.c.file_id == item.file_id)
            .where(item.preview_id == preview.id, ~item.left_out, item.skip_reason.is_(None)),
            include_defaults=False,
        ),
        execution_options={"preserve_rowcount": True},
    )
    return int(getattr(applied_rows, "rowcount", 0) or 0), skipped


def leave_out(
    session: Session,
    library_id: UUID,
    preview_id: UUID,
    file_ids: Sequence[UUID],
    left_out: bool,
) -> MetadataAcceptPreview:
    """Take tracks out of a preview before it is confirmed, or put them back.

    Raises:
        LookupError: No such preview.
        AnswerRefusedError: It is confirmed or has expired.
    """
    lock_review(session, library_id)
    preview = session.scalar(
        select(MetadataAcceptPreview)
        .where(
            MetadataAcceptPreview.id == preview_id,
            MetadataAcceptPreview.library_id == library_id,
        )
        .execution_options(populate_existing=True)
    )
    if preview is None:
        raise LookupError("No such preview.")
    if preview.confirmed_at is not None:
        raise AnswerRefusedError("preview_confirmed", "These have already been accepted.")
    if preview.expires_at <= session.execute(select(func.clock_timestamp())).scalar_one():
        raise AnswerRefusedError("preview_expired", "This preview has expired. Take a new one.")
    item = MetadataAcceptPreviewItem
    session.execute(
        update(item)
        .where(item.preview_id == preview.id, is_one_of(item.file_id, list(file_ids)))
        .values(left_out=left_out)
        .execution_options(synchronize_session=False)
    )
    preview.eligible = session.execute(
        select(func.count()).where(item.preview_id == preview.id, ~item.left_out)
    ).scalar_one()
    session.flush()
    return preview


def prune_accept_previews(session: Session) -> int:
    """Delete previews that expired unconfirmed. The API role cannot."""
    result = session.execute(
        delete(MetadataAcceptPreview)
        .where(
            MetadataAcceptPreview.confirmed_at.is_(None),
            MetadataAcceptPreview.expires_at < func.now(),
        )
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)
