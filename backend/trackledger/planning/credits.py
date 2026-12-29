"""One form for featured artists and version labels, as a pure function (ADR-0073, ADR-0074).

Whatever cannot be read safely is returned for review, never guessed at.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Final

from rapidfuzz import fuzz

__all__ = [
    "BRACKET",
    "ENGINE",
    "Rewrite",
    "by_role",
    "core_title",
    "guest_lists",
    "guests_in",
    "is_dashed_version",
    "is_version",
    "key",
    "main_artist",
    "rewrite",
    "words",
]

#: Raise when a change here would rewrite something differently.
ENGINE: Final = 1

_MARK = r"(?:feat|ft|featuring)"
_IN_BRACKET = re.compile(rf"\s*[(\[{{]\s*{_MARK}\b[.:]?\s*([^()\[\]{{}}]*)[)\]}}]", re.I)
_BARE = re.compile(rf"(?<=\S)\s+({_MARK})\b(\.?)\s+(\S.*)$", re.I)
_GUEST_LIST = re.compile(rf"(?:([(\[{{])\s*|\s){_MARK}\b[.:]?\s*", re.I)
_DASH = re.compile(r"\s[-\u2013\u2014]\s")
_ANY = re.compile(rf"(?<!\w){_MARK}\b", re.I)
_DOTTED = re.compile(r"(?<!\w)(?:feat|ft)\.", re.I)
_ANY_BRACKETED = re.compile(rf"[(\[{{].*\b{_MARK}\b", re.I)
_SPLIT = re.compile(r"\s*(?:,|;|&|\+|/|\s(?:and|x)\s)\s*", re.I)
_VERSUS = r"\s(?:vs\.?|versus|pres\.?|presents)\s"
_JOINERS = frozenset({"and", "x", "with"})
_MARKERS = frozenset({"feat", "ft", "featuring"})
_KIND = (
    r"(?:mix|remix|rmx|edit|version|dub|rework|refix|bootleg|mashup|vip|instrumental|acapella"
    r"|a cappella|remaster|remastered|demo|extended|live|acoustic|unplugged)"
)
_VERSION = re.compile(
    rf"(?:(?:\S+\s+){{0,6}}{_KIND}|live (?:at|in|from)\s.+"
    r"|remaster(?:ed)? \d{4}|\d{4} remaster(?:ed)?)$",
    re.I,
)
#: After " - " these also end ordinary subtitles ("Let Me Live"), so they need more.
_WEAK_KINDS = frozenset({"live", "dub", "mix", "edit", "demo"})
_QUALIFIERS = frozenset(
    [
        "radio",
        "extended",
        "dub",
        "original",
        "club",
        "single",
        "album",
        "video",
        "short",
        "long",
        "full",
        "main",
        "dance",
        "vocal",
        "instrumental",
        "clean",
        "dirty",
        "explicit",
        "new",
        "final",
        "inch",
    ]
)
#: "Ft" is also Fort and feet.
_FT = re.compile(r"(?<!\w)ft\b\.?", re.I)
#: Places that are not also common names, and those that are.
_FORTS = frozenset(
    [
        "apache",
        "benning",
        "bragg",
        "collins",
        "knox",
        "laramie",
        "lauderdale",
        "myers",
        "sumter",
        "worth",
    ]
)
_NAMED_FORTS = frozenset(
    [
        "augustus",
        "campbell",
        "dix",
        "george",
        "hood",
        "lee",
        "payne",
        "pierce",
        "sill",
        "smith",
        "walton",
        "wayne",
        "william",
    ]
)
_FEET = frozenset(["apart", "away", "deep", "high", "long", "tall", "under", "wide"])
_NUMBERS = frozenset(
    [
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "twenty",
        "thirty",
        "forty",
        "fifty",
        "hundred",
        "thousand",
    ]
)
_LEADS = frozenset(
    ["a", "an", "at", "by", "for", "from", "in", "into", "near", "of", "on", "the", "to"]
)
_HIDDEN = str.maketrans("\ue000\ue001", "fF")
#: What shows that more than a name was taken as the guest.
_MORE_THAN_A_NAME = re.compile(
    rf"\bprod(?:uced)?\b|\s(?:{_KIND}|clean|explicit|dirty|reprise|interlude|intro|outro"
    r"|mono|stereo|single|album|bonus|original|ii|iii|iv|(?:19|20)\d\d)$",
    re.I,
)
#: A comma item that is more likely the next song of a medley than a second guest.
_LIKE_A_TITLE = re.compile(
    r"^\s*[a-z]?\d+\s*$|\b(?:i|me|my|you|your|we|it|is|don'?t|can'?t)\b", re.I
)
#: Words two different names often share.
_SHARED_BY_NAMES = frozenset({"and", "big", "dj", "lil", "mc", "the", "young"})
_NOT_WORDS = re.compile(r"[\W_]+")
#: Punctuation that joins two things, left without one of them.
_DANGLING = re.compile(r"^(?:[,;:&+/|-]|and\s)|(?:[,;:&+/|-]|\sand)$|\s[,;]", re.I)
#: What a name does not hold: more of the title ran into it.
_NOT_A_NAME = re.compile(
    r"\s[-\u2013\u2014~]\s|[:|]|\b(?:pt|part|vol)\b\.?\s*(?:\d|[ivx]+\b)", re.I
)
BRACKET: Final = re.compile(r"[(\[{]([^()\[\]{}]*)[)\]}]")


@dataclass(frozen=True, slots=True)
class Rewrite:
    #: ``nothing``, ``review`` or ``rewrite``.
    status: str
    artist: str | None = None
    title: str | None = None
    #: Why it needs review.
    reason: str = ""
    #: The featured artists as they are written in the title.
    guests: str | None = None
    #: Whether a guest was moved from the artist to the title.
    moved: bool = False
    version_changed: bool = False


class _Unclear(Exception):  # noqa: N818
    pass


def words(value: str | None) -> list[str]:
    plain = value or ""
    # Most values are ASCII, which has no accents to fold; a run asks this often.
    if not plain.isascii():
        decomposed = unicodedata.normalize("NFKD", plain)
        plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _NOT_WORDS.sub(" ", plain).casefold().split()


def key(value: str) -> str:
    """A name's form for comparing: case, accents, punctuation and "and" do not count."""
    found = words(value)
    # An artist may be called "X" or "With".
    return "".join(w for w in found if w not in _JOINERS) or "".join(found)


