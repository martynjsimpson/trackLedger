"""Rules the owner saved, and what they accept now (ADR-0080, ADR-0081).

A rule's answers are worked out from the stored matches and written to their own
table, never to the owner's. A preview and :func:`apply_rules` choose tracks with
the same queries. Callers own the transaction.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID, uuid4

from sqlalchemy import (
    String,
    Uuid,
    and_,
    case,
    cast,
    column,
    delete,
    func,
    insert,
    literal,
    or_,
    select,
    text,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB

from trackledger.analysis.review import lock_review
from trackledger.catalogue.text import clean
from trackledger.catalogue.traversal import normalise_path
from trackledger.enrichment import answers, results
from trackledger.enrichment.effective import effective_answers, strength_of
from trackledger.enrichment.matching import credit
from trackledger.persistence.catalogue import File, FileKind, FileState, FileTags
from trackledger.persistence.enrichment import (
    MetadataAlbum,
    MetadataCandidate,
    MetadataDecision,
    MetadataRule,
    MetadataRuleAnswer,
)
from trackledger.persistence.planning import Action
from trackledger.planning import projection
from trackledger.planning.canonical import digest
from trackledger.planning.conflicts import favour_hash_joins, is_one_of
from trackledger.planning.projection import TAG_FIELDS
from trackledger.planning.rules import RELEASE_FIELDS

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

    from sqlalchemy.orm import Session

__all__ = [
    "Rule",
    "RuleRefusedError",
    "Spec",
    "active_rules",
    "apply_rules",
    "checked_spec",
    "covered",
    "kept_fields",
    "listed",
    "preview",
    "preview_revoke",
    "revoke",
    "save",
    "sentence",
]

ACCEPT_MATCH: Final = "accept_match"
ACCEPT_ALBUM: Final = "accept_album"
KEEP_VALUE: Final = "keep_value"
#: A rule never accepts a match whose artist only partly agrees (ADR-0081).
_STRENGTHS: Final = ("named", "agrees")
_RESPELLABLE: Final = ("artist", "title")
_STRENGTH_WORDS: Final = {
    "named": "found by a code in the file",
    "agrees": "where everything agrees",
}


class RuleRefusedError(Exception):
    """Nothing was written. ``invalid`` marks a rule that could never be saved."""

    def __init__(self, code: str, message: str, *, invalid: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.invalid = invalid


@dataclass(frozen=True)
class Spec:
    kind: str
    #: None for the whole library.
    folder: str | None
    settings: dict[str, Any]


@dataclass(frozen=True)
class Rule:
    id: UUID
    rule_key: UUID
    name: str
    spec: Spec
    #: When its first version was saved: the older of two rules wins.
    first: datetime


@dataclass(frozen=True)
class _Accepts:
    file_id: UUID
    rule_id: UUID
    revision_id: UUID
    provider: str
    recording_id: UUID
    release_id: UUID | None
    fields: list[dict[str, Any]]

    @property
    def content(self) -> tuple[Any, ...]:
        fields = sorted((f["field"], f["value"], f["replace"]) for f in self.fields)
        return self.revision_id, self.recording_id, self.release_id, fields


def checked_spec(kind: str, folder: str | None, settings: Mapping[str, Any]) -> Spec:
    """
    Raises:
        RuleRefusedError: It is not a rule that can be saved.
    """

    def refuse(message: str) -> RuleRefusedError:
        return RuleRefusedError("invalid_rule", message, invalid=True)

    folder = (folder or "").strip().strip("/") or None
    if folder is not None and ("\x00" in folder or ".." in folder.split("/")):
        raise refuse("That is not a folder in the library.")
    given = dict(settings)
    if kind == ACCEPT_MATCH:
        strengths, respell = given.pop("strengths", None), given.pop("respell", [])
        if not isinstance(strengths, list) or not isinstance(respell, list):
            raise refuse("Choose which matches to accept.")
        if not strengths or not all(s in _STRENGTHS for s in strengths):
            raise refuse("A rule can only accept matches that are not in doubt.")
        if not all(f in _RESPELLABLE for f in respell):
            raise refuse("Only the artist and title can be respelled.")
        kept: dict[str, Any] = {
            "strengths": [s for s in _STRENGTHS if s in strengths],
            "respell": [f for f in _RESPELLABLE if f in respell],
        }
    elif kind == ACCEPT_ALBUM:
        kept = {}
    elif kind == KEEP_VALUE:
        name = given.pop("field", None)
        if name not in TAG_FIELDS:
            raise refuse("Choose which value to keep.")
        kept = {"field": name}
    else:
        raise refuse("There is no such kind of rule.")
    if given:
        raise refuse("That rule has settings it cannot use.")
    return Spec(kind, folder, kept)


def sentence(spec: Spec) -> str:
    where = f"In {spec.folder}/" if spec.folder else "In the whole library"
    if spec.kind == ACCEPT_ALBUM:
        does = "accept albums that are clear"
    elif spec.kind == KEEP_VALUE:
        does = f"keep the {spec.settings['field'].replace('_', ' ')} already in the file"
    else:
        does = "accept matches " + " or ".join(
            _STRENGTH_WORDS[s] for s in spec.settings["strengths"]
        )
        if spec.settings["respell"]:
            does += f", with MusicBrainz's spelling of the {' and '.join(spec.settings['respell'])}"
    return f"{where}, {does}."


def _priority(rule: Rule) -> tuple[int, datetime, UUID]:
    """The longer folder wins, then the older rule."""
    depth = 0 if rule.spec.folder is None else len(normalise_path(rule.spec.folder).split("/"))
    return -depth, rule.first, rule.rule_key


def active_rules(session: Session, library_id: UUID) -> list[Rule]:
    """Those in force, the one that wins first."""
    first = dict(
        session.execute(
            select(MetadataRule.rule_key, func.min(MetadataRule.decided_at))
            .where(MetadataRule.library_id == library_id)
            .group_by(MetadataRule.rule_key)
        ).all()
    )
    rows = session.scalars(
        select(MetadataRule)
        .where(MetadataRule.library_id == library_id, MetadataRule.revoked_at.is_(None))
        .execution_options(populate_existing=True)
    )
    found = [
        Rule(
            row.id,
            row.rule_key,
            row.name,
            Spec(row.kind, row.folder, row.settings),
            first[row.rule_key],
        )
        for row in rows
    ]
    return sorted(found, key=_priority)


def covered(folder: str | None) -> Any:
    """Whether a file is inside ``folder``, whole parts only."""
    if folder is None:
        return true()
    return File.normalised_path.startswith(normalise_path(folder) + "/", autoescape=True)


def kept_fields(rules: Sequence[Rule], relative_path: str) -> set[str]:
    """The fields a keep rule covers for a file."""
    path = normalise_path(relative_path)
    return {
        rule.spec.settings["field"]
        for rule in rules
        if rule.spec.kind == KEEP_VALUE
        and (rule.spec.folder is None or path.startswith(normalise_path(rule.spec.folder) + "/"))
    }


# ---------------------------------------------------------------------------
# What the rules accept
# ---------------------------------------------------------------------------


def _winner(rules: Sequence[Rule], given: Any = None) -> Any:
    """The id of the first of ``rules`` that covers the row."""
    return case(
        *(
            (
                and_(
                    covered(rule.spec.folder),
                    true() if given is None else given.in_(rule.spec.settings["strengths"]),
                ),
                literal(rule.id, Uuid),
            )
            for rule in rules
        )
    )


def _matches(library_id: UUID, rules: Sequence[Rule]) -> Any:
    """``select`` of the tracks the match rules among ``rules`` accept, each with its rule.

    A stored match that is out of date gains no rule, and keeps one it has.
    """
    holding = results.holding(library_id)
    candidate, held = MetadataCandidate, MetadataRuleAnswer
    strength = strength_of(candidate.source, candidate.comparison["artist"].astext)
    winner = _winner(rules, strength)
    return (
        select(
            File.id.label("file_id"),
            winner.label("rule_id"),
            File.current_revision_id.label("revision_id"),
            candidate.provider,
            candidate.recording_id,
            candidate.title,
            candidate.artist_credit,
            candidate.compared,
        )
        .join(holding, holding.c.file_id == File.id)
        .join(
            candidate,
            and_(candidate.file_id == File.id, candidate.recording_id == holding.c.recording_id),
        )
        .outerjoin(held, and_(held.file_id == File.id, held.kind == "match"))
        .outerjoin(
            MetadataDecision,
            and_(
                MetadataDecision.file_id == File.id,
                MetadataDecision.kind == "match",
                MetadataDecision.revoked_at.is_(None),
            ),
        )
        .where(
            MetadataDecision.id.is_(None),
            or_(holding.c.current, held.recording_id == holding.c.recording_id),
            winner.is_not(None),
        )
    )


def _planned_matches(session: Session, library_id: UUID, rules: Sequence[Rule]) -> list[_Accepts]:
    rules = [r for r in rules if r.spec.kind == ACCEPT_MATCH]
    if not rules:
        return []
    respell = {rule.id: rule.spec.settings["respell"] for rule in rules}
    settled = answers.answered_fields(session, library_id)
    planned = []
    for row in session.execute(_matches(library_id, rules)):
        offered = {"artist": credit(row.artist_credit), "title": row.title}
        fields = []
        for name in respell[row.rule_id]:
            value = clean(offered[name])
            if (
                value is None
                or (row.file_id, name) in settled
                or (row.compared or {}).get(name) != "spelling"
                or not answers.fits_column(name, value)
            ):
                continue
            fields.append({"field": name, "value": value, "replace": True})
        planned.append(
            _Accepts(
                row.file_id,
                row.rule_id,
                row.revision_id,
                row.provider,
                row.recording_id,
                None,
                fields,
            )
        )
    return planned


def _planned_albums(session: Session, library_id: UUID, rules: Sequence[Rule]) -> list[_Accepts]:
    """Clear albums of tracks with a match, as the matches stand now."""
    rules = [r for r in rules if r.spec.kind == ACCEPT_ALBUM]
    if not rules:
        return []
    stored, held = MetadataAlbum, MetadataRuleAnswer
    state = results.album_states(library_id)
    match = effective_answers(library_id)
    winner = _winner(rules)
    query = (
        select(
            File.id,
            winner.label("rule_id"),
            File.current_revision_id,
            match.c.provider,
            stored.recording_id,
            stored.release,
            *(getattr(FileTags, name) for name in RELEASE_FIELDS),
        )
        .join(stored, stored.file_id == File.id)
        .join(
            match,
            and_(
                match.c.file_id == File.id,
                match.c.kind == "match",
                match.c.recording_id == stored.recording_id,
                match.c.revision_id == File.current_revision_id,
            ),
        )
        .outerjoin(FileTags, FileTags.revision_id == File.current_revision_id)
        .outerjoin(state, state.c.file_id == File.id)
        .outerjoin(held, and_(held.file_id == File.id, held.kind == "album"))
        .outerjoin(
            MetadataDecision,
            and_(
                MetadataDecision.file_id == File.id,
                MetadataDecision.kind == "album",
                MetadataDecision.revoked_at.is_(None),
            ),
        )
        .where(
            File.library_id == library_id,
            MetadataDecision.id.is_(None),
            stored.status == "clear",
            stored.revision_id == File.current_revision_id,
            or_(
                state.c.state == results.AlbumState.CLEAR.value,
                and_(
                    held.recording_id == stored.recording_id,
                    cast(held.release_id, String) == stored.release["id"].astext,
                ),
            ),
            winner.is_not(None),
        )
    )
    settled = answers.settled_fields(session, library_id)
    planned = []
    for row in session.execute(query):
        fields, refused = answers.album_fields(row, row.release, *settled.get(row.id, (set(), {})))
        if refused is None:
            planned.append(
                _Accepts(
                    row.id,
                    row.rule_id,
                    row.current_revision_id,
                    row.provider,
                    row.recording_id,
                    UUID(row.release["id"]),
                    fields,
                )
            )
    return planned


def _stored(session: Session, library_id: UUID, kind: str) -> dict[UUID, _Accepts]:
    held = MetadataRuleAnswer
    return {
        row.file_id: _Accepts(
            row.file_id,
            row.rule_id,
            row.revision_id,
            row.provider,
            row.recording_id,
            row.release_id,
            row.fields,
        )
        for row in session.execute(
            select(
                held.file_id,
                held.rule_id,
                held.revision_id,
                held.provider,
                held.recording_id,
                held.release_id,
                held.fields,
            ).where(held.library_id == library_id, held.kind == kind)
        )
    }


def _write(session: Session, library_id: UUID, kind: str, planned: list[_Accepts]) -> None:
    """Make the stored answers of ``kind`` those planned, touching only what differs.

    An answer left alone keeps its time: a simulation reads it.
    """
    held = MetadataRuleAnswer
    before = _stored(session, library_id, kind)
    wanted = {one.file_id: one for one in planned}
    changed: set[UUID] = set()
    gone: list[UUID] = []
    added: list[_Accepts] = []
    moved: dict[UUID, list[UUID]] = {}
    for file_id, old in before.items():
        new = wanted.get(file_id)
        if new is None or new.content != old.content:
            gone.append(file_id)
            changed.add(old.rule_id)
        elif new.rule_id != old.rule_id:
            moved.setdefault(new.rule_id, []).append(file_id)
            changed |= {old.rule_id, new.rule_id}
    for file_id, new in wanted.items():
        had = before.get(file_id)
        if had is None or new.content != had.content:
            added.append(new)
            changed.add(new.rule_id)

    if gone:
        session.execute(delete(held).where(held.kind == kind, is_one_of(held.file_id, gone)))
    for rule_id, file_ids in moved.items():
        session.execute(
            update(held)
            .where(held.kind == kind, is_one_of(held.file_id, file_ids))
            .values(rule_id=rule_id)
            .execution_options(synchronize_session=False)
        )
    if added:
        _insert(session, library_id, kind, added)
    if changed:
        session.execute(
            update(MetadataRule)
            .where(MetadataRule.id.in_(changed))
            .values(last_changed_at=func.clock_timestamp())
            .execution_options(synchronize_session=False)
        )


def _insert(session: Session, library_id: UUID, kind: str, added: list[_Accepts]) -> None:
    """Each with a copy of its match or release as it is now."""
    held = MetadataRuleAnswer
    names = ("file_id", "rule_id", "revision_id", "provider", "recording_id", "release_id")
    rows = [
        {name: None if (v := getattr(one, name)) is None else str(v) for name in names}
        | {"fields": one.fields}
        for one in added
    ]
    # One parameter however many rows there are.
    given = (
        func.jsonb_to_recordset(literal(rows, JSONB))
        .table_valued(*(column(name, getattr(held, name).type) for name in (*names, "fields")))
        .render_derived(with_types=True)
    )
    if kind == "match":
        candidate = MetadataCandidate
        snapshot: Any = answers.candidate_snapshot()
        joined: list[tuple[Any, Any]] = [
            (
                candidate,
                and_(
                    candidate.file_id == given.c.file_id,
                    candidate.recording_id == given.c.recording_id,
                ),
            )
        ]
    else:
        stored = MetadataAlbum
        match = effective_answers(library_id)
        snapshot = answers.album_snapshot(match.c.snapshot)
        joined = [
            (stored, stored.file_id == given.c.file_id),
            (match, and_(match.c.file_id == given.c.file_id, match.c.kind == "match")),
        ]
    query = select(
        literal(library_id, Uuid),
        literal(kind),
        *(given.c[name] for name in (*names, "fields")),
        snapshot,
        func.clock_timestamp(),
    ).select_from(given)
    for table, on in joined:
        query = query.join(table, on)
    session.execute(
        insert(held).from_select(
            ["library_id", "kind", *names, "fields", "snapshot", "created_at"],
            query,
            include_defaults=False,
        )
    )


def apply_rules(session: Session, library_id: UUID) -> None:
    """Bring the rules' answers up to date: matches first, then albums."""
    lock_review(session, library_id)
    rules = active_rules(session, library_id)
    used = session.scalar(
        select(MetadataRuleAnswer.file_id)
        .where(MetadataRuleAnswer.library_id == library_id)
        .limit(1)
    )
    if used is None and all(rule.spec.kind == KEEP_VALUE for rule in rules):
        return
    favour_hash_joins(session)
    _write(session, library_id, "match", _planned_matches(session, library_id, rules))
    _write(session, library_id, "album", _planned_albums(session, library_id, rules))


