"""Projected paths from a naming template. Pure: no session and no file access.

A path depends only on the template, the file's tags and its own extension
(ADR-0050), so nothing here may look at another file except :func:`clashes`,
which reports and never renames.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from itertools import takewhile
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, Final

from trackledger.catalogue.traversal import ALWAYS_PRUNED, normalise_path

if TYPE_CHECKING:
    from collections.abc import Hashable, Iterable, Iterator, Mapping

__all__ = [
    "ENGINE",
    "EXAMPLES",
    "FIELDS",
    "FILENAME_PRESETS",
    "FOLDER_PRESETS",
    "Clash",
    "Problem",
    "Rendered",
    "Template",
    "TemplateError",
    "clashes",
    "field_values",
    "swaps",
]

#: The version of the rendering. A change to how a pattern renders needs a new one.
ENGINE: Final = 1

_TAIL: Final = "{song}[ (feat. {guests})][ ({version})]"
#: Preset key to ``(label, pattern)``.
FOLDER_PRESETS: Final = {
    "flat": ("No folders", ""),
    "artist": ("Artist", "{main_artist}"),
    "alphabetical_artist": ("Initial, then artist", "{initial}/{main_artist}"),
    "artist_album": ("Artist, then album", "{album_artist}/{album}"),
}
FILENAME_PRESETS: Final = {
    "artist_title": ("Artist - Title", "{main_artist} - " + _TAIL),
    "number_title": ("Number - Title", "[{number} - ]" + _TAIL),
    "number_artist_title": ("Number - Artist - Title", "[{number} - ]{main_artist} - " + _TAIL),
}

#: Field name to ``(label, needs_brackets)``. A field that needs brackets can be empty.
FIELDS: Final = {
    "artist": ("Artist", False),
    "main_artist": ("Artist without guests", False),
    "album_artist": ("Album artist", False),
    "initial": ("Artist's initial", False),
    "album": ("Album", False),
    "year": ("Year", False),
    "genre": ("Genre", False),
    "title": ("Title", False),
    "song": ("Title without guests or version", False),
    "guests": ("Guest artists", True),
    "version": ("Version", True),
    "number": ("Disc and track number", True),
    "track": ("Track number", True),
    "disc": ("Disc number", True),
    "bpm": ("BPM", True),
    "musical_key": ("Musical key", True),
}

#: Tags for the sample render in the editor.
EXAMPLES: Final[tuple[dict[str, str], ...]] = (
    {"artist": "Artist feat. Guest", "title": "Title (Version)"},
    {"artist": "Artist", "title": "Title (feat. Guest) (Version)"},
    {"title": "Title"},
    {"artist": "Artist", "title": "Title"},
    {"artist": "Artist", "album": "Album"},
    {
        "artist": "Artist",
        "title": "Title",
        "album": "Album",
        "track_number": "3/12",
        "disc_number": "2/2",
    },
    {"artist": "AC/DC", "title": "Title", "album": "Album"},
    {
        "artist": "Artist",
        "title": "Title",
        "album": "Compilation",
        "album_artist": "Various Artists",
        "track_number": "7",
    },
)

#: Fields that always give text, and the fallback each one uses.
_FALLBACK_OF: Final = {
    "artist": "artist",
    "main_artist": "artist",
    "album_artist": "artist",
    "initial": "artist",
    "album": "album",
    "year": "year",
    "genre": "genre",
}
_ARTISTS: Final = frozenset({"artist", "main_artist", "album_artist"})
#: Fields that hold only part of a tag, and what must appear with them.
_PARTS: Final = {"main_artist": ("guests",), "song": ("guests", "version")}
_MAX_FOLDERS: Final = 8

_WINDOWS: Final = re.compile(r"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(?=\.|$)", re.IGNORECASE)
_FORBIDDEN: Final = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f]')
_INVISIBLE: Final = re.compile("[\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]")
_WORDS: Final = r"(?:feat\.?|ft\.?|featuring)"
_BRACKETED: Final = re.compile(rf"\s*[(\[]\s*{_WORDS}\s+([^()\[\]]+?)\s*[)\]]", re.IGNORECASE)
_IN_ARTIST: Final = re.compile(rf"\s+{_WORDS}\s+(.+)$", re.IGNORECASE)
# Stricter than in an artist: "Feat" and "Ft." are also ordinary words in titles.
_IN_TITLE: Final = re.compile(
    r"\s+(?:feat\.|featuring)\s+(.+?)(?=\s*[(\[]|\s+-\s|$)", re.IGNORECASE
)
_NUMBER: Final = re.compile(r"\s*(\d{1,4})\s*(?:/\s*(\d*)\s*)?")
_PRUNED: Final = frozenset(normalise_path(name) for name in ALWAYS_PRUNED)

#: ``("text", str)``, ``("field", str)`` or ``("optional", list[_Piece])``.
_Piece = tuple[str, Any]


@dataclass(frozen=True)
class Problem:
    """Why a template is refused. ``position`` is an index into the pattern."""

    where: str
    code: str
    message: str
    position: int | None = None


class TemplateError(ValueError):
    def __init__(self, problems: list[Problem]) -> None:
        super().__init__("; ".join(p.message for p in problems))
        self.problems = problems


@dataclass(frozen=True)
class Rendered:
    """``path`` is None when the file has no title and so stays where it is."""

    path: str | None
    status: str  # moves | unchanged | no_title | reserved
    fallbacks: tuple[str, ...] = ()
    left_out: tuple[str, ...] = ()
    shortened: bool = False

    def notes(self) -> dict[str, Any]:
        return {
            "fallbacks": list(self.fallbacks),
            "left_out": list(self.left_out),
            "shortened": self.shortened,
        }


def _parse(pattern: str, where: str) -> list[list[_Piece]]:
    """One list of pieces per path segment. Only a literal '/' breaks a segment."""
    problems: list[Problem] = []
    segments: list[list[_Piece]] = [[]]
    target = segments[-1]
    opened: int | None = None
    i = 0

    def bad(code: str, message: str, at: int) -> None:
        problems.append(Problem(where, code, message, at))

    def text(char: str) -> None:
        if target and target[-1][0] == "text":
            target[-1] = ("text", target[-1][1] + char)
        else:
            target.append(("text", char))

    while i < len(pattern):
        c = pattern[i]
        if c in "[]{}" and pattern[i : i + 2] == c * 2:
            text(c)
            i += 2
            continue
        if c == "{":
            end = pattern.find("}", i)
            if end < 0:
                bad("unclosed_field", "A { has no matching }.", i)
                break
            name = pattern[i + 1 : end]
            if name not in FIELDS:
                bad("unknown_field", f"There is no field called {{{name}}}.", i)
            else:
                target.append(("field", name))
                if opened is None and FIELDS[name][1]:
                    bad(
                        "needs_brackets",
                        f"Put {{{name}}} inside [ ], because not every track has one.",
                        i,
                    )
            i = end + 1
            continue
        if c == "}":
            bad("stray_brace", "A } has no matching {.", i)
        elif c == "[":
            if opened is not None:
                bad("nested", "One [ ] cannot be inside another.", i)
            else:
                opened = i
                inner: list[_Piece] = []
                target.append(("optional", inner))
                target = inner
        elif c == "]":
            if opened is None:
                bad("stray_bracket", "A ] has no matching [.", i)
            else:
                if not any(kind == "field" for kind, _ in target):
                    bad("empty_optional", "[ ] must contain a field.", opened)
                opened, target = None, segments[-1]
        elif c == "/" and where == "filename":
            bad(
                "slash_in_filename",
                "A filename cannot contain /. Put folders in the folder pattern.",
                i,
            )
        elif c == "/" and opened is not None:
            bad("slash_in_optional", "[ ] cannot contain /.", i)
        elif c == "/":
            segments.append([])
            target = segments[-1]
        elif _FORBIDDEN.match(c) or _INVISIBLE.match(c):
            bad("forbidden_character", f"{c!r} cannot be used in a file or folder name.", i)
        else:
            text(c)
        i += 1
    if opened is not None:
        bad("unclosed_bracket", "A [ has no matching ].", opened)
    if pattern == "" and where == "folder":
        return []
    if not problems:
        for segment in segments:
            literal = "".join(v for k, v in segment if k == "text").strip()
            if not any(k == "field" for k, _ in segment) and literal in ("", ".", ".."):
                bad(
                    "empty_name",
                    "Every folder and filename needs some text or a field that always has a "
                    "value. Folders cannot be empty, '.' or '..', and a pattern cannot start "
                    "or end with /.",
                    0,
                )
                break
    if len(segments) > _MAX_FOLDERS:
        bad("too_deep", f"Use at most {_MAX_FOLDERS} folders.", 0)
    if problems:
        raise TemplateError(problems)
    return segments


def _fields_in(pieces: list[_Piece]) -> Iterator[str]:
    for kind, item in pieces:
        if kind == "optional":
            yield from _fields_in(item)
        elif kind == "field":
            yield item


def _collapse(value: str | None) -> str:
    return " ".join(unicodedata.normalize("NFC", value or "").split())


def _version(title: str) -> tuple[str, str]:
    """Split off the last bracketed group, when the title ends with one and has text before it."""
    if title[-1:] not in (")", "]"):
        return title, ""
    depth = 0
    for i in range(len(title) - 1, -1, -1):
        depth += (title[i] in ")]") - (title[i] in "([")
        if depth == 0:
            base, inner = title[:i].strip(), title[i + 1 : -1].strip()
            return (base, inner) if base and inner else (title, "")
    return title, ""


def _merge(guests: list[str]) -> str:
    """Guests named twice, in the artist and again in the title, are written once."""
    kept: list[str] = []
    seen: list[set[str]] = []
    for guest in guests:
        words = {w for w in re.findall(r"\w+", guest.casefold()) if w not in ("and", "x", "with")}
        for i, other in enumerate(seen):
            if words <= other:
                break
            if other <= words:
                kept[i], seen[i] = guest, words
                break
        else:
            kept.append(guest)
            seen.append(words)
    return ", ".join(kept)


def _numbered(value: str | None, digits: int) -> tuple[str, bool]:
    """``(text, the only one of its set)``. Anything that is not a plain number is kept."""
    value = _collapse(value)
    match = _NUMBER.fullmatch(value)
    if not match:
        return value, False
    if int(match[1]) == 0:
        return "", False
    return str(int(match[1])).zfill(digits), match[2] == "1"


def field_values(rules: Mapping[str, Any], tags: Mapping[str, str | None]) -> dict[str, str]:
    """Every field's text, '' when the tags do not give one. Fallbacks come later."""
    out = {
        name: _collapse(tags.get(name))
        for name in ("artist", "title", "album", "genre", "bpm", "musical_key")
    }
    guests: list[str] = []

    def take(pattern: re.Pattern[str], text: str) -> str:
        found = [m[1].strip() for m in pattern.finditer(text)]
        rest = " ".join(pattern.sub(" ", text).split())
        if found and rest:
            guests.extend(found)
            return rest
        return text

    out["main_artist"] = take(_IN_ARTIST, take(_BRACKETED, out["artist"]))
    out["song"], out["version"] = _version(take(_IN_TITLE, take(_BRACKETED, out["title"])))
    out["guests"] = _merge(guests)
    out["album_artist"] = _collapse(tags.get("album_artist")) or out["main_artist"]
    year = _collapse(tags.get("year"))
    out["year"] = year[:4] if re.match(r"\d{4}(\D|$)", year) else year
    out["track"], _ = _numbered(tags.get("track_number"), rules["track_digits"])
    disc, only = _numbered(tags.get("disc_number"), 1)
    out["disc"] = "" if only else disc
    out["number"] = "-".join(filter(None, (out["disc"], out["track"]))) if out["track"] else ""
    return out


