"""Which tracks need a tempo or a key, how far measuring them has got, and how each
reading is shown.

The job, the API's counts and its lists all read :func:`readings`, so they agree.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import String, and_, case, exists, func, literal, not_, or_, select, union_all
from sqlalchemy.orm import aliased

from trackledger.measurement import quality
from trackledger.measurement.tempo_key import KEYS, METHODS, relative, tempo_value
from trackledger.persistence.catalogue import (
    File,
    FileKind,
    FileRevision,
    FileState,
    FileTags,
    ParseStatus,
)
from trackledger.persistence.enrichment import MetadataDecision
from trackledger.persistence.measurement import AudioAnalysis
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionStatus,
    ActionType,
    Verdict,
)

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from sqlalchemy.orm import Session
    from sqlalchemy.sql.selectable import CTE

__all__ = [
    "COMPARED_AT_MOST",
    "FIELDS",
    "FILTERED_QUALITY",
    "QUALITY_STATES",
    "REASON_TEXT",
    "STATES",
    "current_method",
    "current_quality",
    "has_quality",
    "key_of",
    "measured_of",
    "quality_counts",
    "quality_of",
    "quality_readings",
    "quality_states",
    "readings",
    "shown",
    "state_counts",
    "to_do",
    "within",
]

#: Measure to the tag field it fills.
FIELDS: Final = {"tempo": "bpm", "key": "musical_key"}
STATES: Final = ("not_measured", "clear", "check", "unknown", "failed", "unavailable")
#: The readings of poor audio that can be counted and filtered by, and their states.
FILTERED_QUALITY: Final = ("clipping", "transcode")
QUALITY_STATES: Final = ("sign", "none", "unknown", "failed", "unavailable", "not_checked")
#: The most tracks compared with the owner's own tags.
COMPARED_AT_MOST: Final = 500

REASON_TEXT: Final = {
    "too_short": "Shorter than 30 seconds.",
    "too_long": "Longer than 20 minutes.",
    "no_steady_beat": "No steady beat was found.",
    "no_clear_key": "No clear key was found.",
    "not_decoded": "The audio could not be read.",
    "not_opened": "The file could not be opened. Scan again.",
    "timed_out": "Measuring took too long.",
    "key_program_failed": "The key program gave no usable answer.",
    "no_key_program": "The key program is not installed.",
    "stops_sharply": "The sound stops sharply. A lossy source does this, and so do some "
    "masters and old recordings.",
    "fades": "There is too little high sound to judge by.",
    "too_quiet": "Too quiet or too short.",
    "low_rate": "The sample rate is too low.",
    "hidden_by_codec": "MP3 and AAC smooth over clipping that was in the original.",
    "stops_with_gaps": "The sound stops sharply, with gaps below it. MP3 and AAC do this, and so "
    "does music with thin passages or mixed sources.",
    "made_of_steps": "The sound has flat steps of its own, as some electronic music does.",
}


def current_method(row: Any, methods: dict[str, tuple[str, str]] = METHODS) -> Any:
    """Whether a reading was made by the method now in use.

    Tempo and key unless told otherwise, so nothing that asks for them sees the rest.
    """
    return or_(
        *(
            and_(row.measure == measure, row.algorithm == algorithm, row.version == version)
            for measure, (algorithm, version) in methods.items()
        )
    )


def quality_states(measure: str) -> tuple[str, ...]:
    """What a reading of poor audio can stand at. Nothing is a sign of a lossy source."""
    return tuple(s for s in QUALITY_STATES if (measure, s) != ("transcode", "sign"))


def current_quality(row: Any) -> Any:
    """:func:`current_method` for poor audio.

    A build before release stored a sign of a lossy source: such a row is checked again.
    """
    accused = and_(row.measure == "transcode", row.level.is_not_distinct_from("sign"))
    return and_(current_method(row, quality.METHODS), not_(accused))


def _to_be_removed(library_id: UUID) -> Any:
    active = ActionDecision
    return (
        select(Action.target_file_id)
        .outerjoin(active, and_(active.action_id == Action.id, active.revoked_at.is_(None)))
        .where(
            Action.library_id == library_id,
            Action.status == ActionStatus.PROPOSED.value,
            Action.type == ActionType.QUARANTINE_FILE.value,
            active.verdict.is_distinct_from(Verdict.REJECTED.value),
        )
    )


def _cte(parts: list[Any]) -> CTE:
    return union_all(*parts).cte("readings").prefix_with("MATERIALIZED")


def state_counts(session: Session, library_id: UUID) -> dict[str, int]:
    """Tracks with a blank BPM or key at each state; one can be at two."""
    source = readings(library_id)
    found: dict[str, int] = dict(
        session.execute(
            select(source.c.state, func.count(func.distinct(source.c.file_id))).group_by(
                source.c.state
            )
        ).all()
    )
    return {state: found.get(state, 0) for state in STATES}


def readings(library_id: UUID, *, tagged: bool = False) -> CTE:
    """``(file_id, relative_path, revision_id, measure, state, reason, measured_at)``.

    One row for each blank field of each track that nothing else has settled, or
    with ``tagged`` for each field that has a value.
    """
    return _cte(_tag_parts(library_id, tagged=tagged))


def _tag_parts(library_id: UUID, *, tagged: bool) -> list[Any]:
    parts = []
    for measure, field in FIELDS.items():
        row, answer = aliased(AudioAnalysis), aliased(MetadataDecision)
        blank = func.coalesce(func.btrim(getattr(FileTags, field)), "") == ""
        state = case(
            (or_(row.revision_id.is_(None), not_(current_method(row))), "not_measured"),
            (row.status == "measured", row.level),
            else_=row.status,
        )
        query = (
            select(
                File.id.label("file_id"),
                File.relative_path,
                File.current_revision_id.label("revision_id"),
                literal(measure, String).label("measure"),
                state.label("state"),
                row.reason,
                row.measured_at,
            )
            .join(FileRevision, FileRevision.id == File.current_revision_id)
            .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
            .outerjoin(
                row,
                and_(row.revision_id == File.current_revision_id, row.measure == measure),
            )
            .where(
                File.library_id == library_id,
                File.state == FileState.PRESENT.value,
                File.kind == FileKind.AUDIO_SUPPORTED.value,
                FileRevision.parse_status == ParseStatus.OK.value,
            )
        )
        if tagged:
            query = query.where(~blank)
        else:
            query = query.outerjoin(
                answer,
                and_(
                    answer.file_id == File.id,
                    answer.kind == "field",
                    answer.subject == field,
                    answer.revoked_at.is_(None),
                    or_(answer.locked, answer.revision_id == File.current_revision_id),
                ),
            ).where(blank, answer.id.is_(None), File.id.not_in(_to_be_removed(library_id)))
        parts.append(query)
    return parts


def _quality_state(row: Any) -> Any:
    return case(
        (or_(row.revision_id.is_(None), not_(current_quality(row))), "not_checked"),
        (row.status == "measured", row.level),
        else_=row.status,
    )


def _checkable(measure: str) -> Any:
    """Which files a reading of poor audio is made of. Reads ``File`` and ``FileRevision``."""
    found = [
        File.state == FileState.PRESENT.value,
        File.kind == FileKind.AUDIO_SUPPORTED.value,
        FileRevision.parse_status == ParseStatus.OK.value,
    ]
    if measure == "transcode":
        found.append(FileRevision.lossless.is_(True))
    return and_(*found)


def has_quality(measure: str, state: str) -> Any:
    """Whether a file's ``measure`` stands at ``state``, for a query of files and revisions."""
    row = aliased(AudioAnalysis)
    held = and_(row.revision_id == FileRevision.id, row.measure == measure)
    if state == "not_checked":
        found = ~exists().where(held, current_quality(row)).correlate(FileRevision)
    else:
        found = exists().where(held, _quality_state(row) == state).correlate(FileRevision)
    return and_(_checkable(measure), found)