def is_version(value: str) -> bool:
    return bool(_VERSION.fullmatch(value.strip()))


def is_dashed_version(value: str) -> bool:
    """Whether text after " - " is clearly a version and not a subtitle."""
    if not is_version(value):
        return False
    found = words(value)
    if not found or found[-1] not in _WEAK_KINDS:
        return True
    return all(word in _QUALIFIERS or word.isdigit() for word in found[:-1])


def _hide(text: str) -> str:
    """``text`` with each "ft" that means Fort or feet out of the marker's sight."""

    def swap(found: re.Match[str]) -> str:
        head = text[: found.start()].rstrip()
        previous = (words(head) or [""])[-1] if head[-1:] not in "([{" else ""
        after = words(re.split(r"[()\[\]{}]|\s[-\u2013\u2014]\s", text[found.end() :])[0])
        first = after[0] if after else ""
        measured = previous in _NUMBERS and first in _FEET
        place = first in _FORTS and (
            len(after) == 1 or not head or previous in _LEADS or is_version(" ".join(after[1:]))
        )
        if not (measured or place):
            return found[0]
        return ("\ue000" if found[0][0] == "f" else "\ue001") + found[0][1:]

    return _FT.sub(swap, text)


def main_artist(artist: str | None) -> str:
    """The artist before any featured artist."""
    value = _hide(artist or "")
    main = re.split(rf"\s*[(\[]?\b{_MARK}\b", value, maxsplit=1, flags=re.I)[0].strip()
    return (main or value).translate(_HIDDEN)


def core_title(title: str | None) -> str:
    """The title without brackets, featured artists and a trailing version."""
    value = BRACKET.sub(" ", _hide(title or ""))
    value = re.sub(rf"\s{_MARK}\b\.?\s.*$", "", value, flags=re.I).translate(_HIDDEN)
    head, separator, tail = value.rpartition(" - ")
    return head if separator and is_dashed_version(tail) else value


def _names(value: str) -> list[str]:
    return [name for name in _SPLIT.split(value) if name]