# ---------------------------------------------------------------------------
# Saving, revoking and listing
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Preview:
    digest: str
    sentence: str
    #: Tracks the rule covers now.
    covers: int
    #: Tracks whose accepted match goes back to waiting.
    tracks: int
    #: Tracks whose accepted album goes back to waiting.
    albums: int
    approvals_ending: int


def _accepted_now(session: Session, library_id: UUID) -> dict[tuple[UUID, str], Any]:
    """The rule answers that count at this moment."""
    source = effective_answers(library_id)
    return {
        (row.file_id, row.kind): row
        for row in session.execute(
            select(source).where(source.c.rule_id.is_not(None), source.c.kind != "field")
        )
    }


def _approved(session: Session, library_id: UUID) -> list[tuple[UUID, UUID, str]]:
    """``(action, file, evidence class)`` for each approval that counts now."""
    source = projection.applying(session, library_id)
    rows = session.execute(
        select(Action.id, Action.target_file_id, Action.evidence_class)
        .join(source, source.c.action_id == Action.id)
        .where(source.c.approved)
    )
    return [(row.id, row.target_file_id, row.evidence_class) for row in rows]


def _content(row: Any) -> tuple[Any, ...]:
    return row.recording_id, row.release_id, row.fields


@dataclass(frozen=True)
class _Foreseen:
    #: Tracks whose accepted match, and accepted album, go back to waiting.
    matches: set[UUID]
    albums: set[UUID]
    ending: list[UUID]
    #: What the rule in question accepts, as ``(file_id, content)``.
    accepted: list[list[str]]