def _article(rules: Mapping[str, Any], name: str) -> tuple[str, str]:
    """``(leading article, the rest)``; the article is '' when there is none."""
    for article in rules["articles"]:
        rest = name[len(article) :].strip()
        if name.casefold().startswith(article.casefold() + " ") and rest:
            return name[: len(article)], rest
    return "", name


def _initial(rules: Mapping[str, Any], artist: str) -> str:
    for char in unicodedata.normalize("NFKD", _article(rules, artist)[1]):
        if char.isalpha():
            return unicodedata.normalize("NFC", char.upper())
        if char.isdigit():
            break
    return "0-9"


def _finish(name: str, limit: int, *, stem: bool) -> tuple[str, bool]:
    """Make one segment usable as a name. ``(name, whether it was shortened)``.

    A stem keeps trailing dots, because the extension follows it.
    """
    trailing = " " if stem else ". "
    name = unicodedata.normalize("NFC", " ".join(name.split())).lstrip(". ").rstrip(trailing)
    # Before cutting, so that the added "_" cannot take the name over the limit.
    name = _WINDOWS.sub(lambda m: m[0] + "_", name)
    shortened = len(name.encode()) > limit
    if shortened:
        cut = name.encode()[:limit].decode("utf-8", "ignore")
        # Never end on half of a composed character.
        while cut and (
            unicodedata.combining(name[len(cut)])
            or name[len(cut)] in "\u200d\ufe0f"
            or cut[-1] == "\u200d"
        ):
            cut = cut[:-1]
        name = cut.rstrip(trailing)
    return name or "_", shortened


