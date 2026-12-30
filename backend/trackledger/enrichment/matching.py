"""Judging a candidate recording against a file (ADR-0057). Pure.

Four facts are compared and each says what it found. The provider's search score
is never read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, Final

from rapidfuzz import fuzz

from trackledger.analysis.text import extract_version_tokens, letter_marks, normalise_for_matching

if TYPE_CHECKING:
    from collections.abc import Sequence
    from uuid import UUID

    from trackledger.providers.contract import Recording

__all__ = [
    "JOINING_WORDS",
    "RULES_VERSION",
    "Candidate",
    "FileFacts",
    "candidate_version",
    "compare",
    "compared",
    "credit",
    "judge",
    "split_title",
    "status_of",
    "unbracketed_guests",
    "verdict_of",
    "without_guests",
]

#: Raise when a change here could change a stored result; results made by an
#: older version then show as out of date.
RULES_VERSION: Final = 2
MAX_CANDIDATES: Final = 10

JOINING_WORDS: Final = frozenset(
    {"feat", "ft", "featuring", "and", "with", "x", "vs", "versus", "presents", "pres"}
)
_NEUTRAL: Final = frozenset(
    [
        "original",
        "album",
        "lp",
        "version",
        "mix",
        "stereo",
        "explicit",
        "remaster",
        "remastered",
        "digital",
        "digitally",
    ]
)
_REMASTER: Final = frozenset({"remaster", "remastered"})
_YEAR = re.compile(r"(19|20)\d\d$")
_FEAT = re.compile(
    r"[(\[]\s*(?:feat|ft|featuring)\b\.?\s*([^)\]]*)[)\]]"
    r"|\s(?:feat|ft|featuring)\b\.?\s+(.+?)(?=\s*[(\[]|\s+-\s|$)",
    re.IGNORECASE,
)
_BRACKETED = re.compile(r"[(\[{]([^)\]}]*)[)\]}]")
_TITLE_RATIO: Final = 90
_DURATION_AGREES: Final = 3
_DURATION_PARTLY: Final = 10
_SECONDARY_VERSIONS: Final = ("Live", "DJ-mix")
_ORDER: Final = {"holds_up": 0, "possible": 1, "different": 2}


@dataclass(frozen=True)
class FileFacts:
    artist: str | None
    title: str | None
    duration_seconds: float | None
    relative_path: str


@dataclass(frozen=True)
class Candidate:
    recording: Recording
    source: str  # recording_id, isrc, search or sound
    comparison: dict[str, str]
    verdict: str
    duration_gap: float | None
    #: AcoustID names this recording for the file's sound.
    heard: bool = False


def split_title(title: str) -> tuple[str, list[str], list[str]]:
    """``(core, version wording, guests)``, each in its original spelling."""
    guests = [(m[1] or m[2]).strip() for m in _FEAT.finditer(title)]
    rest = _FEAT.sub(" ", title)
    parts = _BRACKETED.findall(rest)
    core = _BRACKETED.sub(" ", rest)
    if not normalise_for_matching(core):
        return rest.strip(), [], guests
    head, _separator, tail = core.rpartition(" - ")
    if normalise_for_matching(head) and (
        extract_version_tokens(tail) or set(normalise_for_matching(tail).split()) & _NEUTRAL
    ):
        core = head
        parts.append(tail)
    return " ".join(core.split()), parts, guests


def unbracketed_guests(title: str) -> list[str]:
    """What follows a bare "feat" or "ft". It may be a credit or the rest of the title."""
    return [m[2].strip() for m in _FEAT.finditer(title) if m[2]]


def without_guests(artist: str) -> str:
    """The artist up to any "feat." part."""
    found = _FEAT.search(artist)
    return artist[: found.start()].strip() if found else artist


def _version_words(*parts: str | None) -> frozenset[str]:
    words: set[str] = set()
    for part in parts:
        found = set(normalise_for_matching(part).split())
        if found & _REMASTER:
            found = {word for word in found if not _YEAR.match(word)}
        words |= found - _NEUTRAL
    return frozenset(words)


def _names(*values: str) -> frozenset[str]:
    return frozenset(
        word
        for value in values
        for word in normalise_for_matching(value).split()
        if word not in JOINING_WORDS
    )


def _mentions(title: str | None, *others: str | None) -> frozenset[str]:
    return _names(title or "", *(other or "" for other in others))


def _disjoint(
    mine: frozenset[str],
    theirs: frozenset[str],
    my_mentions: frozenset[str],
    their_mentions: frozenset[str],
) -> bool:
    """Both sides name guests and neither side's are found anywhere on the other."""
    return bool(mine and theirs) and not (mine & their_mentions or theirs & my_mentions)


