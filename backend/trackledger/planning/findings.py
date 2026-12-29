"""Looking for tag problems during a simulation, and storing what is found (ADR-0070)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from sqlalchemy import and_, func, select

from trackledger.enrichment.effective import effective_answers
from trackledger.persistence.catalogue import File, FileKind, FileState, FileTags
from trackledger.persistence.planning import ActionType, ArtistMapping
from trackledger.planning.artists import (
    Book,
    Chosen,
    Credited,
    Identity,
    locate,
    name_key,
)
from trackledger.planning.credits import key, main_artist
from trackledger.planning.problems import (
    VALUE_FIELDS,
    Problem,
    copy_disagreement,
    filename_problem,
    is_numbered_title,
    spellings,
    value_problem,
)

if TYPE_CHECKING:
    import psycopg
    from sqlalchemy.orm import Session

    from trackledger.planning.answers import Answers
    from trackledger.planning.proposal import ProposedAction

__all__ = [
    "LibraryTags",
    "Row",
    "credit_row",
    "credited",
    "proposed_rows",
    "read_artists",
    "read_library",
    "track_rows",
    "write",
]

_NUMBERED_IN_FOLDER = 3
_COLUMNS = (
    "library_id",
    "run_id",
    "file_id",
    "revision_id",
    "action_id",
    "field",
    "kind",
    "reason",
    "value",
    "other",
    "other_file_id",
    "other_tracks",
)


@dataclass(frozen=True, slots=True)
class LibraryTags:
    """What one track's problems are judged against."""

    #: Tracks naming each artist, by the key of the name before any guest.
    artists: Mapping[str, int]
    #: ``{spelling: (other spelling, its tracks)}``.
    names: Mapping[str, tuple[str, int]]
    genres: Mapping[str, tuple[str, int]]
    #: Keyed by ``(artist key, album)``.
    albums: Mapping[tuple[str, str], tuple[str, int]]
    numbered_folders: frozenset[str]
    latest_year: int

    def knows(self, name_key: str) -> bool:
        return self.artists.get(name_key, 0) > 0


@dataclass(frozen=True, slots=True)
class Row:
    track: Answers
    field: str
    problem: Problem
    value: str | None
    action_id: UUID | None = None
    other_file_id: UUID | None = None
    other_tracks: int | None = None


def _value(track: Answers, name: str) -> str | None:
    return (track.tags.get(name) or "").strip() or None


def _folder(path: str) -> str:
    return path.rpartition("/")[0]


def _album_artist_key(artist: str | None, album_artist: str | None) -> str:
    return key(main_artist(album_artist or artist))


_ARTIST_COLUMNS = (
    "library_id",
    "run_id",
    "file_id",
    "revision_id",
    "field",
    "written",
    "provider",
    "artist_id",
    "credited",
    "provider_name",
    "disambiguation",
    "recording_id",
)


@dataclass(frozen=True, slots=True)
class Artists:
    """What one run knows of the library's artists."""

    book: Book
    #: Exact spellings the owner keeps.
    kept: Collection[str]
    #: The artists found written as each spelling.
    owners: Mapping[str, set[Identity]]


def credited(artist_credit: Iterable[Mapping[str, Any]]) -> tuple[Credited, ...]:
    """The artists of a stored match's credit."""
    return tuple(
        Credited(
            artist_id=part.get("artist_id"),
            name=part["name"],
            provider_name=part.get("artist_name") or part["name"],
            disambiguation=part.get("disambiguation"),
        )
        for part in artist_credit
    )