class Template:
    """A template checked once, then applied to any number of files.

    ``rules`` is a complete, shape-checked template rule set. ``reserved`` is
    the library's quarantine paths and exclusions.
    """

    def __init__(self, rules: Mapping[str, Any], reserved: Iterable[str]) -> None:
        self.rules = rules
        self._reserved_places = frozenset(
            normalise_path(PurePosixPath(p.strip().strip("/")).as_posix())
            for p in reserved
            if p.strip().strip("/")
        )
        problems: list[Problem] = []
        parsed: dict[str, list[list[_Piece]]] = {}
        for where in ("folder", "filename"):
            try:
                parsed[where] = _parse(rules[where]["pattern"], where)
            except TemplateError as exc:
                problems += exc.problems
        for name, value in rules["fallbacks"].items():
            if not value.strip(" .") or _FORBIDDEN.search(value) or _INVISIBLE.search(value):
                problems.append(
                    Problem(
                        f"fallbacks.{name}",
                        "bad_fallback",
                        "Enter text that can be used as a folder name.",
                    )
                )
        if problems:
            raise TemplateError(problems)
        self._folders = parsed["folder"]
        (self._stem,) = parsed["filename"]
        problems = self._lost_parts()
        # The sample render is only meaningful once the template is otherwise sound.
        problems += self._reserved_problems(try_fallbacks=not problems)
        if problems:
            raise TemplateError(problems)

    def _lost_parts(self) -> list[Problem]:
        in_folder = {f for segment in self._folders for f in _fields_in(segment)}
        used = in_folder | set(_fields_in(self._stem))
        problems = []
        for part, needed in _PARTS.items():
            for other in needed:
                if part in used and other not in used:
                    whole = "artist" if part == "main_artist" else "title"
                    problems.append(
                        Problem(
                            "folder" if part in in_folder else "filename",
                            "would_lose",
                            f"{{{part}}} leaves out {{{other}}}. Add [ ({{{other}}})], or use "
                            f"{{{whole}}} for the whole tag.",
                        )
                    )
        if not {"song", "title"} & used:
            problems.append(
                Problem(
                    "filename",
                    "no_title_field",
                    "Use {song} or {title}, or different tracks would get the same name.",
                )
            )
        return problems

    def _reserved_problems(self, *, try_fallbacks: bool) -> list[Problem]:
        literal = [
            _finish(segment[0][1], 255, stem=False)[0]
            if all(kind == "text" for kind, _ in segment)
            else None
            for segment in self._folders
        ]
        fixed = list(takewhile(lambda name: name is not None, literal))
        if self._is_reserved("/".join(filter(None, fixed))) or any(
            name is not None and normalise_path(name) in _PRUNED for name in literal
        ):
            return [
                Problem(
                    "folder",
                    "reserved_place",
                    "This would put files in the quarantine folder or in a folder TrackLedger "
                    "does not scan.",
                )
            ]
        if try_fallbacks and self.render("x.mp3", {"title": "Title"}).status == "reserved":
            return [
                Problem(
                    "fallbacks",
                    "reserved_place",
                    "With these fallbacks, files with missing tags would go in the quarantine "
                    "folder or in a folder TrackLedger does not scan.",
                )
            ]
        return []

    def _is_reserved(self, path: str) -> bool:
        parts = normalise_path(path).split("/")
        return any(
            "/".join(parts[:n]) in self._reserved_places for n in range(1, len(parts) + 1)
        ) or any(part in _PRUNED for part in parts)

    def render(self, current: str, tags: Mapping[str, str | None]) -> Rendered:
        """Where the file now at ``current`` would go. Opens and moves nothing."""
        rules = self.rules
        found = field_values(rules, tags)
        if not found["title"]:
            return Rendered(None, "no_title")
        extension = PurePosixPath(current).suffix
        fallbacks: dict[str, None] = {}
        left_out: dict[str, None] = {}
        found["initial"] = _initial(rules, found["main_artist"] or rules["fallbacks"]["artist"])

        def value(name: str, *, folder: bool) -> str:
            text = found[name]
            source = _FALLBACK_OF.get(name)
            if source and (not text or (name == "initial" and not found["main_artist"])):
                fallbacks[source] = None
                text = text or rules["fallbacks"][source]
            if folder and name in _ARTISTS and rules["article_style"] == "move_to_end":
                article, rest = _article(rules, text)
                text = f"{rest}, {article}" if article else text
            clean = " ".join(_FORBIDDEN.sub(rules["replacement"], _INVISIBLE.sub("", text)).split())
            # A value of only dots or removed characters becomes "_", never nothing.
            return clean if clean.strip(" .") or not text else "_"

        def build(pieces: list[_Piece], *, folder: bool) -> str:
            out = []
            for kind, item in pieces:
                if kind == "text":
                    out.append(item)
                elif kind == "field":
                    out.append(value(item, folder=folder))
                else:
                    missing = [n for k, n in item if k == "field" and not found[n]]
                    if missing:
                        left_out.update(
                            dict.fromkeys(n for n in missing if n not in ("guests", "version"))
                        )
                    else:
                        out.append(build(item, folder=folder))
            return "".join(out)

        limit = rules["max_name_bytes"]
        parts, shortened = [], False
        for segment in self._folders:
            part, cut = _finish(build(segment, folder=True), limit, stem=False)
            parts.append(part)
            shortened |= cut
        stem, cut = _finish(
            build(self._stem, folder=False), limit - len(extension.encode()), stem=True
        )
        path = "/".join((*parts, stem + extension))
        status = "unchanged" if path == current else "moves"
        if self._is_reserved(path):
            status = "reserved"
        return Rendered(path, status, tuple(fallbacks), tuple(left_out), shortened or cut)