def _shadow(session: Session, library_id: UUID) -> None:
    """Stand private copies in front of the rule tables until the savepoint ends.

    The API role may not write what rules accept, and need not to try a change.
    """
    for table in (MetadataRule.__tablename__, MetadataRuleAnswer.__tablename__):
        session.execute(
            text(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL) ON COMMIT DROP")
        )
        session.execute(
            text(
                f"INSERT INTO pg_temp.{table} "  # noqa: S608
                f"SELECT * FROM public.{table} WHERE library_id = :library_id"
            ),
            {"library_id": library_id},
        )
    # Changing the path also makes statements already prepared resolve their names again.
    session.execute(
        text(
            "SELECT set_config('search_path', 'pg_temp, ' || current_setting('search_path'), true)"
        )
    )


def _foresee(
    session: Session,
    library_id: UUID,
    change: Callable[[], None],
    kept: Collection[str | None],
    rule_id: UUID | None = None,
) -> _Foreseen:
    """Make ``change``, see what the next simulation would do with it, and undo it.

    ``kept`` are the folders of the keep rules the change adds or ends.
    """
    # simulate imports this module.
    from trackledger.planning.simulate import would_end

    now = _accepted_now(session, library_id)
    approved = _approved(session, library_id)
    savepoint = session.begin_nested()
    try:
        _shadow(session, library_id)
        change()
        apply_rules(session, library_id)
        after = _accepted_now(session, library_id)
        changed = {
            file_id
            for file_id, kind in now.keys() | after.keys()
            if (file_id, kind) not in now
            or (file_id, kind) not in after
            or _content(now[file_id, kind]) != _content(after[file_id, kind])
        }
        targets = [file_id for _, file_id, _ in approved]
        for folder in kept:
            changed |= set(
                session.scalars(select(File.id).where(is_one_of(File.id, targets), covered(folder)))
            )
        ending = would_end(session, library_id, approved, changed)
        held = MetadataRuleAnswer
        accepted = [
            [str(row.file_id), str(row.revision_id), str(_content(row))]
            for row in session.execute(
                select(
                    held.file_id,
                    held.revision_id,
                    held.recording_id,
                    held.release_id,
                    held.fields,
                )
                .where(held.rule_id == rule_id)
                .order_by(held.file_id, held.kind)
            )
        ]
    finally:
        savepoint.rollback()
    gone = now.keys() - after.keys()
    return _Foreseen(
        {file_id for file_id, kind in gone if kind == "match"},
        {file_id for file_id, kind in gone if kind == "album"},
        sorted(ending),
        accepted,
    )