def _balanced(value: str) -> bool:
    opened: list[str] = []
    for char in value:
        if char in "([{":
            opened.append(char)
        elif char in ")]}" and (not opened or "([{".index(opened.pop()) != ")]}".index(char)):
            return False
    return not opened


def _take(text: str, *, is_title: bool) -> tuple[str, list[str]]:
    """``(what is left, the guests as written)``."""
    if not (
        _IN_BRACKET.search(text)
        or _BARE.search(text)
        or _DOTTED.search(text)
        or _ANY_BRACKETED.search(text)
    ):
        return text, []
    for found in BRACKET.finditer(text):
        if _ANY.search(found[1]) and not re.match(rf"\s*{_MARK}\b", found[1], re.I):
            raise _Unclear("credit_inside_version")
    if re.search(r"[(\[{][^)\]}]*[(\[{]", text) or not _balanced(text):
        raise _Unclear("brackets_unclear")
    guests: list[str] = []
    tails: list[str] = []

    def grab(found: re.Match[str]) -> str:
        guest = found[1].strip()
        head, separator, tail = guest.rpartition(" - ")
        if separator and is_dashed_version(tail):
            guest = head
            tails.append(tail)
        guests.append(guest)
        return " "

    rest = _IN_BRACKET.sub(grab, text)
    if not is_title and guests:
        first = re.search(rf"[(\[{{]\s*{_MARK}\b", text, re.I)
        if first and words(rest[first.start() :]):
            raise _Unclear("text_after_guest")
    bare = _BARE.search(rest)
    if bare:
        before = rest[: bare.start()].strip()
        marker = bare[1].lower()
        if marker == "ft" and before.isdigit():  # "10 Ft. Ganja Plant"
            return text, []
        previous = (words(before) or [""])[-1]
        if marker == "ft" and (
            previous in _LEADS
            or previous in _NUMBERS
            or (is_title and previous.isdigit())
            or (words(bare[3]) or [""])[0] in _FORTS | _NAMED_FORTS
        ):
            raise _Unclear("may_mean_feet")
        if (
            marker == "feat"
            and not bare[2]
            and (
                bare[3].lower().startswith("of ")
                or before.lower().split()[-1:][0] in ("a", "an", "the", "this", "no", "my", "your")
            )
        ):
            return text, []
        # "Feat" among capitalised words may be the word itself.
        if is_title and bare[1] == "Feat" and not bare[2]:
            raise _Unclear("credit_unclear")
        guest, after = bare[3], ""
        cut = re.search(r"\s*[(\[{]", guest)
        if cut:
            guest, after = guest[: cut.start()], guest[cut.start() :]
        while True:
            head, separator, tail = guest.rpartition(" - ")
            if not (separator and is_dashed_version(tail)):
                break
            tails.insert(0, tail)
            guest = head
        if not is_title and after.strip():
            raise _Unclear("text_after_guest")
        if is_title and any(_LIKE_A_TITLE.search(item) for item in guest.split(",")[1:]):
            raise _Unclear("guest_list_unclear")
        parts = re.split(rf"\s+{_MARK}\b\.?\s+", guest, flags=re.I)
        if any(is_version(part) for part in parts):
            raise _Unclear("guest_and_version_joined")
        guests += [part.strip() for part in parts]
        rest = before + after
    for tail in tails:
        rest = f"{rest.rstrip()} ({tail.strip()})"
    if any(not g or (not words(g) and g.strip("!")) for g in guests):
        raise _Unclear("no_guest_name")
    if any(_ANY.search(g) for g in guests) or _DOTTED.search(rest):
        raise _Unclear("credit_unclear")
    if any(re.search(rf"{_VERSUS}|\s/\s", f" {g} ", re.I) for g in guests):
        raise _Unclear("guest_list_unclear")
    return " ".join(rest.split()), guests


def _versions(title: str) -> str:
    found: list[str] = []
    while True:
        head, separator, tail = title.rpartition(" - ")
        if not (separator and words(head) and not BRACKET.search(tail) and is_dashed_version(tail)):
            break
        found.insert(0, tail.strip())
        title = head.rstrip()
    title = re.sub(
        r"[\[{]([^()\[\]{}]*)[\]}]",
        lambda m: f"({m[1].strip()})" if is_version(m[1]) else m[0],
        title,
    )
    return title + "".join(f" ({v})" for v in found)