def quality_counts(session: Session, library_id: UUID) -> dict[str, dict[str, int]]:
    """Files at each state, and their ``total``, for each filtered reading."""
    counts = {}
    for measure in FILTERED_QUALITY:
        row = aliased(AudioAnalysis)
        state = _quality_state(row)
        found = dict.fromkeys(quality_states(measure), 0)
        found.update(
            session.execute(
                select(state, func.count())
                .select_from(File)
                .join(FileRevision, FileRevision.id == File.current_revision_id)
                .outerjoin(row, and_(row.revision_id == FileRevision.id, row.measure == measure))
                .where(File.library_id == library_id, _checkable(measure))
                .group_by(state)
            ).all()
        )
        counts[measure] = found | {"total": sum(found.values())}
    return counts


def _quality_parts(library_id: UUID) -> list[Any]:
    parts = []
    for measure in quality.METHODS:
        row = aliased(AudioAnalysis)
        parts.append(
            select(
                File.id.label("file_id"),
                File.relative_path,
                File.current_revision_id.label("revision_id"),
                literal(measure, String).label("measure"),
                _quality_state(row).label("state"),
                row.reason,
                row.measured_at,
            )
            .join(FileRevision, FileRevision.id == File.current_revision_id)
            .outerjoin(
                row,
                and_(row.revision_id == File.current_revision_id, row.measure == measure),
            )
            .where(File.library_id == library_id, _checkable(measure))
        )
    return parts