def _with_value(session: Session, library_id: UUID, spec: Spec) -> set[UUID]:
    """Tracks where a keep rule has a value to keep."""
    value = getattr(FileTags, spec.settings["field"])
    return set(
        session.scalars(
            select(File.id)
            .join(FileTags, FileTags.revision_id == File.current_revision_id)
            .where(
                File.library_id == library_id,
                File.state == FileState.PRESENT.value,
                File.kind == FileKind.AUDIO_SUPPORTED.value,
                func.btrim(value) != "",
                covered(spec.folder),
            )
        )
    )


def preview(session: Session, library_id: UUID, spec: Spec, rule_key: UUID | None) -> Preview:
    """What saving ``spec``, as a new rule or in place of ``rule_key``, would do now.

    Raises:
        LookupError: No such rule.
    """
    lock_review(session, library_id)
    favour_hash_joins(session)
    rules = active_rules(session, library_id)
    old = next((r for r in rules if r.rule_key == rule_key), None)
    if rule_key is not None and old is None:
        raise LookupError("No such rule.")
    rule_id, key = uuid4(), rule_key or uuid4()

    def change() -> None:
        if old is not None:
            _end(session, old.id, "replaced")
        _store(session, library_id, rule_id, key, str(rule_id), spec)

    keeping = [spec, *([] if old is None else [old.spec])]
    found = _foresee(
        session,
        library_id,
        change,
        {one.folder for one in keeping if one.kind == KEEP_VALUE},
        rule_id,
    )
    if spec.kind == KEEP_VALUE:
        covers = _with_value(session, library_id, spec)
        shown: list[Any] = sorted(str(file_id) for file_id in covers)
    else:
        covers = {UUID(one[0]) for one in found.accepted}
        shown = found.accepted
    return Preview(
        digest(
            {
                "rule": None if rule_key is None else str(rule_key),
                "kind": spec.kind,
                "folder": spec.folder,
                "settings": spec.settings,
                "covers": shown,
                **_as_digested(found),
            }
        ),
        sentence(spec),
        len(covers),
        len(found.matches),
        len(found.albums),
        len(found.ending),
    )


