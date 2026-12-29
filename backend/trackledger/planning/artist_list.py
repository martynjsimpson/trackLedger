"""The artists the last simulation found, and the owner's mapping for one of them.

Lists, previews and counts all read the ``track_artist`` rows that are still
true: the file is as the run saw it and the same match, or still none, counts.
Callers own the transaction.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select

from trackledger.analysis.review import lock_review
from trackledger.analysis.text import normalise_for_matching
from trackledger.catalogue.text import clean, column_limit
from trackledger.persistence.catalogue import File, FileState, FileTags
from trackledger.persistence.enrichment import MetadataDecision
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionStatus,
    ArtistMapping,
    EvidenceClass,
    TrackArtist,
    Verdict,
)
from trackledger.planning.artists import Chosen, Identity, action_of, name_key
from trackledger.planning.canonical import digest
from trackledger.planning.conflicts import is_one_of
from trackledger.planning.credits import guests_in
from trackledger.planning.problems import spelling_group

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

__all__ = [
    "Artist",
    "MappingRefusedError",
    "Wanted",
    "artists",
    "detail",
    "linked",
    "preview",
    "save",
    "track_ids",
    "undo",
]


class MappingRefusedError(Exception):
    """Nothing was written. ``invalid`` marks what could never be accepted."""

    def __init__(self, code: str, message: str, *, invalid: bool = True) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.invalid = invalid


@dataclass(frozen=True, slots=True)
class Wanted:
    """A mapping as the owner asks for it."""

    name: str
    change: Sequence[str] = ()
    keep: Sequence[str] = ()
    unmatched: Sequence[str] = ()


@dataclass(slots=True)
class Artist:
    identity: Identity
    provider_name: str = ""
    disambiguation: str | None = None
    #: Tracks written each way, and the names matches credit.
    written: dict[str, int] = field(default_factory=dict)
    credited: set[str] = field(default_factory=set)
    tracks: int = 0
    not_found: int = 0
    mapping: ArtistMapping | None = None

    @property
    def name(self) -> str:
        return self.provider_name if self.mapping is None else self.mapping.name

    def name_keys(self) -> set[str]:
        names = (self.provider_name, *self.written, *self.credited)
        return {name_key(value) for value in names if value}


def chosen_by(mapping: ArtistMapping) -> Chosen:
    return Chosen(
        mapping.name,
        frozenset(mapping.change),
        frozenset(mapping.keep),
        frozenset(mapping.unmatched),
    )


def _true_rows(library_id: UUID, run_id: UUID | None, *columns: Any) -> Any:
    row, decision = TrackArtist, MetadataDecision
    return (
        select(*columns)
        .select_from(row)
        .join(
            File,
            and_(
                File.id == row.file_id,
                File.current_revision_id == row.revision_id,
                File.state == FileState.PRESENT.value,
            ),
        )
        .outerjoin(
            decision,
            and_(
                decision.file_id == row.file_id,
                decision.revision_id == row.revision_id,
                decision.kind == "match",
                decision.recording_id.is_not(None),
                decision.revoked_at.is_(None),
            ),
        )
        .where(
            row.library_id == library_id,
            row.run_id == run_id,
            row.recording_id.is_not_distinct_from(decision.recording_id),
        )
    )


def _of(identity: Identity) -> tuple[Any, Any]:
    return TrackArtist.provider == identity[0], TrackArtist.artist_id == UUID(identity[1])


def _mappings(session: Session, library_id: UUID) -> dict[Identity, ArtistMapping]:
    return {
        (row.provider, str(row.artist_id)): row
        for row in session.scalars(
            select(ArtistMapping).where(
                ArtistMapping.library_id == library_id, ArtistMapping.revoked_at.is_(None)
            )
        )
    }


def artists(session: Session, library_id: UUID, run_id: UUID | None) -> dict[Identity, Artist]:
    """Every artist with a track in the run or a mapping in force."""
    row = TrackArtist
    found: dict[Identity, Artist] = {}
    for provider, artist_id, written, tracks, names, provider_name, about in session.execute(
        _true_rows(
            library_id,
            run_id,
            row.provider,
            row.artist_id,
            row.written,
            func.count(row.file_id.distinct()),
            func.array_agg(row.credited.distinct()),
            func.max(row.provider_name),
            func.max(row.disambiguation),
        )
        .where(row.artist_id.is_not(None))
        .group_by(row.provider, row.artist_id, row.written)
    ):
        identity = (provider, str(artist_id))
        artist = found.setdefault(identity, Artist(identity))
        artist.provider_name = provider_name
        artist.disambiguation = about or artist.disambiguation
        artist.credited.update(names)
        if written is None:
            artist.not_found = tracks
        else:
            artist.written[written] = tracks
    for provider, artist_id, tracks in session.execute(
        _true_rows(
            library_id,
            run_id,
            row.provider,
            row.artist_id,
            func.count(row.file_id.distinct()),
        )
        .where(row.artist_id.is_not(None))
        .group_by(row.provider, row.artist_id)
    ):
        found[(provider, str(artist_id))].tracks = tracks
    for identity, mapping in _mappings(session, library_id).items():
        if identity not in found:
            about = mapping.snapshot["disambiguation"]
            found[identity] = Artist(identity, mapping.snapshot["provider_name"], about)
        found[identity].mapping = mapping
    return found


def known_as(found: dict[Identity, Artist]) -> dict[str, set[Identity]]:
    known: dict[str, set[Identity]] = {}
    for identity, artist in found.items():
        for value in artist.name_keys():
            known.setdefault(value, set()).add(identity)
    return known


def new_spellings(artist: Artist) -> list[str]:
    if artist.mapping is None:
        return []
    chosen = chosen_by(artist.mapping)
    return [w for w in artist.written if action_of(w, chosen) == "new"]


def several_spellings(artist: Artist) -> bool:
    return artist.mapping is None and (
        len(artist.written) > 1 or any(w != artist.provider_name for w in artist.written)
    )


def searched(artist: Artist, search: str) -> bool:
    wanted = normalise_for_matching(search) or search.casefold()
    return any(
        wanted in (normalise_for_matching(value) or value.casefold())
        for value in (artist.name, artist.provider_name, *artist.written)
    )


def _unmatched(session: Session, library_id: UUID, run_id: UUID | None) -> dict[str, int]:
    """Tracks without an accepted match, by the artist as written."""
    row = TrackArtist
    return dict(
        session.execute(
            _true_rows(library_id, run_id, row.written, func.count(row.file_id.distinct()))
            .where(row.recording_id.is_(None))
            .group_by(row.written)
        ).all()
    )


def _history(session: Session, library_id: UUID, identity: Identity) -> list[ArtistMapping]:
    return list(
        session.scalars(
            select(ArtistMapping)
            .where(
                ArtistMapping.library_id == library_id,
                ArtistMapping.provider == identity[0],
                ArtistMapping.artist_id == UUID(identity[1]),
            )
            .order_by(ArtistMapping.decided_at.desc(), ArtistMapping.id)
        )
    )


def _found(
    session: Session, library_id: UUID, run_id: UUID | None, identity: Identity
) -> tuple[Artist, dict[str, set[Identity]], list[ArtistMapping]]:
    everyone = artists(session, library_id, run_id)
    history = _history(session, library_id, identity)
    artist = everyone.get(identity)
    if artist is None:
        if not history:
            raise LookupError("No such artist.")
        snapshot = history[0].snapshot
        artist = everyone[identity] = Artist(identity, snapshot["provider_name"])
        artist.disambiguation = snapshot["disambiguation"]
    return artist, known_as(everyone), history


def _others(session: Session, library_id: UUID, identity: Identity) -> set[str]:
    """Unmatched spellings another artist's mapping has ticked."""
    return {
        spelling
        for other, mapping in _mappings(session, library_id).items()
        if other != identity
        for spelling in mapping.unmatched
    }