def _one_guest(guests: Sequence[str]) -> tuple[str | None, set[str]]:
    """The guests as one list, and the words of those that were repeats."""
    kept: list[str] = []
    repeated: set[str] = set()
    for guest in guests:
        if any(key(other) == key(guest) for other in kept):
            repeated |= set(words(guest))
            continue
        mine = {key(n) for n in _names(guest)}
        if any(mine < {key(n) for n in _names(other)} for other in kept):
            continue
        kept = [other for other in kept if not {key(n) for n in _names(other)} < mine]
        kept.append(guest)
    if len(kept) < 2:
        return (kept[0] if kept else None), repeated
    if any(fuzz.ratio(key(x), key(y)) >= 80 for i, x in enumerate(kept) for y in kept[:i]):
        raise _Unclear("guest_spelled_two_ways")
    own = [set(words(guest)) - _SHARED_BY_NAMES for guest in kept]
    if any(len(_names(guest)) > 1 for guest in kept) or any(
        x & y for i, x in enumerate(own) for y in own[:i]
    ):
        raise _Unclear("guest_list_unclear")
    return ", ".join(kept[:-1]) + " & " + kept[-1], repeated


def rewrite(
    artist: str | None,
    title: str | None,
    credit: Sequence[tuple[str, str]] = (),
    provider_version: str | None = None,
    known: Callable[[str], bool] = lambda _key: False,
    limit: int = 511,
) -> Rewrite:
    """Artist and title with featured artists and versions in one form.

    ``credit`` is an accepted match's names with their join phrases, ``known`` says
    whether the :func:`key` of a name is an artist elsewhere in the library, and
    ``limit`` is the length at which a stored value may have been cut off.
    """
    was_artist, was_title = _hide((artist or "").strip()), _hide((title or "").strip())
    result = _rewrite(was_artist, was_title, credit, provider_version, known)
    if result.status != "rewrite":
        return result
    new_artist, new_title = result.artist or "", result.title or ""
    if max(len(was_artist), len(was_title)) >= limit:
        return Rewrite("review", reason="may_be_cut_off")
    if max(len(new_artist), len(new_title)) > limit:
        return Rewrite("review", reason="too_long")
    new_artist, new_title = new_artist.translate(_HIDDEN), new_title.translate(_HIDDEN)
    again = _rewrite(_hide(new_artist), _hide(new_title), credit, provider_version, known)
    if again.status != "nothing":
        return Rewrite("review", reason="not_stable")
    return replace(
        result,
        artist=new_artist or None,
        title=new_title or None,
        guests=None if result.guests is None else result.guests.translate(_HIDDEN),
    )


def guests_in(artist: str | None, title: str | None) -> list[str] | None:
    """The featured artists as written in the two values; None when unclear."""
    try:
        found = [
            guest
            for value, is_title in ((artist, False), (title, True))
            if value
            for guest in _take(_hide(value.strip()), is_title=is_title)[1]
        ]
    except _Unclear:
        return None
    return [guest.translate(_HIDDEN) for guest in found]


def guest_lists(title: str) -> list[tuple[int, int]]:
    """``(start, end)`` of each list of featured artists in a title."""
    hidden = _hide(title)
    # A bracket too many belongs to a name, such as "Sunn O)))".
    spare = not _balanced(hidden)
    found = []
    for marker in _GUEST_LIST.finditer(hidden):
        start, depth, end = marker.end(), 0, len(hidden)
        for position in range(start, len(hidden)):
            char = hidden[position]
            if char in "([{":
                # Without a bracket of its own, the next one starts something else.
                if not marker[1] and position > start and hidden[position - 1].isspace():
                    end = position
                    break
                depth += 1
            elif char in ")]}":
                if depth:
                    depth -= 1
                    continue
                # The last of a run of brackets is the one that closes the list.
                if spare and hidden[position + 1 : position + 2] in (")", "]", "}"):
                    continue
                if spare and not marker[1]:
                    continue
                end = position
                break
            elif not depth and _DASH.match(hidden, position):
                end = position
                break
        found.append((start, end))
    return found