def quality_readings(library_id: UUID) -> CTE:
    """As :func:`readings`, with a row for each reading of poor audio a file can have."""
    return _cte(_quality_parts(library_id))


def within(library_id: UUID, what: str) -> tuple[CTE, Any]:
    """The readings a run of ``what`` looks at, and which of its rows the run covers."""
    tagged = what == "tagged"
    if what == "quality":
        source = quality_readings(library_id)
    elif what == "all":
        source = _cte(_tag_parts(library_id, tagged=False) + _quality_parts(library_id))
    else:
        source = readings(library_id, tagged=tagged)
    if not tagged:
        return source, source.c.file_id.is_not(None)
    # A fixed sample that does not follow folders or dates.
    ids = select(source.c.file_id).distinct().subquery()
    chosen = (
        select(ids.c.file_id)
        .order_by(func.md5(func.uuid_send(ids.c.file_id)))
        .limit(COMPARED_AT_MOST)
    )
    return source, source.c.file_id.in_(chosen)


def to_do(
    source: CTE, *, key_available: bool, retry_failed: bool, before: datetime | None = None
) -> Any:
    """Which rows of :func:`readings` are still to be measured.

    ``before`` is when the run was asked for. What it has tried since is not tried
    again when it carries on after giving way.
    """
    earlier = source.c.measured_at < before if before is not None else source.c.file_id.is_not(None)
    wanted = [
        source.c.state.in_(("not_measured", "not_checked")),
        # A scan puts this right, and the reading does not change when it does.
        and_(source.c.state == "failed", source.c.reason == "not_opened", earlier),
    ]
    if key_available:
        wanted.append(and_(source.c.state == "unavailable", earlier))
    if retry_failed:
        wanted.append(and_(source.c.state == "failed", earlier))
    return or_(*wanted)


def shown(row: AudioAnalysis | None, measure: str) -> dict[str, Any]:
    """One reading as the API returns it. Half, double and related are worked out here.

    With no row, or one an older method made, it reads as not measured.
    """
    if row is not None and (row.algorithm, row.version) != METHODS[measure]:
        row = None
    value = None if row is None else row.value
    reason = None if row is None else row.reason
    detail = {} if row is None else row.detail
    reading: dict[str, Any] = {
        "state": "not_measured" if row is None else row.level or row.status,
        "value": value,
        "level": None if row is None else row.level,
    }
    if measure == "tempo":
        bpm = None if value is None else float(value)
        reading["half"] = None if bpm is None else tempo_value(bpm / 2)
        reading["double"] = None if bpm is None else tempo_value(bpm * 2)
    else:
        reading["related"] = None if value is None else KEYS[relative(KEYS.index(value))]
    return reading | {
        "reason": reason,
        "reason_text": None if reason is None else REASON_TEXT.get(reason),
        "from": detail.get("from"),
        "seconds": detail.get("seconds"),
        "algorithm": None if row is None else row.algorithm,
        "version": None if row is None else row.version,
        "program": detail.get("program"),
    }