@dataclass
class Clash:
    """Names that cannot coexist. ``members`` are ``(file, final path, moves)``."""

    kind: str  # same_destination | occupied | folder_spelling | file_and_folder | swap
    differs_by: str  # nothing | unicode | case
    place: str
    members: list[tuple[Any, str, bool]]


def _differs(spellings: Iterable[str]) -> str:
    found = set(spellings)
    if len(found) == 1:
        return "nothing"
    return "unicode" if len({unicodedata.normalize("NFC", s) for s in found}) == 1 else "case"


def clashes(
    moving: Iterable[tuple[Hashable, str]], staying: Iterable[tuple[Hashable, str]]
) -> list[Clash]:
    """What would collide once every move is made, ignoring case and Unicode form.

    ``moving`` pairs each file with its projected path, ``staying`` with its
    present one. A clash among files that all stay is not reported.
    """
    files: dict[str, list[tuple[Any, str, bool]]] = defaultdict(list)
    within: dict[str, list[tuple[Any, str, bool]]] = defaultdict(list)
    for moves, source in ((True, moving), (False, staying)):
        for ident, path in source:
            files[normalise_path(path)].append((ident, path, moves))
            within[path.rpartition("/")[0]].append((ident, path, moves))
    #: Normalised folder to each spelling of its last name, and the folders under it.
    folders: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for folder in within:
        parts = folder.split("/") if folder else []
        for n in range(1, len(parts) + 1):
            folders[normalise_path("/".join(parts[:n]))][parts[n - 1]].append(folder)

    found = []
    for key, members in files.items():
        if len(members) > 1 and any(m[2] for m in members):
            kind = "same_destination" if all(m[2] for m in members) else "occupied"
            found.append(
                Clash(kind, _differs(m[1] for m in members), min(m[1] for m in members), members)
            )
        if key in folders:
            under = dict.fromkeys(f for fs in folders[key].values() for f in fs)
            inside = [m for f in under for m in within[f]]
            if any(m[2] for m in (*members, *inside)):
                found.append(Clash("file_and_folder", "nothing", members[0][1], members + inside))
    for key, spellings in folders.items():
        if len(spellings) > 1:
            under = dict.fromkeys(f for fs in spellings.values() for f in fs)
            members = [m for f in under for m in within[f]]
            if any(m[2] for m in members):
                depth = key.count("/") + 1
                place = min("/".join(f.split("/")[:depth]) for f in under)
                found.append(Clash("folder_spelling", _differs(spellings), place, members))
    for clash in found:
        clash.members.sort(key=lambda m: (m[2], m[1], str(m[0])))
    return sorted(found, key=lambda c: (c.kind, c.place, c.differs_by))