def read_artists(session: Session, library_id: UUID, run_id: UUID | None) -> Artists:
    """Find every track's artists, store them for this run and return what tidying needs."""
    mappings = {
        (row.provider, str(row.artist_id)): Chosen(
            row.name, frozenset(row.change), frozenset(row.keep), frozenset(row.unmatched)
        )
        for row in session.scalars(
            select(ArtistMapping).where(
                ArtistMapping.library_id == library_id, ArtistMapping.revoked_at.is_(None)
            )
        )
    }
    looking = Book.of(mappings)
    answered = effective_answers(library_id)
    decision = answered.c
    rows: list[tuple[Any, ...]] = []
    known: dict[str, set[Identity]] = {}
    owners: dict[str, set[Identity]] = {}
    for track in session.execute(
        select(
            File.id,
            File.current_revision_id,
            FileTags.artist,
            FileTags.title,
            FileTags.album_artist,
            decision.provider,
            decision.recording_id,
            decision.snapshot["artist_credit"].label("credit"),
        )
        .join(FileTags, FileTags.revision_id == File.current_revision_id)
        # The accepted match that counts, as a simulation loads it.
        .outerjoin(
            answered,
            and_(
                decision.file_id == File.id,
                decision.revision_id == File.current_revision_id,
                decision.kind == "match",
                decision.recording_id.is_not(None),
            ),
        )
        .where(
            File.library_id == library_id,
            File.state == FileState.PRESENT.value,
            File.kind == FileKind.AUDIO_SUPPORTED.value,
        )
    ):
        head = (library_id, run_id, track.id, track.current_revision_id)
        tags = {
            "artist": (track.artist or "").strip(),
            "title": (track.title or "").strip(),
            "album_artist": (track.album_artist or "").strip(),
        }
        if track.recording_id is None:
            for name in ("artist", "album_artist"):
                if main := main_artist(tags[name]):
                    rows.append((*head, name, main, None, None, None, None, None, None))
            continue
        parts = credited(track.credit)
        places = locate(
            tags["artist"],
            tags["title"],
            tags["album_artist"],
            parts,
            track.provider,
            looking,
        )
        found: dict[int, list[tuple[str, str | None]]] = {}
        for place in places:
            written = tags[place.field][place.start : place.end]
            found.setdefault(place.index, []).append((place.field, written))
        for index, part in enumerate(parts):
            if part.artist_id is None:
                continue
            identity = (track.provider, part.artist_id)
            for value in (part.name, part.provider_name):
                known.setdefault(name_key(value), set()).add(identity)
            for name, written in found.get(index, [("artist", None)]):
                if written is not None:
                    known.setdefault(name_key(written), set()).add(identity)
                    owners.setdefault(written, set()).add(identity)
                rows.append(
                    (
                        *head,
                        name,
                        written,
                        *identity,
                        part.name,
                        part.provider_name,
                        part.disambiguation,
                        track.recording_id,
                    )
                )
    if run_id is not None:
        _copy(session, "track_artist", _ARTIST_COLUMNS, rows)
    return Artists(
        book=Book.of(mappings, known),
        kept=frozenset(spelling for chosen in mappings.values() for spelling in chosen.keep),
        owners=owners,
    )


def read_library(
    session: Session, library_id: UUID, latest_year: int, known_artists: Artists
) -> LibraryTags:
    def grouped(*columns: Any, where: Any = None) -> list[Any]:
        query = (
            select(*columns, func.count().label("tracks"))
            .select_from(File)
            .join(FileTags, FileTags.revision_id == File.current_revision_id)
            .where(
                File.library_id == library_id,
                File.state == FileState.PRESENT.value,
                File.kind == FileKind.AUDIO_SUPPORTED.value,
            )
            .group_by(*columns)
        )
        if where is not None:
            query = query.where(where)
        return list(session.execute(query))

    names: Counter[str] = Counter()
    for column in (FileTags.artist, FileTags.album_artist):
        for value, tracks in grouped(column, where=column.is_not(None)):
            if name := main_artist(value.strip()):
                names[name] += tracks
    artists: Counter[str] = Counter()
    for name, tracks in names.items():
        artists[key(name)] += tracks

    genres = {
        value.strip(): tracks
        for value, tracks in grouped(FileTags.genre, where=FileTags.genre.is_not(None))
    }
    albums: dict[str, Counter[str]] = {}
    for artist, album_artist, album, tracks in grouped(
        FileTags.artist, FileTags.album_artist, FileTags.album, where=FileTags.album.is_not(None)
    ):
        mine = albums.setdefault(_album_artist_key(artist, album_artist), Counter())
        mine[album.strip()] += tracks

    # A first sieve: the rule itself is applied below.
    numbered = Counter(
        _folder(path)
        for path, title in session.execute(
            select(File.relative_path, FileTags.title)
            .join(FileTags, FileTags.revision_id == File.current_revision_id)
            .where(
                File.library_id == library_id,
                File.state == FileState.PRESENT.value,
                FileTags.title.regexp_match(r"(track|titel|piste|pista)[ _-]?\d", flags="i"),
            )
        )
        if is_numbered_title(title)
    )
    return LibraryTags(
        artists=artists,
        names=spellings(names, known_artists.kept, known_artists.owners),
        genres=spellings(genres),
        albums={
            (artist, album): other
            for artist, counts in albums.items()
            for album, other in spellings(counts).items()
        },
        numbered_folders=frozenset(
            folder for folder, found in numbered.items() if found >= _NUMBERED_IN_FOLDER
        ),
        latest_year=latest_year,
    )