def measured_of(session: Session, revision_id: UUID | None) -> dict[str, Any] | None:
    """``{tempo, key}`` for one revision, or None where nothing has been measured."""
    rows = {
        row.measure: row
        for row in session.scalars(
            select(AudioAnalysis).where(
                AudioAnalysis.revision_id == revision_id, AudioAnalysis.measure.in_(FIELDS)
            )
        )
    }
    if not rows:
        return None
    return {
        measure: shown(rows[measure], measure) if measure in rows else None for measure in FIELDS
    }


def _shown_quality(row: AudioAnalysis | None, measure: str) -> dict[str, Any]:
    """One reading as the API returns it; an older method's reads as not checked."""
    if row is not None and (
        (row.algorithm, row.version) != quality.METHODS[measure]
        or (measure, row.level) == ("transcode", "sign")
    ):
        row = None
    if row is None:
        empty = dict.fromkeys(
            ("value", "reason", "reason_text", "algorithm", "version", "measured_at")
        )
        return {"state": "not_checked", "detail": {}} | empty
    return {
        "state": row.level or row.status,
        "value": row.value,
        "detail": row.detail,
        "reason": row.reason,
        "reason_text": None if row.reason is None else REASON_TEXT.get(row.reason),
        "algorithm": row.algorithm,
        "version": row.version,
        "measured_at": row.measured_at.isoformat(),
    }


def quality_of(session: Session, revision_ids: list[UUID]) -> dict[UUID, dict[str, Any]]:
    """``{bandwidth, clipping, transcode}`` of each revision that can be checked.

    ``transcode`` is None for a lossy file. A file that is not readable supported
    audio is left out. One query, however many are asked for.
    """
    lossless: dict[UUID, bool] = {}
    rows: dict[tuple[UUID, str], AudioAnalysis] = {}
    for revision_id, is_lossless, row in session.execute(
        select(FileRevision.id, FileRevision.lossless, AudioAnalysis)
        .join(File, File.id == FileRevision.file_id)
        .outerjoin(
            AudioAnalysis,
            and_(
                AudioAnalysis.revision_id == FileRevision.id,
                AudioAnalysis.measure.in_(quality.METHODS),
            ),
        )
        .where(
            FileRevision.id.in_(revision_ids),
            File.kind == FileKind.AUDIO_SUPPORTED.value,
            FileRevision.parse_status == ParseStatus.OK.value,
        )
    ):
        lossless[revision_id] = is_lossless is True
        if row is not None:
            rows[revision_id, row.measure] = row
    return {
        revision_id: {
            measure: None
            if measure == "transcode" and not whole
            else _shown_quality(rows.get((revision_id, measure)), measure)
            for measure in quality.METHODS
        }
        for revision_id, whole in lossless.items()
    }


#: Note names to semitones above C.
_NOTES: Final = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_NAMED: Final = re.compile(r"([a-g])([#♯b♭]?)\s*(m|min|minor|maj|major)?", re.IGNORECASE)
_WHEEL: Final = re.compile(r"(1[0-2]|[1-9])\s*([abdm])", re.IGNORECASE)


def key_of(tag: str) -> int | None:
    """The index in ``KEYS`` of a tag's key: a name, Camelot or Open Key. Else None."""
    text = tag.strip()
    if wheel := _WHEEL.fullmatch(text):
        number, letter = int(wheel[1]), wheel[2].lower()
        # Both wheels step a fifth at a time, which is seven semitones.
        if letter == "b":
            return (number - 8) * 7 % 12
        if letter == "a":
            return (9 + (number - 8) * 7) % 12 + 12
        if letter == "d":
            return (number - 1) * 7 % 12
        return (9 + (number - 1) * 7) % 12 + 12
    if not (named := _NAMED.fullmatch(text)):
        return None
    accidental = {"#": 1, "♯": 1, "b": -1, "♭": -1}.get(named[2].lower(), 0)
    note = (_NOTES[named[1].lower()] + accidental) % 12
    suffix = named[3] or ""
    # A capital M alone means major.
    minor = suffix != "M" and suffix.lower() in ("m", "min", "minor")
    return note + 12 if minor else note