def swaps(moving: dict[Any, str], current: dict[Any, str]) -> list[Clash]:
    """Files whose moves wait for each other in a ring, which no order can carry out.

    ``moving`` is each file's new path and ``current`` its present one. A file
    whose new name differs from its own only in case or Unicode form does not
    wait for itself.
    """
    holders: dict[str, list[Any]] = defaultdict(list)
    for ident in moving:
        holders[normalise_path(current[ident])].append(ident)
    waits = {
        ident: [h for h in holders.get(normalise_path(path), ()) if h != ident]
        for ident, path in moving.items()
    }
    ring = _on_a_ring({ident: held for ident, held in waits.items() if held})
    links: dict[Any, list[Any]] = defaultdict(list)
    for ident, held in ring.items():
        for other in held:
            links[ident].append(other)
            links[other].append(ident)
    groups: list[Clash] = []
    seen: set[Any] = set()
    for start in ring:
        if start in seen:
            continue
        seen.add(start)
        group = [start]
        for ident in group:
            for other in links[ident]:
                if other not in seen:
                    seen.add(other)
                    group.append(other)
        members = sorted(((i, moving[i], True) for i in group), key=lambda m: (m[1], str(m[0])))
        groups.append(Clash("swap", "nothing", members[0][1], members))
    return sorted(groups, key=lambda c: c.place)


def _on_a_ring(waits: dict[Any, list[Any]]) -> dict[Any, list[Any]]:
    """``waits`` cut down to what is on a ring, or between two.

    Peels off the files nothing waits for, then turns what is left round to peel
    off those that wait for nothing, and turns it back.
    """
    for _direction in range(2):
        waited: dict[Any, list[Any]] = defaultdict(list)
        left = dict.fromkeys(waits, 0)
        for ident, held in waits.items():
            for other in held:
                if other in waits:
                    left[other] += 1
                    waited[other].append(ident)
        queue = [ident for ident, count in left.items() if not count]
        for ident in queue:
            for other in waits[ident]:
                if other in left:
                    left[other] -= 1
                    if not left[other]:
                        queue.append(other)
        gone = set(queue)
        waits = {
            ident: [o for o in waited[ident] if o not in gone]
            for ident in waits
            if ident not in gone
        }
    return waits