def by_role(credit: Sequence[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """A match credit's names as ``(main, featured)``."""
    plain: list[str] = []
    featured: list[str] = []
    guest_next = False
    for name, joinphrase in credit:
        (featured if guest_next else plain).append(name)
        guest_next = guest_next or bool(_ANY.search(joinphrase))
    return plain, featured


def _rewrite(
    artist: str,
    title: str,
    credit: Sequence[tuple[str, str]],
    provider_version: str | None,
    known: Callable[[str], bool],
) -> Rewrite:
    try:
        main, in_artist = _take(artist, is_title=False) if artist else ("", [])
        rest, in_title = _take(title, is_title=True) if title else ("", [])
        if re.search(r"(?:^|\s)w/\s?\S", artist):
            raise _Unclear("with_unclear")
        joined_with = re.search(r"\swith\s", artist, re.I)
        plain, featured = by_role(credit)
        if (
            featured
            and not in_artist
            and not in_title
            and key(main) == key(" ".join([*plain, *featured]))
            and not re.search(_VERSUS, main, re.I)
        ):
            found = re.search(re.escape(featured[0]), main, re.I)
            if found and found.start() > 0 and key(main[: found.start()]) == key(" ".join(plain)):
                in_artist = [main[found.start() :].strip()]
                main = re.sub(
                    r"(?:[\s,;&+/]+|\s(?:and|x|with))+$", "", main[: found.start()], flags=re.I
                )
        elif (
            joined_with
            and not credit
            and known(key(artist[: joined_with.start()]))
            and known(key(artist[joined_with.end() :]))
        ):
            raise _Unclear("with_unclear")
        written = in_artist + in_title
        if written:
            if any(_MORE_THAN_A_NAME.search(n) for g in written for n in _names(g)):
                raise _Unclear("text_after_guest")
            if any(_DANGLING.search(g) or _NOT_A_NAME.search(g) for g in written):
                raise _Unclear("guest_list_unclear")
            if _DANGLING.search(main) or _DANGLING.search(rest):
                raise _Unclear("separator_left")
        if (
            written
            and len(credit) > 1
            and not featured
            and any(key(g) in {key(n) for n in plain} for g in written)
        ):
            raise _Unclear("role_disagrees")
        guests, repeated = _one_guest(written)
        if guests is not None:
            if not title:
                raise _Unclear("no_title")
            if not main or not rest:
                raise _Unclear("nothing_left")
            theirs = {key(n) for n in _names(guests)} | {key(guests)}
            if key(main) in theirs or theirs & {key(n) for n in _names(main)}:
                raise _Unclear("role_unclear")
        before_versions = rest
        if title and _balanced(rest):
            rest = _versions(rest)
        added: set[str] = set()
        if provider_version and provider_version.casefold() == "extended mix":
            rest, found_extended = re.subn(r"\(extended\)", "(Extended Mix)", rest, flags=re.I)
            added = {"mix"} if found_extended else set()
        version_changed = rest != before_versions
        if guests is not None:
            position = next(
                (m.start() for m in BRACKET.finditer(rest) if is_version(m[1]) and m.start() > 0),
                len(rest),
            )
            rest = f"{rest[:position].rstrip()} (feat. {guests}) {rest[position:].lstrip()}".strip()
    except _Unclear as exc:
        return Rewrite("review", reason=str(exc))
    # Only another bracket's place would change, such as "(feat. X) [Explicit]".
    written_so = f" (feat. {guests})"
    tidy_already = (
        guests is not None
        and not version_changed
        and written_so in title
        and not any(is_version(b[1]) for b in BRACKET.finditer(title.partition(written_so)[0]))
        and sorted(rest) == sorted(title)
    )
    if main == artist and (rest == title or tidy_already):
        return Rewrite("nothing")
    drop = _MARKERS | _JOINERS
    was = set(words(f"{artist} {title}")) - drop
    now = set(words(f"{main} {rest}")) - drop
    if was - now - repeated or now - was - added:
        return Rewrite("review", reason="words_would_change")
    return Rewrite(
        "rewrite",
        main or None,
        rest or None,
        guests=guests,
        moved=bool(in_artist) and main != artist,
        version_changed=version_changed,
    )
