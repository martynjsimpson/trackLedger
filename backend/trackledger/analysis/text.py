"""Text, filename and duration candidate generation.

DUP-02's job, and the limit of it: this module finds pairs **worth looking at**.
It never establishes that two files hold the same recording. "Similar title is
not same recording; different tags are not proof of different recordings" is the
brief's wording and it is the rule here — the strongest classification any
amount of text agreement can produce is
:attr:`~trackledger.persistence.analysis.EdgeClassification.TEXT_CANDIDATE`.

Three decisions shape it:

**Version tokens are preserved, not normalised away.** The obvious
normalisation — fold case, strip punctuation, collapse whitespace — turns
"Blue Monday (Extended Mix)" and "Blue Monday (Radio Edit)" into strings that
differ by one word out of four, and a fuzzy ratio will happily call those a
match. For a DJ's library that is the single most damaging false positive
available, because those two files are both wanted and neither is a copy of the
other. So version tokens are extracted *before* the fuzzy comparison, compared
separately, and a disagreement is recorded as a contradiction against the pair.

**Blocking is indexed and bounded.** A pair is only ever compared when both
files share a blocking key. At 45,204 supported files an unblocked comparison
would be over a billion pairs, which `TECHNICAL_ARCHITECTURE.md` §7 rules out
explicitly. The keys here are deliberately a mix of selective and forgiving: an
artist-and-title key catches the ordinary case cheaply, a filename key catches
files whose tags are missing entirely, and a token-set-with-duration key catches
the same recording tagged by two different people.

**A file with no tags still gets candidates.** CAT-02 inventories files whose
tags are unreadable, and a library assembled over twenty years has thousands of
them. Their filename is evidence, so it is blocked on and compared; their
acoustic fingerprint is better evidence, and that path is independent of this
one.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz

__all__ = [
    "ALGORITHM",
    "VERSION",
    "VERSION_TOKENS",
    "TextComparison",
    "TextProfile",
    "block_keys",
    "compare",
    "extract_version_tokens",
    "letter_marks",
    "normalise_for_matching",
    "profile_for",
]

ALGORITHM = "text-duration"
VERSION = "v1"

#: Version markers that distinguish one release of a recording from another.
#: Each maps a set of patterns to the canonical token recorded against the pair.
#:
#: These are the distinctions the owner's library is full of and which a naive
#: title comparison destroys. The list is deliberately conservative: a token
#: here causes a contradiction to be recorded, so a false entry would suppress
#: real matches. Patterns are matched as whole words against the normalised
#: form, so "livery" does not match "live" and "Mixes" does not match "mix".
VERSION_TOKENS: dict[str, tuple[str, ...]] = {
    "remix": ("remix", "remixes", "rmx", "rework", "reconstruction", "refix"),
    "extended": ("extended", "long version", "full length", "12 inch", "12inch"),
    "radio": ("radio edit", "radio mix", "radio version", "7 inch", "7inch"),
    "edit": ("edit", "short version", "single version", "single edit"),
    "live": ("live", "in concert", "unplugged"),
    "instrumental": ("instrumental", "beats", "backing track"),
    "acapella": ("acapella", "a cappella", "vocal only", "vocals only"),
    "dub": ("dub", "dub mix", "dubstrumental"),
    "acoustic": ("acoustic", "stripped", "unplugged version"),
    "demo": ("demo", "rough mix", "work in progress"),
    "bootleg": ("bootleg", "unofficial", "white label"),
    "remaster": ("remaster", "remastered", "remasterd"),
    "club": ("club mix", "club version", "dance mix"),
    "karaoke": ("karaoke", "sing along"),
    "mashup": ("mashup", "mash up", "vs", "versus"),
}

#: Words that carry no distinguishing information in a music library and only
#: inflate a token-set comparison. Removed from blocking keys, kept in the
#: strings the fuzzy ratio sees, because dropping them from the comparison
#: itself would make "The Sun" and "Sun" identical rather than merely close.
_STOPWORDS = frozenset({"the", "a", "an", "and", "of", "feat", "ft", "featuring", "with"})

#: Duration band width, in seconds. Ten is wide enough that two rips of the same
#: track with a different trailing silence land together, narrow enough that a
#: three-minute single and a nine-minute mix do not.
_DURATION_BAND_SECONDS = 10

#: Punctuation and separators replaced by a space before comparison. Kept
#: separate from the fold so that "Artist-Title" and "Artist Title" agree.
_SEPARATORS = re.compile(r"[\W_]+", re.UNICODE)

#: Bracketed segments, where version information almost always lives.
_BRACKETED = re.compile(r"[(\[{]([^)\]}]*)[)\]}]")

#: Common filename decorations: leading track numbers, trailing bitrate or
#: source markers. Stripped from a filename stem so that "03 - Title" and
#: "Title" block together.
_LEADING_TRACK = re.compile(r"^\s*\d{1,3}\s*[-._)\]]\s*")
_TRAILING_NOISE = re.compile(
    r"\s*[-_(\[]?\s*(?:\d{2,3}\s?kbps|v\d|www\.\S+|mp3|flac|cdq|hq)\s*[)\]]?\s*$",
    re.IGNORECASE,
)


def normalise_for_matching(value: str | None) -> str:
    """Casefolded, accent-folded, punctuation-stripped form for comparison.

    More aggressive than :func:`trackledger.catalogue.observer.normalise_text`,
    which exists for search and keeps the string recognisable. This one exists
    for matching, where "Röyksopp" and "Roeyksopp" and "ROYKSOPP" must all meet.
    Both are stored alongside the original; neither replaces it.
    """
    if not value:
        return ""
    # NFKD then dropping combining marks folds accents without a lookup table,
    # and also normalises compatibility forms like a full-width colon.
    decomposed = unicodedata.normalize("NFKD", value)
    stripped = "".join(char for char in decomposed if not unicodedata.combining(char))
    spaced = _SEPARATORS.sub(" ", stripped)
    return " ".join(spaced.split()).casefold()


def letter_marks(value: str | None) -> list[str]:
    """The marks :func:`normalise_for_matching` drops that make a different letter.

    An accent on a Latin letter is spelling. Elsewhere it is not: カ and ガ, or и and й,
    are different letters.
    """
    kept: list[str] = []
    base = ""
    for char in unicodedata.normalize("NFKD", value or ""):
        if not unicodedata.combining(char):
            base = char
        elif not unicodedata.name(base or " ", "").startswith("LATIN"):
            kept.append(base.casefold() + char)
    return kept


def extract_version_tokens(*values: str | None) -> frozenset[str]:
    """Version markers found in any of ``values``.

    Bracketed segments are weighted no differently from the rest of the title:
    "Blue Monday - Extended" and "Blue Monday (Extended Mix)" mean the same
    thing, and only one of them puts it in brackets.

    Matched on word boundaries against the normalised form, so a token cannot
    be found inside an unrelated word.
    """
    found: set[str] = set()
    for value in values:
        normalised = normalise_for_matching(value)
        if not normalised:
            continue
        padded = f" {normalised} "
        for token, patterns in VERSION_TOKENS.items():
            for pattern in patterns:
                if f" {normalise_for_matching(pattern)} " in padded:
                    found.add(token)
                    break
    return frozenset(found)


def _significant_tokens(normalised: str) -> tuple[str, ...]:
    """Words worth blocking on: not stopwords, not single characters."""
    return tuple(
        token for token in normalised.split() if token not in _STOPWORDS and len(token) > 1
    )


def _filename_stem(relative_path: str) -> str:
    """The filename without its directory, extension or usual decorations."""
    name = relative_path.rsplit("/", 1)[-1]
    stem = name.rsplit(".", 1)[0] if "." in name else name
    stem = _LEADING_TRACK.sub("", stem)
    stem = _TRAILING_NOISE.sub("", stem)
    return stem


def _short_key(prefix: str, value: str) -> str:
    """A bounded, stable blocking key.

    Hashed because a title can be 400 characters and the index column is 128,
    and because truncating instead would make every long title with the same
    opening share a key. Twelve hex characters is 48 bits: collisions are
    irrelevant here, since a block is a *candidate* set that is then compared
    properly.
    """
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}:{digest}"


@dataclass(frozen=True, slots=True)
class TextProfile:
    """Everything this mechanism knows about one file.

    Built once per revision and used for both blocking and comparison, so the
    two cannot disagree about what a file's title is.
    """

    artist: str
    title: str
    album: str
    #: Filename stem, normalised. The fallback when tags are absent, and the
    #: reason an untagged file still reaches candidate generation.
    stem: str
    duration_seconds: float | None
    version_tokens: frozenset[str]

    @property
    def has_text(self) -> bool:
        """Whether anything at all is known about this file's identity."""
        return bool(self.artist or self.title or self.stem)

    @property
    def combined(self) -> str:
        """The string the fuzzy ratio compares.

        Artist and title together, falling back to the filename stem when tags
        give nothing. Comparing a tagged file's "artist title" against an
        untagged file's filename stem is exactly the comparison wanted: the
        stem usually *is* "artist - title".
        """
        joined = f"{self.artist} {self.title}".strip()
        return joined or self.stem

    @property
    def duration_band(self) -> int | None:
        if self.duration_seconds is None:
            return None
        return int(self.duration_seconds // _DURATION_BAND_SECONDS)


def profile_for(
    *,
    artist: str | None,
    title: str | None,
    album: str | None,
    relative_path: str,
    duration_seconds: float | None,
) -> TextProfile:
    """Build a profile from one revision's observed values."""
    stem = _filename_stem(relative_path)
    return TextProfile(
        artist=normalise_for_matching(artist),
        title=normalise_for_matching(title),
        album=normalise_for_matching(album),
        stem=normalise_for_matching(stem),
        duration_seconds=duration_seconds,
        # Taken from the filename as well as the title. A file tagged
        # "Blue Monday" whose name is "Blue Monday (Extended Mix).mp3" is an
        # extended mix, and the tag is simply incomplete.
        version_tokens=extract_version_tokens(title, stem),
    )


def block_keys(profile: TextProfile) -> list[str]:
    """Blocking keys for one file.

    Four kinds, each catching a case the others miss:

    - **artist and title** — the ordinary case, and the most selective.
    - **title with a duration band** — the same recording credited to
      "Artist feat. Other" on one copy and "Artist" on the other.
    - **filename stem** — files whose tags are missing or useless.
    - **significant title tokens with a duration band** — the same recording
      whose two copies order or punctuate the title differently.

    Duration bands are emitted twice, offset by half a band, so two copies
      either side of a band boundary still meet.
    """
    keys: set[str] = set()
    if not profile.has_text:
        return []

    if profile.artist and profile.title:
        keys.add(_short_key("at", f"{profile.artist}|{profile.title}"))
    if profile.stem:
        keys.add(_short_key("fn", profile.stem))

    bands: list[int] = []
    if profile.duration_seconds is not None:
        primary = int(profile.duration_seconds // _DURATION_BAND_SECONDS)
        shifted = int(
            (profile.duration_seconds + _DURATION_BAND_SECONDS / 2) // _DURATION_BAND_SECONDS
        )
        bands = sorted({primary, shifted})

    for band in bands or [-1]:
        suffix = "" if band < 0 else f"|{band}"
        if profile.title:
            keys.add(_short_key("td", f"{profile.title}{suffix}"))
        tokens = _significant_tokens(profile.title or profile.stem)
        if len(tokens) >= 2:
            keys.add(_short_key("tk", "|".join(sorted(set(tokens))) + suffix))

    return sorted(keys)


@dataclass(frozen=True, slots=True)
class TextComparison:
    """How alike two files' text is, and what disagrees."""

    score: float
    #: Version tokens present on one side and not the other. A non-empty set is
    #: a reason to doubt a match, not to reject it outright: a tag may simply
    #: be incomplete. Shown to the owner either way.
    contradictions: frozenset[str]
    #: Absolute duration difference in seconds, where both are known.
    duration_delta: float | None
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def has_contradiction(self) -> bool:
        return bool(self.contradictions)

    def as_dict(self) -> dict[str, Any]:
        return {
            "score": round(self.score, 4),
            "contradictions": sorted(self.contradictions),
            "duration_delta_seconds": (
                None if self.duration_delta is None else round(self.duration_delta, 2)
            ),
            **self.detail,
        }


def compare(a: TextProfile, b: TextProfile) -> TextComparison:
    """Compare two profiles.

    ``token_set_ratio`` rather than a plain ratio, because "Artist - Title" and
    "Title - Artist" are the same file named by two different rippers, and
    because a featured-artist credit moved between the artist and title fields
    should not look like a different track. It is applied only within a
    candidate block, never across the library.
    """
    left = a.combined
    right = b.combined
    score = fuzz.token_set_ratio(left, right) / 100.0 if left and right else 0.0

    delta: float | None = None
    if a.duration_seconds is not None and b.duration_seconds is not None:
        delta = abs(a.duration_seconds - b.duration_seconds)

    return TextComparison(
        score=score,
        contradictions=frozenset(a.version_tokens ^ b.version_tokens),
        duration_delta=delta,
        detail={
            "compared": [left, right],
            "version_tokens": [sorted(a.version_tokens), sorted(b.version_tokens)],
            "album_match": bool(a.album and a.album == b.album),
            "limitations": [
                "Text and duration agreement is candidate-generation evidence only. "
                "It never establishes that two files hold the same recording, and is "
                "never sufficient grounds to remove one.",
            ],
        },
    )