def _as_digested(found: _Foreseen) -> dict[str, list[str]]:
    return {
        "waiting": sorted(str(file_id) for file_id in found.matches),
        "albums": sorted(str(file_id) for file_id in found.albums),
        "approvals": [str(action_id) for action_id in found.ending],
    }


def preview_revoke(session: Session, library_id: UUID, rule_key: UUID) -> Preview:
    """
    Raises:
        LookupError: No such rule.
    """
    lock_review(session, library_id)
    favour_hash_joins(session)
    rules = active_rules(session, library_id)
    old = next((r for r in rules if r.rule_key == rule_key), None)
    if old is None:
        raise LookupError("No such rule.")
    found = _foresee(
        session,
        library_id,
        lambda: _end(session, old.id, "owner_revoked"),
        {old.spec.folder} if old.spec.kind == KEEP_VALUE else set(),
    )
    return Preview(
        digest({"revoke": str(rule_key), "version": str(old.id), **_as_digested(found)}),
        sentence(old.spec),
        0,
        len(found.matches),
        len(found.albums),
        len(found.ending),
    )


def _changed() -> RuleRefusedError:
    return RuleRefusedError("tracks_changed", "What this rule covers has changed. Look again.")


def _end(session: Session, rule_id: UUID, reason: str) -> None:
    session.execute(
        update(MetadataRule)
        .where(MetadataRule.id == rule_id)
        .values(revoked_at=func.clock_timestamp(), revoke_reason=reason)
        .execution_options(synchronize_session=False)
    )