def detail(
    session: Session, library_id: UUID, run_id: UUID | None, identity: Identity
) -> dict[str, Any]:
    """One artist's spellings, the unmatched ones it may take, and its history."""
    artist, known, history = _found(session, library_id, run_id, identity)
    mapping = artist.mapping
    chosen = None if mapping is None else chosen_by(mapping)
    listed = [] if chosen is None else [*chosen.change, *chosen.keep]
    spellings: list[dict[str, Any]] = []
    for spelling in {*artist.written, *artist.credited, artist.provider_name, *listed}:
        sources = [
            source
            for source, there in (
                ("file", spelling in artist.written),
                ("credit", spelling in artist.credited),
                ("provider", spelling == artist.provider_name),
            )
            if there
        ]
        spellings.append(
            {
                "spelling": spelling,
                "tracks": artist.written.get(spelling, 0),
                "sources": sources,
                "action": None if chosen is None else action_of(spelling, chosen),
                "default": "change" if name_key(spelling) == name_key(artist.name) else "keep",
            }
        )
    spellings.sort(key=lambda s: (-s["tracks"], s["spelling"]))

    ticked = set() if chosen is None else set(chosen.unmatched)
    mine = artist.name_keys() | {name_key(value) for value in (artist.name, *listed)}
    counts = _unmatched(session, library_id, run_id)
    elsewhere = _others(session, library_id, identity)
    unmatched: list[dict[str, Any]] = []
    for spelling in {*(w for w in counts if name_key(w) in mine), *ticked}:
        shared = bool(known.get(name_key(spelling), set()) - {identity}) or spelling in elsewhere
        if shared and spelling not in ticked:
            continue
        unmatched.append(
            {
                "spelling": spelling,
                "tracks": counts.get(spelling, 0),
                "chosen": spelling in ticked,
                "shared": shared,
            }
        )
    unmatched.sort(key=lambda s: (-s["tracks"], s["spelling"]))
    return {
        "artist": artist,
        "shares_name": any(known[value] - {identity} for value in artist.name_keys()),
        "spellings": spellings,
        "unmatched": unmatched,
        "history": history,
    }


