"""The owner's answers about matches: record, undo, re-confirm and bulk accept.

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
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB

from trackledger.analysis.review import lock_review
from trackledger.analysis.text import letter_marks, normalise_for_matching
from trackledger.catalogue.text import clean, column_limit
from trackledger.enrichment import results
from trackledger.enrichment.matching import credit
from trackledger.persistence.catalogue import File, FileTags
from trackledger.persistence.enrichment import (
    MetadataAcceptPreview,
    MetadataAcceptPreviewItem,
    MetadataCandidate,
    MetadataDecision,
    MetadataResult,
)
from trackledger.planning.conflicts import favour_hash_joins, is_one_of
from trackledger.providers.musicbrainz import recording_url

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from uuid import UUID

    from sqlalchemy import Select
    from sqlalchemy.orm import Session

__all__ = [
    "SKIP_MEANING",
    "AnswerRefusedError",
    "accept",
    "compared",
    "confirm_preview",
    "create_preview",
    "lock",
    "no_match",
    "prune_accept_previews",
    "reject",
    "still_right",
    "type_value",
    "undo",
]

PREVIEW_LIFETIME: Final = timedelta(minutes=30)

#: Why a bulk acceptance left a track alone, in the order they are checked.
SKIP_MEANING: Final[dict[str, str]] = {
    "file_changed": "The file has changed.",
    "already_answered": "You have already answered for this track.",
    "no_longer_matched": "This is no longer the one match for the track.",
}

_RESPELLABLE: Final = ("artist", "title")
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


def compared(present: str | None, offered: str) -> str:
    """``blank``, ``same``, ``spelling`` or ``different``."""
    value = (present or "").strip()
    if not value:
        return "blank"
    if value == offered:
        return "same"
    form = normalise_for_matching(value)
    # A name that is all punctuation has no form to compare.
    same = form == normalise_for_matching(offered) and letter_marks(value) == letter_marks(offered)
    return "spelling" if form and same else "different"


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
    values = {"recording_id": None, "value": None, "locked": False, "fields": []} | values
    if previous is not None:
        if previous.revision_id == revision_id and all(
            getattr(previous, name) == values[name]
            for name in ("recording_id", "value", "locked", "fields")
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


def _snapshot() -> Any:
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


def _candidate(session: Session, file_id: UUID, recording_id: UUID) -> Any:
    found = session.execute(
        select(MetadataCandidate, _snapshot().label("snapshot")).where(
            MetadataCandidate.file_id == file_id,
            MetadataCandidate.recording_id == recording_id,
        )
    ).first()
    if found is None:
        raise AnswerRefusedError("candidate_gone", "That match is no longer offered.")
    return found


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


def _fits(name: str, value: str) -> bool:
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
    if result is not None and result.revision_id != revision_id:
        raise AnswerRefusedError(
            "result_out_of_date", "The file has changed since the lookup. Look it up again."
        )
    found, snapshot = _candidate(session, file_id, recording_id)
    if _locked_fields(session, file_id) & set(chosen):
        raise AnswerRefusedError("field_locked", "That field is locked.")
    offered = {"artist": credit(found.artist_credit), "title": found.title}
    fields = []
    for name in _RESPELLABLE:
        value = clean(offered[name])
        if name not in chosen or value is None:
            continue
        if not _fits(name, value):
            raise AnswerRefusedError("too_long", f"The {name} is too long.", invalid=True)
        fields.append({"field": name, "value": value, "replace": chosen[name] == "replace"})
    rejection = _active(session, file_id, "reject", str(recording_id))
    if rejection is not None:
        _end(session, rejection, "replaced")
    _record(
        session,
        library_id,
        file_id,
        revision_id,
        "match",
        provider=found.provider,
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
    _record(session, library_id, file_id, revision_id, "match")


def _value(name: str, text: str) -> str:
    value = clean(text)
    if value is None:
        raise AnswerRefusedError("invalid_value", "A value cannot be blank.", invalid=True)
    if not _fits(name, value):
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
    _end(session, _named(session, library_id, file_id, decision_id), "owner_revoked")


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
    if decision.value is None and (decision.kind != "match" or decision.recording_id is None):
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
        value=decision.value,
        fields=decision.fields,
        snapshot=decision.snapshot,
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


def create_preview(
    session: Session,
    library_id: UUID,
    *,
    files: Select[UUID],
    filters: dict[str, Any],
    respell: Sequence[str],
) -> tuple[MetadataAcceptPreview, dict[str, int]]:
    """Store what accepting ``files``, all in state matched, would record.

    Returns the preview and how many tracks differ only in spelling, per field.
    Nothing but spelling is ever changed in bulk, and never a locked or typed field.
    """
    favour_hash_joins(session)
    chosen = list(session.scalars(files))
    settled = set(
        session.execute(
            select(MetadataDecision.file_id, MetadataDecision.subject).where(
                MetadataDecision.library_id == library_id,
                MetadataDecision.kind == "field",
                MetadataDecision.revoked_at.is_(None),
            )
        )
    )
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
    items = []
    for position, row in enumerate(rows):
        offered = {"artist": credit(row.artist_credit), "title": row.new_title}
        present = {"artist": row.artist, "title": row.title}
        fields = []
        for name in _RESPELLABLE:
            value = clean(offered[name])
            if (
                value is None
                or (row.id, name) in settled
                or compared(present[name], value) != "spelling"
                or not _fits(name, value)
            ):
                continue
            respelled[name] += 1
            if name in respell:
                fields.append({"field": name, "value": value, "replace": True})
        items.append(
            {
                "file_id": str(row.id),
                "position": position,
                "revision_id": str(row.current_revision_id),
                "recording_id": str(row.recording_id),
                "fields": fields,
            }
        )

    preview = MetadataAcceptPreview(
        library_id=library_id,
        filters=filters,
        respell=sorted(respell),
        matched=len(chosen),
        eligible=len(items),
        expires_at=func.clock_timestamp() + PREVIEW_LIFETIME,
    )
    session.add(preview)
    session.flush()
    if items:
        item = MetadataAcceptPreviewItem
        names = ("file_id", "position", "revision_id", "recording_id", "fields")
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
    return preview, respelled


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

    item, candidate = MetadataAcceptPreviewItem, MetadataCandidate
    state = results.states(library_id)
    matched = list(
        session.scalars(select(state.c.file_id).where(state.c.state == results.State.MATCHED.value))
    )
    changed = exists().where(
        File.id == item.file_id, File.current_revision_id.is_distinct_from(item.revision_id)
    )
    answered = exists().where(
        MetadataDecision.file_id == item.file_id,
        MetadataDecision.kind == "match",
        MetadataDecision.revoked_at.is_(None),
    )
    offered = exists().where(
        candidate.file_id == item.file_id,
        candidate.recording_id == item.recording_id,
        candidate.verdict == "holds_up",
        ~_rejected(item.file_id, item.recording_id),
    )
    code = case(
        (changed, "file_changed"),
        (answered, "already_answered"),
        (~and_(offered, is_one_of(item.file_id, matched)), "no_longer_matched"),
    )
    marked = session.execute(
        update(item)
        .where(item.preview_id == preview.id, code.is_not(None))
        .values(skip_reason=code)
        .execution_options(synchronize_session=False, preserve_rowcount=True)
    )
    skipped = int(getattr(marked, "rowcount", 0) or 0)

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
                _snapshot(),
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
            .where(item.preview_id == preview.id, item.skip_reason.is_(None)),
            include_defaults=False,
        ),
        execution_options={"preserve_rowcount": True},
    )
    applied = int(getattr(applied_rows, "rowcount", 0) or 0)
    if applied + skipped != preview.eligible:
        raise RuntimeError("A bulk acceptance did not account for every item; nothing was written.")
    preview.confirmed_at = now
    preview.applied = applied
    preview.skipped = skipped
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
