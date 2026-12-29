"""Which release a recording's album comes from (ADR-0065 to ADR-0067). Pure.

A release is the dict the provider adapter makes: ``id, title, credit, date,
country, format, status, group_id, primary_type, secondary_types, artist_ids,
group_first_date, disc, track``.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any, Final

from trackledger.analysis.text import normalise_for_matching
from trackledger.planning.rules import RELEASE_FIELDS

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

__all__ = [
    "ALBUM_RULES_VERSION",
    "MAX_GROUPS",
    "PLACEHOLDERS",
    "REASON_WORDS",
    "TRIMMED",
    "VARIOUS_ARTISTS",
    "agrees",
    "alternatives",
    "choose",
    "disagrees",
    "settles",
    "tier",
    "unchanged",
    "valid_album",
    "values_of",
]

ALBUM_RULES_VERSION: Final = 1
VARIOUS_ARTISTS: Final = "89ad4ac3-39f7-470e-963a-56509c546377"
#: Album values that say there is no album. "Untitled" is a real title.
PLACEHOLDERS: Final = ("unknown album", "unknown", "no album", "n/a")
#: Ignored around a placeholder, and no album when nothing else is there. Few on purpose:
#: "+", "?" and "!!!" are real albums.
TRIMMED: Final = " []()<>{}-_."
MAX_GROUPS: Final = 20
_MAX_EDITIONS: Final = 5
_FORMATS: Final = {"Digital Media": 0, "CD": 1}
_TIERS: Final = ("album", "single")
_NUMBERS: Final = ("track_number", "disc_number")

REASON_WORDS: Final[dict[str, str]] = {
    "earliest_album": "The earliest album by this artist with this recording.",
    "earliest_single": (
        "No album by this artist has this recording. This is its earliest single or EP."
    ),
    "dates_unclear": "Two or more releases could be the earliest. Their dates do not settle it.",
    "only_other_releases": (
        "Only on compilations, live albums, soundtracks, mixes or unofficial releases."
    ),
    "disagrees_with_file": "The earliest release does not agree with details already in the file.",
    "track_unclear": "The recording's place on the release is not clear.",
    "list_incomplete": (
        "MusicBrainz lists more releases than could be read, so the earliest is not known."
    ),
    "no_releases": "MusicBrainz lists no release with this recording.",
}

Release = dict[str, Any]


def valid_album(value: str | None) -> bool:
    """Whether a present album names one. A valid album is never questioned (ADR-0064)."""
    text = (value or "").strip(TRIMMED).lower()
    return text not in ("", *PLACEHOLDERS)


def values_of(release: Mapping[str, Any]) -> dict[str, str | None]:
    """The five tag values a release gives; None where it does not say."""
    date = (release.get("date") or "")[:4]
    disc, track = release.get("disc"), release.get("track")
    return {
        "album": release.get("title") or None,
        "album_artist": release.get("credit") or None,
        "year": date if len(date) == 4 and date.isdigit() else None,
        "track_number": None if track is None else str(track),
        "disc_number": None if disc is None else str(disc),
    }


def agrees(field: str, present: str, new: str) -> bool:
    """Whether a value already there says the same as a release's."""
    present, new = present.strip(), new.strip()
    if field == "year":
        return present[:4] == new[:4]
    if field in _NUMBERS:
        number = present.split("/")[0].strip()
        return number.isdecimal() and new.isdecimal() and int(number) == int(new)
    form = normalise_for_matching(present)
    return present == new or (bool(form) and form == normalise_for_matching(new))


def unchanged(field: str, present: str | None, new: str) -> bool:
    """Whether writing ``new`` would change nothing worth changing.

    A full date or "3/12" that agrees is kept: writing the shorter form would lose it.
    """
    if not present:
        return False
    return present == new or (field in ("year", *_NUMBERS) and agrees(field, present, new))


def disagrees(release: Mapping[str, Any], present: Mapping[str, str | None]) -> bool:
    values = values_of(release)
    return any(
        (there := (present.get(name) or "").strip())
        and (new := values[name])
        and not agrees(name, there, new)
        for name in RELEASE_FIELDS
        if name != "album"
    )


def tier(release: Mapping[str, Any], artists: Collection[str]) -> str | None:
    """``album``, ``single``, or None for a release that is never chosen."""
    by = set(release.get("artist_ids") or [])
    if (
        release.get("status") != "Official"
        or not release.get("title")
        or not release.get("group_id")
        or VARIOUS_ARTISTS in by
        or not by.intersection(artists)
    ):
        return None
    primary, secondary = release.get("primary_type"), set(release.get("secondary_types") or [])
    if primary == "Album" and not secondary:
        return "album"
    if primary in ("Single", "EP") and secondary <= {"Remix"}:
        return "single"
    return None