def track_ids(
    library_id: UUID,
    run_id: UUID | None,
    identity: Identity,
    spelling: str | None,
    unmatched: bool,
) -> tuple[Any, Any]:
    """``(file ids listed, the spellings of each as a query)``."""
    row = TrackArtist
    where = (
        [row.recording_id.is_(None), row.written == spelling]
        if unmatched
        else [*_of(identity), *([] if spelling is None else [row.written == spelling])]
    )
    listed = _true_rows(library_id, run_id, row.file_id).where(*where).distinct()
    theirs = _true_rows(library_id, run_id, row.file_id, row.written).where(
        *([row.recording_id.is_(None)] if unmatched else _of(identity)), row.written.is_not(None)
    )
    return listed, theirs


def _cleaned(wanted: Wanted) -> Wanted:
    name = clean(wanted.name)
    if name is None:
        raise MappingRefusedError("blank_name", "Type a name to use.")
    limit = column_limit(FileTags, "artist")
    if limit is not None and len(name) >= limit:
        raise MappingRefusedError("too_long", "The name is too long.")
    # Whatever tidying would read as a featured artist is a credit, not a name.
    # A marker that opens the name, as in "Ft. Minor", has no artist before it.
    if guests_in(re.sub(r"^(?:ft|feat|featuring)\b\.?\s*", "", name, flags=re.I), None) != []:
        raise MappingRefusedError(
            "name_holds_guest", "Give the artist's name only, without featured artists."
        )
    change, keep, unmatched = (
        sorted({value for value in values if value})
        for values in (wanted.change, wanted.keep, wanted.unmatched)
    )
    if set(keep) & {*change, *unmatched}:
        raise MappingRefusedError(
            "spelling_in_two_lists", "A spelling cannot be both kept and changed."
        )
    return Wanted(name, change, keep, unmatched)


