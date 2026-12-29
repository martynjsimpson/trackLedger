"""What is wrong with the tags already there, as pure functions (ADR-0070 to 0072).

A value that is merely unusual is never a problem, and a blank one is never
reported here.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from rapidfuzz import fuzz

from trackledger.planning.artists import Identity, spelling_form
from trackledger.planning.credits import (
    BRACKET,
    core_title,
    guests_in,
    is_dashed_version,
    is_version,
    key,
    main_artist,
    words,
)

__all__ = [
    "VALUE_FIELDS",
    "Problem",
    "copy_disagreement",
    "filename_problem",
    "is_numbered_title",
    "reason_words",
    "spelling_group",
    "spellings",
    "value_problem",
]

#: The fields whose values are checked on their own.
VALUE_FIELDS: Final = (
    "artist",
    "title",
    "album",
    "album_artist",
    "genre",
    "year",
    "track_number",
    "disc_number",
    "bpm",
)
_NAMES: Final = ("artist", "title", "album", "album_artist", "genre")

_UNKNOWN: Final = {
    "artist": {
        "unknown artist",
        "unknown",
        "various artists",
        "various",
        "va",
        "v.a.",
        "v/a",
        "no artist",
        "artist",
        "<unknown>",
    },
    "album_artist": {"unknown artist", "unknown", "no artist", "<unknown>"},
    "title": {"unknown title", "unknown", "no title", "unknown track", "<unknown>"},
    "album": {"unknown album", "unknown", "no album", "<unknown>", "n/a"},
    "genre": {"unknown", "unknown genre", "genre", "<unknown>"},
}
_TRACK_NUMBER = re.compile(r"(audio\s?)?(?:track|titel|piste|pista)[ _-]?(\d{1,3})", re.I)
_WEB = re.compile(r"https?://\S|\bwww\.\S+\.\S", re.I)
_AGREES: Final = 85
_DIFFERS: Final = 60


@dataclass(frozen=True, slots=True)
class Problem:
    kind: str
    reason: str
    #: What it should perhaps say instead, or what says otherwise.
    other: str | None = None


def is_numbered_title(title: str | None) -> bool:
    return bool(_TRACK_NUMBER.fullmatch((title or "").strip()))


def _unknown(field: str, value: str | None) -> bool:
    if not value:
        return False
    bare = re.sub(r"^[\[(]\s*|\s*[\])]$", "", value.strip()).casefold()
    return bare in _UNKNOWN.get(field, ())


def _decoded(value: str) -> str | None:
    """What a value saved in the wrong encoding should read."""
    if value.isascii():
        return None
    for encoding in ("cp1252", "latin-1"):
        try:
            read = value.encode(encoding).decode("utf-8")
        except UnicodeError:
            continue
        if read != value:
            return read
    return None


def value_problem(
    field: str,
    value: str,
    tags: Mapping[str, str | None],
    *,
    latest_year: int,
    numbered: bool = False,
) -> Problem | None:
    """What is wrong with one value on its own.

    ``numbered`` says the folder holds other titles that are only a track number.
    """
    if _unknown(field, value):
        return Problem("placeholder", "stands_for_unknown")
    if field == "title":
        artist, album = tags.get("artist"), tags.get("album")
        weak = not artist or _unknown("artist", artist) or not album or _unknown("album", album)
        number = _TRACK_NUMBER.fullmatch(value.strip())
        if number and (number[1] or number[2].startswith("0") or weak or numbered):
            return Problem("placeholder", "track_number_as_title")
        if weak and re.fullmatch(r"untitled|0\d", value.strip(), re.I):
            return Problem("placeholder", "not_a_real_title")
    if "�" in value or any(unicodedata.category(c) == "Cc" for c in value):
        return Problem("malformed", "unreadable_characters")
    if field in _NAMES:
        return _name_problem(field, value, tags)
    return _number_problem(field, value.strip(), latest_year)


def _name_problem(field: str, value: str, tags: Mapping[str, str | None]) -> Problem | None:
    if read := _decoded(value):
        return Problem("malformed", "wrong_encoding", read)
    letters = [c for c in value if c.isalpha()]
    if len(letters) >= 6 and all("À" <= c <= "ÿ" for c in letters):
        return Problem("malformed", "wrong_encoding")
    if _WEB.search(value):
        return Problem("malformed", "web_address")
    # "print()" and an album called "( )" are written that way.
    if re.search(r"\s(?:\(\s*\)|\[\s*\])", value) and words(value):
        return Problem("malformed", "empty_brackets")
    unclosed = re.search(r"[(\[]([^()\[\]]*)$", value)
    if unclosed and len([c for c in unclosed[1] if c.isalpha()]) >= 3:
        return Problem("malformed", "bracket_not_closed")
    if field == "genre" and re.fullmatch(r"\(?\d{1,3}\)?", value):
        return Problem("malformed", "genre_code")
    artist = tags.get("artist")
    if field == "title" and artist and " - " in value:
        head, _, tail = value.partition(" - ")
        if words(head) == words(artist) and words(tail):
            return Problem("malformed", "artist_in_title")
    return None


def _number_problem(field: str, value: str, latest_year: int) -> Problem | None:
    if field == "year":
        year = re.match(r"(\d{4})(?:$|[-/. T]\d)", value)
        if not year or not 1877 <= int(year[1]) <= latest_year:
            return Problem("malformed", "not_a_year")
    elif field in ("track_number", "disc_number"):
        if value.isdecimal() and int(value) == 0:
            return Problem("placeholder", "zero")
        number = re.fullmatch(r"(\d{1,4})(?:\s*/\s*(\d{1,4}))?", value)
        if not number:
            # A side of a record, such as A1.
            if re.fullmatch(r"[A-Za-z]{1,2}\d{0,2}", value):
                return None
            return Problem("malformed", "not_a_number")
        if number[2] and int(number[2]) and int(number[1]) > int(number[2]):
            return Problem("malformed", "past_the_total")
    elif field == "bpm":
        try:
            tempo = float(value.replace(",", "."))
        except ValueError:
            return Problem("malformed", "not_a_number")
        if tempo == 0:
            return Problem("placeholder", "zero")
        if not 20 <= tempo <= 400:
            return Problem("malformed", "impossible_tempo")
    return None


_NUMBERING: Final = re.compile(
    r"^\s*(?:(?:cd|disc|disk|side)\s*\d+[\s._-]*)?"
    r"(?:\d{1,2}[-.]\d{2}\s+|(?:\d{1,3}\s*[-._)\]]\s*)+|[a-h]\d{0,2}\s+-\s+)?",
    re.I,
)
#: A part of a file name that only numbers it.
_LABEL: Final = re.compile(r"(?:(?:cd|disc|disk|side)\s*)?(?:[a-h]?\d+|[a-h])?[\s._-]*", re.I)


def _scripts(value: str) -> set[str]:
    return {unicodedata.name(c, " ").split(" ", 1)[0] for c in value if c.isalpha()}


def _agree(one: str, other: str) -> bool | None:
    """Whether two values name the same thing; None when it cannot be said."""
    left, right = words(one), words(other)
    mine, theirs = _scripts(one), _scripts(other)
    # A transliteration cannot be compared letter by letter.
    if not left or not right or (mine and theirs and not mine & theirs):
        return None
    if set(left) <= set(right) or set(right) <= set(left) or "".join(left) == "".join(right):
        return True
    ratio = fuzz.token_set_ratio(" ".join(left), " ".join(right))
    return True if ratio >= _AGREES else False if ratio < _DIFFERS else None


def filename_problem(
    path: str,
    artist: str | None,
    title: str | None,
    known: Callable[[str], bool],
    album: str | None = None,
    album_artist: str | None = None,
) -> tuple[str, Problem] | None:
    """``(field, problem)`` where the file name says otherwise.

    ``known`` says whether the key of a name is another track's artist.
    """
    folders, _, name = path.rpartition("/")
    stem = name.rsplit(".", 1)[0].replace("_", " ")
    # Track and disc numbers, or a side of a record such as "A - " or "B2 - ".
    stem = _NUMBERING.sub("", stem)
    parts = [part.strip() for part in stem.split(" - ")]
    while len(parts) > 1 and _LABEL.fullmatch(parts[0]):
        del parts[0]
    if len(parts) == 3 and is_dashed_version(parts[2]):
        parts = parts[:2]
    if len(parts) != 2 or not artist or not title:
        return None
    named_artist, named_title = main_artist(parts[0]), core_title(parts[1])
    tag_artist, tag_title = main_artist(artist), core_title(title)
    same_artist = _agree(named_artist, tag_artist)
    same_title = _agree(named_title, tag_title)
    if same_artist is False:
        if any(_agree(named_artist, guest) for guest in guests_in(artist, title) or ()):
            same_artist = True
        elif any(
            value and _agree(named_artist, value)
            for value in (album, album_artist, folders.rpartition("/")[2])
        ):
            same_artist = None
    says = "filename_disagrees"
    if same_artist is False and same_title is False:
        if _agree(named_artist, tag_title) and _agree(named_title, tag_artist):
            if known(key(named_artist)) and not known(key(tag_artist)):
                return "artist", Problem("conflicting", "swapped_with_title", named_artist)
            return None
        if not known(key(named_artist)):
            return None
        return "title", Problem("conflicting", says, f"{named_artist} - {named_title}")
    if same_artist and same_title is False:
        return "title", Problem("conflicting", says, named_title)
    if same_title and same_artist is False:
        return "artist", Problem("conflicting", says, named_artist)
    return None


def _version_words(title: str) -> set[str]:
    found = [m for m in BRACKET.findall(title) if is_version(m)]
    _head, separator, tail = title.rpartition(" - ")
    if separator and is_dashed_version(tail):
        found.append(tail)
    return {word for version in found for word in words(version)}


def copy_disagreement(field: str, mine: str | None, theirs: str | None) -> bool:
    """Whether an identical copy says otherwise about the artist or title."""
    if not mine or not theirs:
        return False
    if field == "artist":
        return _agree(main_artist(mine), main_artist(theirs)) is False
    versions, others = _version_words(mine), _version_words(theirs)
    if versions and others and versions != others:
        return True
    return _agree(core_title(mine), core_title(theirs)) is False


def spelling_group(value: str) -> str:
    """What spellings of one name share; empty for a value too short to compare."""
    form = spelling_form(value)
    return form if len(form) >= 3 else ""


def spellings(
    counts: Mapping[str, int],
    kept: Collection[str] = (),
    owners: Mapping[str, set[Identity]] = MappingProxyType({}),
) -> dict[str, tuple[str, int]]:
    """``{spelling: (most common other spelling, its tracks)}`` for what to report.

    Every spelling of a name but the most common; all of them when two are equal.
    Never one the owner ``kept``, nor two that ``owners`` gives different artists.
    """
    groups: dict[str, list[tuple[int, str]]] = {}
    for value, count in counts.items():
        if found := spelling_group(value):
            groups.setdefault(found, []).append((count, value))
    reported = {}
    for group in groups.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda one: (-one[0], one[1]))
        for count, value in group:
            if value in kept:
                continue
            mine = owners.get(value)
            for other_count, other in group:
                theirs = owners.get(other)
                if other != value and not (mine and theirs and mine.isdisjoint(theirs)):
                    if count <= other_count:
                        reported[value] = (other, other_count)
                    break
    return reported


_WORDS: Final = {
    "track_number_as_title": "The title is only a track number.",
    "not_a_real_title": "This is not a real title.",
    "stands_for_unknown": "This stands for an unknown value.",
    "zero": "Zero is not a real number here.",
    "unreadable_characters": "It has characters that cannot be read.",
    "wrong_encoding": "It looks as if it was saved in the wrong encoding.",
    "web_address": "It holds a web address.",
    "empty_brackets": "It has empty brackets.",
    "bracket_not_closed": "A bracket is not closed.",
    "artist_in_title": "The title starts with the artist.",
    "not_a_year": "This is not a year.",
    "not_a_number": "This is not a number.",
    "past_the_total": "The number is larger than the total.",
    "genre_code": "The genre is a number, not a name.",
    "impossible_tempo": "This tempo is not possible.",
    "swapped_with_title": "The file name has the artist and title the other way round.",
    "role_disagrees": "The match and the tags give this name different roles.",
    "role_unclear": "One name is both the artist and a featured artist.",
    "guest_spelled_two_ways": "The featured artist is spelled two ways.",
    "guest_list_unclear": "It is unclear where one featured name ends.",
    "credit_inside_version": "The featured artist is inside a version label.",
    "guest_and_version_joined": "The featured artist and the version run together.",
    "with_unclear": '"with" may or may not mean a featured artist.',
    "may_mean_feet": '"ft" may mean feet here.',
    "brackets_unclear": "The brackets are unclear.",
    "text_after_guest": "There is text after the featured artist.",
    "separator_left": "Moving the featured artist would leave punctuation on its own.",
    "no_guest_name": "No featured artist is named.",
    "credit_unclear": "The featured artist cannot be read safely.",
    "no_title": "There is no title to put the featured artist in.",
    "nothing_left": "Nothing would be left without the featured artist.",
    "words_would_change": "Tidying would change the words.",
    "too_long": "The tidied value would be too long.",
    "may_be_cut_off": "A value may have been cut off when it was read.",
    "not_stable": "Tidying would not settle on one result.",
}


def reason_words(field: str, reason: str, other: str | None, other_tracks: int | None) -> str:
    """The reason as a whole sentence, with the fact behind it."""
    match reason:
        case "wrong_encoding" if other:
            return f"Saved in the wrong encoding. It should read {other}."
        case "filename_disagrees":
            return f"The file name says {other}."
        case "copy_disagrees":
            return f"An identical copy says {other}."
        case "spelled_differently":
            tracks = "1 track" if other_tracks == 1 else f"{other_tracks} tracks"
            said = f"Also spelled {other} on {tracks}."
            if field in ("artist", "album_artist"):
                said += " These may be different artists."
            return said
    return _WORDS[reason]