def _bounds(date: str | None) -> tuple[str, str] | None:
    """The first and last day of what a date names."""
    parts = (date or "").split("-")
    if not parts[0].isdigit():
        return None
    month = parts[1] if len(parts) > 1 and parts[1].isdigit() else None
    day = parts[2] if len(parts) > 2 and parts[2].isdigit() else None
    return (
        f"{parts[0]}-{month or '01'}-{day or '01'}",
        f"{parts[0]}-{month or '12'}-{day or '31'}",
    )


def _period(release: Mapping[str, Any]) -> tuple[str, str]:
    bounds = _bounds(release.get("date"))
    if bounds is not None:
        return bounds
    group = _bounds(release.get("group_first_date"))
    return (group[0] if group else "0000", "9999")


def _group_period(releases: Sequence[Release]) -> tuple[str, str]:
    periods = [_period(r) for r in releases]
    return min(p[0] for p in periods), min(p[1] for p in periods)


def _edition(releases: Sequence[Release]) -> Release:
    """The one edition of a release group that supplies every value."""
    dated = [r for r in releases if _bounds(r.get("date"))]
    if dated:
        year = min(r["date"][:4] for r in dated)
        releases = [r for r in dated if r["date"][:4] == year]
    best = min(_FORMATS.get(r.get("format") or "", 2) for r in releases)
    releases = [r for r in releases if _FORMATS.get(r.get("format") or "", 2) == best]
    common = Counter((r.get("title"), r.get("credit")) for r in releases)
    return min(
        releases,
        key=lambda r: (-common[r.get("title"), r.get("credit")], _period(r)[0], r["id"]),
    )


def _grouped(releases: Sequence[Release]) -> dict[str, list[Release]]:
    groups: dict[str, list[Release]] = {}
    for release in releases:
        groups.setdefault(release.get("group_id") or release["id"], []).append(release)
    return groups


def _winning(releases: Sequence[Release], artists: Collection[str]) -> tuple[str, list[Release]]:
    """The tier that wins and its releases; ``("", [])`` when none can be chosen."""
    for name in _TIERS:
        found = [r for r in releases if tier(r, artists) == name]
        if found:
            return name, found
    return "", []


def settles(releases: Sequence[Release], artists: Collection[str]) -> bool:
    """Whether a whole list is enough: every release that could win has a date."""
    return all(_bounds(r.get("date")) for r in _winning(releases, artists)[1])


def choose(
    releases: Sequence[Release], artists: Collection[str]
) -> tuple[str, str, Release | None]:
    """``(status, reason, release)`` from a complete list."""
    if not releases:
        return "unresolved", "no_releases", None
    name, found = _winning(releases, artists)
    if not found:
        return "review", "only_other_releases", None
    groups = _grouped(found)
    periods = {key: _group_period(members) for key, members in groups.items()}
    first = [
        key for key in groups if all(key == o or periods[key][1] < periods[o][0] for o in groups)
    ]
    if not first:
        return "review", "dates_unclear", None
    members = groups[first[0]]
    edition = _edition(members)
    year, group_first = values_of(edition)["year"], _bounds(edition.get("group_first_date"))
    undated = any(_bounds(r.get("date")) is None for r in members)
    if undated and year and group_first and group_first[0][:4] < year:
        # The undated edition may be the original, and this one a reissue.
        return "review", "dates_unclear", None
    reason = "earliest_album" if name == "album" else "earliest_single"
    return "clear", reason, edition


def alternatives(
    releases: Sequence[Release], artists: Collection[str], suggestion: Release | None
) -> list[Release]:
    """The other release groups, one edition each, then other editions of the suggested one."""

    def rank(members: list[Release]) -> tuple[int, tuple[str, str], str]:
        tiers = [_TIERS.index(t) for r in members if (t := tier(r, artists))]
        return (
            min(tiers, default=len(_TIERS)),
            _group_period(members),
            min(r["id"] for r in members),
        )

    groups = _grouped([r for r in releases if r.get("title") and r.get("id")])
    suggested = None if suggestion is None else suggestion.get("group_id") or suggestion["id"]
    editions = groups.pop(suggested, []) if suggested else []
    listed = []
    for members in sorted(groups.values(), key=rank)[:MAX_GROUPS]:
        preferred = [r for r in members if tier(r, artists)]
        listed.append(_edition(preferred or members))
    others = [r for r in editions if suggestion is not None and r["id"] != suggestion["id"]]
    return listed + sorted(others, key=lambda r: (_period(r), r["id"]))[:_MAX_EDITIONS]