def _approvals_replaced(
    session: Session,
    library_id: UUID,
    identity: Identity,
    name: str,
    changing: dict[UUID, set[str]],
) -> list[UUID]:
    """The approvals of tidying and name proposals that a mapping would not keep."""
    key = ":".join(identity)
    rows = session.execute(
        select(Action.id, Action.target_file_id, Action.evidence)
        .join(ActionDecision, ActionDecision.action_id == Action.id)
        .join(
            File,
            and_(
                File.id == Action.target_file_id,
                File.current_revision_id == Action.target_revision_id,
            ),
        )
        .where(
            Action.library_id == library_id,
            Action.status == ActionStatus.PROPOSED.value,
            Action.facet == "credit",
            Action.evidence_class.in_(
                (EvidenceClass.CREDIT_FORMAT.value, EvidenceClass.ARTIST_MAPPING.value)
            ),
            ActionDecision.verdict == Verdict.APPROVED.value,
            ActionDecision.revoked_at.is_(None),
            or_(
                is_one_of(Action.target_file_id, list(changing)),
                Action.evidence["artists"].has_key(key),
            ),
        )
    )
    replaced = []
    for action_id, file_id, evidence in rows:
        entries = [
            n for n in evidence.get("names", []) if f"{n['provider']}:{n['artist_id']}" == key
        ]
        now = changing.get(file_id, set())
        if any(n["to"] != name for n in entries) or now != {n["from"] for n in entries}:
            replaced.append(action_id)
    return sorted(replaced)


def _rows_of(
    session: Session,
    library_id: UUID,
    run_id: UUID | None,
    *where: Any,
) -> list[tuple[UUID, str | None]]:
    row = TrackArtist
    return [
        (file_id, written)
        for file_id, written in session.execute(
            _true_rows(library_id, run_id, row.file_id, row.written)
            .where(*where)
            .distinct()
            .order_by(row.file_id, row.written)
        )
    ]


def preview(
    session: Session,
    library_id: UUID,
    run_id: UUID | None,
    identity: Identity,
    asked: Wanted,
) -> tuple[dict[str, Any], Wanted, Artist]:
    """What choosing ``asked`` would cover. ``seen`` changes if any of it does."""
    wanted = _cleaned(asked)
    artist, known, _ = _found(session, library_id, run_id, identity)
    elsewhere = _others(session, library_id, identity)
    if any(
        known.get(name_key(spelling), set()) - {identity} or spelling in elsewhere
        for spelling in wanted.unmatched
    ):
        raise MappingRefusedError(
            "spelling_shared", "One of the unmatched spellings belongs to another artist too."
        )
    chosen = Chosen(
        wanted.name,
        frozenset(wanted.change),
        frozenset(wanted.keep),
        frozenset(wanted.unmatched),
    )
    matched = _rows_of(session, library_id, run_id, *_of(identity))
    unmatched = (
        _rows_of(
            session,
            library_id,
            run_id,
            TrackArtist.recording_id.is_(None),
            TrackArtist.written.in_(wanted.unmatched),
        )
        if wanted.unmatched
        else []
    )
    changing: dict[UUID, set[str]] = {}
    for file_id, written in matched:
        if written is not None and action_of(written, chosen) == "change":
            changing.setdefault(file_id, set()).add(written)
    loose: set[UUID] = set()
    for file_id, written in unmatched:
        if written is not None and written != wanted.name:
            changing.setdefault(file_id, set()).add(written)
            loose.add(file_id)
    approvals = _approvals_replaced(session, library_id, identity, wanted.name, changing)
    listed = {*artist.written, *wanted.change, *wanted.keep}
    body: dict[str, Any] = {
        "name": wanted.name,
        "tracks": artist.tracks,
        "spellings": [
            {"spelling": spelling, "tracks": tracks, "action": action_of(spelling, chosen)}
            for tracks, spelling in sorted(
                ((artist.written.get(value, 0), value) for value in listed),
                key=lambda one: (-one[0], one[1]),
            )
        ],
        "to_change": len(changing),
        "to_change_unmatched": len(loose),
        "kept": len({file_id for file_id, written in matched if written in chosen.keep}),
        "not_found": artist.not_found,
        "unmatched": [
            {
                "spelling": spelling,
                "tracks": len({file_id for file_id, written in unmatched if written == spelling}),
            }
            for spelling in wanted.unmatched
        ],
        "approvals_replaced": len(approvals),
    }
    body["seen"] = digest(
        {
            "mapping": None if artist.mapping is None else artist.mapping.id,
            "wanted": [wanted.name, wanted.change, wanted.keep, wanted.unmatched],
            "matched": [[file_id, written] for file_id, written in matched],
            "unmatched": [[file_id, written] for file_id, written in unmatched],
            "approvals": approvals,
        }
    )
    return body, wanted, artist