def save(
    session: Session,
    library_id: UUID,
    name: str,
    spec: Spec,
    shown: str | None,
    rule_key: UUID | None = None,
) -> UUID:
    """Save a new rule, or a new version of ``rule_key``, and return its key.

    ``shown`` is the preview's digest. A new name alone needs none.

    Raises:
        LookupError: No such rule.
        RuleRefusedError: The name is taken, or the preview no longer holds.
    """
    lock_review(session, library_id)
    name = (clean(name) or "").strip()
    if not name or len(name) > 80:
        raise RuleRefusedError("invalid_rule", "Give the rule a short name.", invalid=True)
    rules = active_rules(session, library_id)
    old = next((r for r in rules if r.rule_key == rule_key), None)
    if rule_key is not None and old is None:
        raise LookupError("No such rule.")
    taken = session.scalar(
        select(MetadataRule.rule_key).where(
            MetadataRule.library_id == library_id,
            MetadataRule.revoked_at.is_(None),
            func.lower(MetadataRule.name) == func.lower(name),
        )
    )
    if taken is not None and taken != rule_key:
        raise RuleRefusedError("name_taken", "Another rule has that name.")
    if old is not None and old.spec == spec:
        session.execute(update(MetadataRule).where(MetadataRule.id == old.id).values(name=name))
        return old.rule_key
    if preview(session, library_id, spec, rule_key).digest != shown:
        raise _changed()
    if old is not None:
        _end(session, old.id, "replaced")
    key = rule_key or uuid4()
    _store(session, library_id, uuid4(), key, name, spec)
    return key