def _known_elsewhere(library: LibraryTags, track: Answers, name_key: str) -> bool:
    own = sum(
        key(main_artist(value)) == name_key
        for name in ("artist", "album_artist")
        if (value := _value(track, name))
    )
    return library.artists.get(name_key, 0) > own


def track_rows(library: LibraryTags, track: Answers, copies: Iterable[Answers]) -> list[Row]:
    """At most one problem per field of one track, the plainest first.

    ``copies`` are the other files holding identical audio; none for a file that
    is to be removed.
    """
    found: dict[str, Row] = {}

    def add(name: str, problem: Problem, **extra: Any) -> None:
        found.setdefault(name, Row(track, name, problem, _value(track, name), **extra))

    numbered = _folder(track.relative_path) in library.numbered_folders
    for name in VALUE_FIELDS:
        if value := _value(track, name):
            problem = value_problem(
                name, value, track.tags, latest_year=library.latest_year, numbered=numbered
            )
            if problem is not None:
                add(name, problem)

    named = filename_problem(
        track.relative_path,
        _value(track, "artist"),
        _value(track, "title"),
        lambda name_key: _known_elsewhere(library, track, name_key),
        _value(track, "album"),
        _value(track, "album_artist"),
    )
    if named is not None:
        add(*named)

    for other in sorted(copies, key=lambda c: (c.relative_path, str(c.file_id))):
        for name in ("artist", "title"):
            theirs = _value(other, name)
            if copy_disagreement(name, _value(track, name), theirs):
                add(
                    name,
                    Problem("conflicting", "copy_disagrees", theirs),
                    other_file_id=other.file_id,
                )

    def spelled(name: str, other: tuple[str, int] | None) -> None:
        if other is not None:
            add(
                name,
                Problem("spelled", "spelled_differently", other[0]),
                other_tracks=other[1],
            )

    for name in ("artist", "album_artist"):
        if value := _value(track, name):
            spelled(name, library.names.get(main_artist(value)))
    if genre := _value(track, "genre"):
        spelled("genre", library.genres.get(genre))
    if album := _value(track, "album"):
        artist = _album_artist_key(_value(track, "artist"), _value(track, "album_artist"))
        spelled("album", library.albums.get((artist, album)))
    return list(found.values())


def proposed_rows(library: LibraryTags, track: Answers, action: ProposedAction) -> list[Row]:
    """What is wrong with the values a proposal would write."""
    if action.type != ActionType.SET_TAG_FIELDS.value:
        return []
    after = {change["field"]: change["after"] for change in action.changes}
    tags = {**track.tags, **after}
    rows = []
    for name, value in after.items():
        if name not in VALUE_FIELDS or not value:
            continue
        problem = value_problem(
            name,
            value,
            tags,
            latest_year=library.latest_year,
            numbered=_folder(track.relative_path) in library.numbered_folders,
        )
        if problem is not None and problem.kind in ("placeholder", "malformed"):
            rows.append(Row(track, name, problem, value, action_id=action.id))
    return rows


def credit_row(track: Answers, reason: str) -> Row:
    return Row(track, "credit", Problem("credit", reason), _value(track, "title"))


def _copy(
    session: Session, table: str, columns: tuple[str, ...], rows: Iterable[tuple[Any, ...]]
) -> None:
    statement = f"COPY {table} ({', '.join(columns)}) FROM STDIN"
    # COPY is the driver's own, which the pooled connection passes through.
    cursor = cast("psycopg.Cursor[Any]", session.connection().connection.cursor())
    with cursor, cursor.copy(statement) as copy:
        for row in rows:
            copy.write_row(row)


def write(session: Session, library_id: UUID, run_id: UUID, rows: list[Row]) -> None:
    if not rows:
        return
    _copy(
        session,
        "metadata_problem",
        _COLUMNS,
        (
            (
                library_id,
                run_id,
                row.track.file_id,
                row.track.revision_id,
                row.action_id,
                row.field,
                row.problem.kind,
                row.problem.reason,
                row.value,
                row.problem.other,
                row.other_file_id,
                row.other_tracks,
            )
            for row in rows
        ),
    )