def _end(session: Session, mapping: ArtistMapping, reason: str) -> None:
    mapping.revoked_at = func.clock_timestamp()
    mapping.revoke_reason = reason
    # Before any insert: one mapping in force per artist.
    session.flush()


def save(
    session: Session,
    library_id: UUID,
    run_id: UUID | None,
    identity: Identity,
    asked: Wanted,
    seen: str,
) -> None:
    lock_review(session, library_id)
    body, wanted, artist = preview(session, library_id, run_id, identity, asked)
    if body["seen"] != seen:
        raise MappingRefusedError(
            "tracks_changed",
            "The tracks have changed since this was counted. Check them again.",
            invalid=False,
        )
    if artist.mapping is not None:
        _end(session, artist.mapping, "replaced")
    session.add(
        ArtistMapping(
            library_id=library_id,
            provider=identity[0],
            artist_id=UUID(identity[1]),
            name=wanted.name,
            change=list(wanted.change),
            keep=list(wanted.keep),
            unmatched=list(wanted.unmatched),
            snapshot={
                "provider_name": artist.provider_name,
                "disambiguation": artist.disambiguation,
                "credited": sorted(artist.credited),
                "spellings": artist.written,
                "tracks": artist.tracks,
                "to_change": body["to_change"],
            },
            # After the lock, so that a run already loading does not count as after this.
            decided_at=func.clock_timestamp(),
        )
    )
    session.flush()


def undo(session: Session, library_id: UUID, identity: Identity, mapping_id: UUID) -> None:
    lock_review(session, library_id)
    mapping = next((m for m in _history(session, library_id, identity) if m.id == mapping_id), None)
    if mapping is None:
        raise LookupError("No such mapping.")
    if mapping.revoked_at is not None:
        raise MappingRefusedError(
            "mapping_changed",
            "This has changed since you opened it. Load it again.",
            invalid=False,
        )
    _end(session, mapping, "owner_revoked")


def linked(
    session: Session, library_id: UUID, run_id: UUID | None, groups: Collection[str]
) -> dict[str, list[dict[str, str]]]:
    """The artists written in each group of spellings (:func:`spelling_group`)."""
    found: dict[str, list[dict[str, str]]] = {}
    for artist in sorted(artists(session, library_id, run_id).values(), key=_order):
        for group in _groups(artist.written).intersection(groups):
            found.setdefault(group, []).append(
                {
                    "provider": artist.identity[0],
                    "artist_id": artist.identity[1],
                    "name": artist.name,
                }
            )
    return found


def _groups(values: Iterable[str]) -> set[str]:
    return {group for value in values if (group := spelling_group(value))}


def _order(artist: Artist) -> tuple[str, str]:
    return artist.name.casefold(), artist.identity[1]