def _store(
    session: Session, library_id: UUID, rule_id: UUID, key: UUID, name: str, spec: Spec
) -> None:
    session.add(
        MetadataRule(
            id=rule_id,
            rule_key=key,
            library_id=library_id,
            name=name,
            kind=spec.kind,
            folder=spec.folder,
            settings=spec.settings,
            # After the lock, unlike now(): a simulation compares against it.
            decided_at=func.clock_timestamp(),
        )
    )
    session.flush()


def revoke(session: Session, library_id: UUID, rule_key: UUID, shown: str) -> None:
    """
    Raises:
        LookupError: No such rule.
        RuleRefusedError: The preview no longer holds.
    """
    if preview_revoke(session, library_id, rule_key).digest != shown:
        raise _changed()
    rule = next(r for r in active_rules(session, library_id) if r.rule_key == rule_key)
    _end(session, rule.id, "owner_revoked")


def _coverage(session: Session, library_id: UUID, rules: Sequence[Rule]) -> dict[UUID, int]:
    """Tracks each rule covers now, chosen as :func:`apply_rules` chooses them."""
    found = dict.fromkeys((rule.id for rule in rules), 0)
    matching = [r for r in rules if r.spec.kind == ACCEPT_MATCH]
    if matching:
        source = _matches(library_id, matching).subquery()
        found.update(
            session.execute(select(source.c.rule_id, func.count()).group_by(source.c.rule_id)).all()
        )
    for one in _planned_albums(session, library_id, rules):
        found[one.rule_id] += 1
    for rule in rules:
        if rule.spec.kind == KEEP_VALUE:
            found[rule.id] = len(_with_value(session, library_id, rule.spec))
    return found


def _described(row: MetadataRule) -> dict[str, Any]:
    return {
        "name": row.name,
        "kind": row.kind,
        "folder": row.folder,
        "settings": row.settings,
        "sentence": sentence(Spec(row.kind, row.folder, row.settings)),
        "decided_at": row.decided_at,
        "revoked_at": row.revoked_at,
        "revoke_reason": row.revoke_reason,
    }


def listed(session: Session, library_id: UUID) -> dict[str, Any]:
    """The rules in force, with their earlier versions, and those revoked."""
    rows = session.scalars(
        select(MetadataRule)
        .where(MetadataRule.library_id == library_id)
        .order_by(MetadataRule.decided_at.desc(), MetadataRule.id)
    ).all()
    versions: dict[UUID, list[MetadataRule]] = {}
    for row in rows:
        versions.setdefault(row.rule_key, []).append(row)
    favour_hash_joins(session)
    rules = sorted(active_rules(session, library_id), key=lambda r: (r.first, r.rule_key))
    covers = _coverage(session, library_id, sorted(rules, key=_priority))
    current = {row.id: row for row in rows}
    found = []
    for rule in rules:
        described = _described(current[rule.id])
        del described["revoked_at"], described["revoke_reason"]
        found.append(
            {
                "rule_key": str(rule.rule_key),
                **described,
                "covers": covers[rule.id],
                "history": [_described(r) for r in versions[rule.rule_key] if r.id != rule.id],
            }
        )
    active = {rule.rule_key for rule in rules}
    return {
        "rules": found,
        "revoked": [
            {"rule_key": str(key), **_described(of[0])}
            for key, of in versions.items()
            if key not in active
        ],
    }