def _credited(credit: list[dict[str, Any]], key: str) -> frozenset[str]:
    return _names(*(part[key] for part in credit))


def _artist(file: FileFacts, recording: Recording) -> str:
    artist, credit = file.artist, recording.artist_credit
    if not artist or not _names(artist) or not credit:
        return "unknown"
    found = _FEAT.search(artist)
    main = _names(without_guests(artist))
    _core, _parts, title_guests = split_title(file.title or "")
    _core, _parts, their_title_guests = split_title(recording.title)
    guests = [*title_guests, *([found[1] or found[2]] if found else [])]
    theirs = _names(*their_title_guests)
    credited, canonical = _credited(credit, "name"), _credited(credit, "artist_name")
    my_mentions = _mentions(file.title, artist)
    their_mentions = credited | canonical | _mentions(recording.title)
    # Guests named in both titles are the title's difference, not the artist's.
    if found and _disjoint(_names(*guests), theirs, my_mentions, their_mentions):
        return "differs"
    everyone = _names(without_guests(artist), *guests)
    if everyone in (credited, canonical, credited | theirs, canonical | theirs):
        return "agrees" if theirs <= my_mentions else "partly"
    first = (_names(credit[0]["name"]), _names(credit[0]["artist_name"]))
    if (main in first and (not guests or len(credit) == 1)) or main in (credited, canonical):
        return "partly"
    return "differs"


def _title(file: FileFacts, recording: Recording) -> str:
    core, _parts, guests = split_title(file.title or "")
    their_core, _parts, their_guests = split_title(recording.title)
    mine, theirs = normalise_for_matching(core), normalise_for_matching(their_core)
    if not mine:
        return "unknown"
    same_letters = letter_marks(file.title) == letter_marks(recording.title)
    if same_letters and normalise_for_matching(file.title) == normalise_for_matching(
        recording.title
    ):
        return "agrees"

    credit = [part[key] for part in recording.artist_credit for key in ("name", "artist_name")]
    my_mentions = _mentions(file.title, file.artist)
    their_mentions = _mentions(recording.title, *credit)
    if _disjoint(_names(*guests), _names(*their_guests), my_mentions, their_mentions):
        return "differs"
    if mine != theirs:
        close = fuzz.ratio(mine, theirs) >= _TITLE_RATIO
        same_numbers = re.findall(r"\d+", mine) == re.findall(r"\d+", theirs)
        return "partly" if close and same_numbers else "differs"
    if letter_marks(core) != letter_marks(their_core):
        return "partly"
    # Text set aside as a guest that the other side never mentions may be title.
    unmentioned = (
        _names(*unbracketed_guests(file.title or "")) - their_mentions
        or _names(*unbracketed_guests(recording.title)) - my_mentions
    )
    return "partly" if unmentioned else "agrees"


def _candidate_words(recording: Recording) -> frozenset[str]:
    _core, parts, _guests = split_title(recording.title)
    words = _version_words(*parts, recording.disambiguation)
    for kind in _SECONDARY_VERSIONS:
        if recording.releases and all(kind in r["secondary_types"] for r in recording.releases):
            words |= set(normalise_for_matching(kind).split())
    if recording.video:
        words |= {"video"}
    return words


def credit(artist_credit: Sequence[dict[str, Any]]) -> str:
    """The artists as the recording credits them."""
    return "".join(part["name"] + part["joinphrase"] for part in artist_credit)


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


def candidate_version(recording: Recording) -> str | None:
    """The version wording shown for a candidate: the title's and the disambiguation."""
    _core, parts, _guests = split_title(recording.title)
    said = [part.strip() for part in [*parts, recording.disambiguation or ""] if part.strip()]
    return "; ".join(said) or None


def compare(file: FileFacts, recording: Recording) -> dict[str, str]:
    _core, parts, _guests = split_title(file.title or "")

    unsaid = (
        extract_version_tokens(PurePosixPath(file.relative_path).stem)
        - extract_version_tokens(file.title, file.artist)
        - {"remaster"}
    )
    if _version_words(*parts) != _candidate_words(recording):
        version = "differs"
    else:
        version = "unknown" if unsaid else "agrees"

    gap = _gap(file, recording)
    if gap is None:
        duration = "unknown"
    elif gap <= _DURATION_AGREES:
        duration = "agrees"
    else:
        duration = "partly" if gap <= _DURATION_PARTLY else "differs"

    return {
        "artist": _artist(file, recording),
        "title": _title(file, recording),
        "version": version,
        "duration": duration,
    }


def _gap(file: FileFacts, recording: Recording) -> float | None:
    if not file.duration_seconds or not recording.length_ms:
        return None
    return abs(file.duration_seconds - recording.length_ms / 1000)


def verdict_of(comparison: dict[str, str]) -> str:
    if comparison["artist"] in ("agrees", "partly") and all(
        comparison[fact] == "agrees" for fact in ("title", "version", "duration")
    ):
        return "holds_up"
    return "different" if "differs" in comparison.values() else "possible"


def judge(file: FileFacts, recording: Recording, source: str, *, heard: bool = False) -> Candidate:
    comparison = compare(file, recording)
    verdict = verdict_of(comparison)
    # Tags that disagree with the sound are for the owner to weigh (ADR-0088).
    if heard and verdict == "different" and comparison["duration"] != "differs":
        verdict = "possible"
    return Candidate(recording, source, comparison, verdict, _gap(file, recording), heard)


def _rank(candidate: Candidate) -> tuple[int, int, int, float, str]:
    return (
        _ORDER[candidate.verdict],
        -sum(value == "agrees" for value in candidate.comparison.values()),
        # Among equals, the recording released most is the one most likely meant.
        -len(candidate.recording.releases),
        float("inf") if candidate.duration_gap is None else candidate.duration_gap,
        candidate.recording.recording_id,
    )


def status_of(candidates: Sequence[Candidate], *, asked: bool) -> tuple[str, str, list[Candidate]]:
    """``(status, reason, candidates to keep, best first)``.

    ``asked`` is False for a file with no identifier and no question.
    """
    unique: dict[str | UUID, Candidate] = {}
    for candidate in candidates:
        unique.setdefault(candidate.recording.recording_id, candidate)
    ranked = sorted(unique.values(), key=_rank)
    holding = [c for c in ranked if c.verdict == "holds_up"]

    if not asked:
        status, reason = "unmatched", "missing_tags"
    elif not ranked:
        status, reason = "unmatched", "nothing_found"
    elif len(holding) > 1:
        status, reason = "ambiguous", "several_matches"
    elif holding and any(
        c.source not in ("search", "sound") and c.verdict == "possible" for c in ranked
    ):
        status, reason = "ambiguous", "identifier_conflict"
    elif holding:
        status, reason = "matched", "one_match"
    elif any(c.verdict == "possible" for c in ranked):
        status, reason = "ambiguous", "not_certain"
    else:
        status, reason = "unmatched", "all_differ"
    return status, reason, ranked[:MAX_CANDIDATES]
