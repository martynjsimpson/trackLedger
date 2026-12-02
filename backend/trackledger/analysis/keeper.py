"""Which copy to keep, and why.

DUP-05's ranking, in the agreed order: valid and playable audio, then the best
supported audio quality, then reliable metadata completeness, then artwork
quality, then preferred file location, then a deterministic tie-breaker. Each
step is consulted only when the one before it could not separate the files, and
the step that decided is recorded.

The part of this that required a decision is **quality**, and the decision is to
admit that quality is often not comparable.

A naive ranking sorts by bitrate. That is wrong in three separate ways that a
real library contains thousands of instances of. 256 kbps AAC is not worse than
320 kbps MP3 — they are different codecs and the numbers do not describe the
same thing. An ALAC file's container-declared bitrate is its *decoded* PCM rate,
roughly ten times what it stores, so it beats everything while telling you
nothing ([ADR-0015](../../../docs/adr/0015-bitrate-is-not-comparable-across-codecs.md)).
And a FLAC file is not evidence of lossless provenance: an MP3 decoded and
re-encoded to FLAC is lossless from that moment on and carries every artefact of
the MP3 it came from.

So :func:`compare_quality` has four answers, not three, and the fourth is
``INCOMPARABLE``. A group whose best candidates cannot be separated is reported
``unresolved`` and held for review rather than settled by a number that does not
mean what it appears to. There is deliberately no composite cross-codec quality
score, and no transcode detection — that is 0.6, and guessing at it here would
be exactly the "suspected transcode treated as proven" the PRD forbids.

The one exception, which is configurable and explained wherever it is applied:
a lossy file whose measured bitrate is below
``TRACKLEDGER_KEEPER_LOSSY_FLOOR_BPS`` loses to a lossless copy of the same
recording. A 96 kbps MP3 against a FLAC is not a judgement call in practice, and
refusing to make it would leave the most common real duplicate in a large old
collection permanently unresolved. See
[ADR-0020](../../../docs/adr/0020-cross-codec-quality-is-held-for-review.md).

**Nothing here decides anything.** A recommendation is a suggestion with its
reasoning attached, always overridable, and the owner is entitled to keep every
copy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from trackledger.catalogue.formats import AudioCodec, BitrateSource
from trackledger.persistence.analysis import KeeperOutcome

if TYPE_CHECKING:
    from collections.abc import Sequence
    from uuid import UUID

__all__ = [
    "KeeperCandidate",
    "KeeperDecision",
    "QualityComparison",
    "QualityVerdict",
    "compare_quality",
    "metadata_score",
    "recommend_keeper",
]

#: Bitrate sources that describe the **encoded** stream, and so can be compared
#: with each other within one codec. ``CONTAINER_HEADER`` is absent on purpose:
#: for ALAC it is the decoded PCM rate, so it is not the same measurement.
_ENCODED_BITRATE_SOURCES = frozenset(
    {BitrateSource.FRAME_HEADER.value, BitrateSource.FRAME_SIZES.value}
)

#: Field weights for metadata completeness. Identity fields count for more
#: because a file missing its artist is harder to live with than one missing its
#: genre. Consulted only when audio quality could not separate two files —
#: DUP-05 is explicit that "lower-quality copies must not win simply because
#: they are better tagged".
_FIELD_WEIGHTS: dict[str, int] = {
    "artist": 3,
    "title": 3,
    "album": 2,
    "album_artist": 1,
    "year": 1,
    "track_number": 1,
    "genre": 1,
}


class QualityVerdict(StrEnum):
    """How one candidate's audio quality compares with another's."""

    BETTER = "better"
    WORSE = "worse"
    #: Genuinely interchangeable on the evidence available.
    EQUAL = "equal"
    #: Cannot be compared on evidence. Not "about the same" — unknown. The
    #: distinction is the whole point: a group containing an incomparable pair
    #: is held for review rather than decided.
    INCOMPARABLE = "incomparable"


@dataclass(frozen=True, slots=True)
class QualityComparison:
    """A quality verdict with the reason it was reached."""

    verdict: QualityVerdict
    reason: str

    def as_dict(self) -> dict[str, str]:
        return {"verdict": self.verdict.value, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class KeeperCandidate:
    """One file in a review group, with everything the ranking consults.

    Flat and self-contained rather than holding ORM rows, so the ranking can be
    tested exhaustively without a database — and so the explanation stored with
    a recommendation cannot drift from the values it was computed from.
    """

    file_id: UUID
    revision_id: UUID
    relative_path: str
    size_bytes: int
    sha256: str

    parse_status: str
    container: str | None
    audio_codec: str | None
    lossless: bool | None
    bit_depth: int | None
    bitrate_bps: int | None
    bitrate_source: str | None
    sample_rate_hz: int | None
    channels: int | None
    duration_seconds: float | None

    #: Observed tag values, by the column names in ``file_tags``.
    tags: dict[str, str | None] = field(default_factory=dict)
    artwork_count: int = 0
    #: Largest embedded image's pixel area, where the format declared one.
    artwork_pixels: int = 0
    artwork_bytes: int = 0

    @property
    def is_valid(self) -> bool:
        """Whether this file is playable audio as far as the catalogue knows.

        A parse failure or an undetected codec disqualifies a file from being
        recommended as the keeper, and from being the last copy standing. The
        catalogue records *why* it failed, and that reason is what the review
        shows instead of a ranking.
        """
        return self.parse_status == "ok" and self.audio_codec is not None

    @property
    def codec(self) -> AudioCodec | None:
        if self.audio_codec is None:
            return None
        try:
            return AudioCodec(self.audio_codec)
        except ValueError:  # pragma: no cover - the column has a CHECK
            return None

    @property
    def path_depth(self) -> int:
        return self.relative_path.count("/")


def metadata_score(candidate: KeeperCandidate) -> int:
    """Weighted count of populated tag fields.

    "Reliable metadata completeness" measured as the presence of values worth
    having. Deliberately not a quality judgement about the values themselves:
    this release has no external source to check them against, so claiming one
    artist string is more correct than another would be an invention.
    """
    return sum(
        weight
        for field_name, weight in _FIELD_WEIGHTS.items()
        if (candidate.tags.get(field_name) or "").strip()
    )


def _artwork_rank(candidate: KeeperCandidate) -> tuple[int, int, int]:
    """Artwork quality, highest first when compared as a tuple."""
    return (
        1 if candidate.artwork_count else 0,
        candidate.artwork_pixels,
        candidate.artwork_bytes,
    )


def compare_quality(
    a: KeeperCandidate, b: KeeperCandidate, *, lossy_floor_bps: int
) -> QualityComparison:
    """Compare ``a``'s audio quality with ``b``'s.

    Returns a verdict about ``a``: ``BETTER`` means ``a`` is the one to keep on
    quality grounds.
    """
    if not a.is_valid and not b.is_valid:
        return QualityComparison(QualityVerdict.INCOMPARABLE, "neither file is valid audio")
    if not a.is_valid:
        return QualityComparison(QualityVerdict.WORSE, f"{a.relative_path} is not valid audio")
    if not b.is_valid:
        return QualityComparison(QualityVerdict.BETTER, f"{b.relative_path} is not valid audio")

    a_lossless = bool(a.lossless)
    b_lossless = bool(b.lossless)

    if a_lossless and b_lossless:
        return _compare_lossless(a, b)
    if a_lossless != b_lossless:
        lossless, lossy = (a, b) if a_lossless else (b, a)
        comparison = _compare_across_losslessness(lossless, lossy, lossy_floor_bps=lossy_floor_bps)
        if comparison.verdict is QualityVerdict.BETTER and lossless is b:
            return QualityComparison(QualityVerdict.WORSE, comparison.reason)
        return comparison
    return _compare_lossy(a, b)


def _compare_lossless(a: KeeperCandidate, b: KeeperCandidate) -> QualityComparison:
    """Two lossless files.

    Equal when their sample rate, bit depth and channel count match: both store
    the audio without loss, so at identical parameters they are interchangeable
    on quality however different their containers.

    **Different parameters are incomparable, not ranked.** A 24-bit/96 kHz FLAC
    beside a 16-bit/44.1 kHz one looks like an easy win for the first, and it is
    not: an upsampled or re-encoded file is lossless and poor, and the PRD says
    so directly — "a lossless container is not evidence of lossless provenance",
    "a high sample rate does not prove high-quality provenance". The pair is
    shown side by side with both sets of properties and the owner decides.
    """
    same = (
        a.sample_rate_hz == b.sample_rate_hz
        and a.bit_depth == b.bit_depth
        and a.channels == b.channels
    )
    if same:
        a_codec = a.codec.value if a.codec else "unknown"
        b_codec = b.codec.value if b.codec else "unknown"
        detail = (
            f"both lossless at {a.sample_rate_hz} Hz{f', {a.bit_depth}-bit' if a.bit_depth else ''}"
        )
        if a_codec == b_codec:
            return QualityComparison(QualityVerdict.EQUAL, f"{detail}, both {a_codec}")
        return QualityComparison(
            QualityVerdict.EQUAL,
            f"{detail}; {a_codec} and {b_codec} both store it without loss",
        )
    return QualityComparison(
        QualityVerdict.INCOMPARABLE,
        (
            "both lossless but at different parameters "
            f"({_describe_lossless(a)} against {_describe_lossless(b)}). A higher "
            "sample rate or bit depth is not evidence of better provenance — an "
            "upsampled file is lossless and no better than its source — so this is "
            "left for review"
        ),
    )


def _describe_lossless(candidate: KeeperCandidate) -> str:
    parts = [f"{candidate.sample_rate_hz or '?'} Hz"]
    if candidate.bit_depth:
        parts.append(f"{candidate.bit_depth}-bit")
    if candidate.channels:
        parts.append(f"{candidate.channels} ch")
    return ", ".join(parts)


def _compare_across_losslessness(
    lossless: KeeperCandidate, lossy: KeeperCandidate, *, lossy_floor_bps: int
) -> QualityComparison:
    """One lossless file against one lossy file.

    Returns a verdict about ``lossless``. The caller flips it when the lossless
    file is the second argument.
    """
    bitrate = lossy.bitrate_bps
    if bitrate is None or lossy.bitrate_source not in _ENCODED_BITRATE_SOURCES:
        return QualityComparison(
            QualityVerdict.INCOMPARABLE,
            (
                f"{lossy.relative_path} is lossy with no comparably measured bitrate "
                f"(source: {lossy.bitrate_source or 'unrecorded'}), so it cannot be "
                "weighed against lossless audio"
            ),
        )
    if bitrate < lossy_floor_bps:
        return QualityComparison(
            QualityVerdict.BETTER,
            (
                f"{lossless.relative_path} is lossless {lossless.audio_codec}, against "
                f"{bitrate // 1000} kbps {lossy.audio_codec} — below the "
                f"{lossy_floor_bps // 1000} kbps floor at which a lossy copy is treated "
                "as clearly worse"
            ),
        )
    return QualityComparison(
        QualityVerdict.INCOMPARABLE,
        (
            f"lossless {lossless.audio_codec} against {bitrate // 1000} kbps "
            f"{lossy.audio_codec}. At or above the {lossy_floor_bps // 1000} kbps floor "
            "there is no evidence here that settles it: a lossless container is not "
            "proof of lossless provenance, and no cross-codec quality score exists. "
            "Held for review"
        ),
    )


def _compare_lossy(a: KeeperCandidate, b: KeeperCandidate) -> QualityComparison:
    """Two lossy files.

    Bitrate decides, and **only** within one codec measured the same way. Across
    codecs it decides nothing: ADR-0015 is the whole argument and this is where
    it is enforced.
    """
    if a.audio_codec != b.audio_codec:
        return QualityComparison(
            QualityVerdict.INCOMPARABLE,
            (
                f"{a.audio_codec} against {b.audio_codec}. A bitrate belongs to its "
                "codec: 256 kbps AAC and 320 kbps MP3 do not describe the same thing, "
                "and there is no composite cross-codec quality score"
            ),
        )
    if a.bitrate_bps is None or b.bitrate_bps is None:
        return QualityComparison(
            QualityVerdict.INCOMPARABLE,
            "one of the two has no recorded bitrate, so they cannot be compared",
        )
    if a.bitrate_source != b.bitrate_source:
        return QualityComparison(
            QualityVerdict.INCOMPARABLE,
            (
                f"their bitrates were obtained differently ({a.bitrate_source} against "
                f"{b.bitrate_source}), so the numbers are not the same measurement"
            ),
        )
    if a.bitrate_source not in _ENCODED_BITRATE_SOURCES:
        return QualityComparison(
            QualityVerdict.INCOMPARABLE,
            (
                f"both bitrates come from the container header, which does not reliably "
                f"describe the stored stream for {a.audio_codec}"
            ),
        )

    if a.bitrate_bps != b.bitrate_bps:
        better = a.bitrate_bps > b.bitrate_bps
        return QualityComparison(
            QualityVerdict.BETTER if better else QualityVerdict.WORSE,
            (
                f"{a.bitrate_bps // 1000} kbps against {b.bitrate_bps // 1000} kbps, "
                f"both {a.audio_codec} measured from {a.bitrate_source}"
            ),
        )
    if (a.sample_rate_hz or 0) != (b.sample_rate_hz or 0):
        better = (a.sample_rate_hz or 0) > (b.sample_rate_hz or 0)
        return QualityComparison(
            QualityVerdict.BETTER if better else QualityVerdict.WORSE,
            (
                f"equal bitrate; {a.sample_rate_hz} Hz against {b.sample_rate_hz} Hz "
                f"within {a.audio_codec}"
            ),
        )
    return QualityComparison(
        QualityVerdict.EQUAL,
        f"both {a.audio_codec} at {(a.bitrate_bps or 0) // 1000} kbps and {a.sample_rate_hz} Hz",
    )


@dataclass(frozen=True, slots=True)
class KeeperDecision:
    """A recommendation, or a reasoned refusal to make one."""

    outcome: KeeperOutcome
    recommended_file_id: UUID | None
    #: Which ranking step settled it, or why nothing could.
    reason_code: str
    explanation: dict[str, Any]


def recommend_keeper(
    candidates: Sequence[KeeperCandidate],
    *,
    lossy_floor_bps: int,
    path_preferences: Sequence[str] = (),
    audio_is_identical: bool = False,
) -> KeeperDecision:
    """Recommend which of ``candidates`` to keep.

    Args:
        candidates: The group's members.
        lossy_floor_bps: The one cross-codec exception (ADR-0020).
        path_preferences: Ordered path prefixes preferred on a tie.
        audio_is_identical: Whether the group's relation already establishes
            that every member holds the same audio.

    ``audio_is_identical`` matters more than it looks. For a byte, payload or
    decoded equality group the audio is identical **by construction** — that is
    the group's entire claim — so comparing bitrates within it is not just
    unnecessary, it produces a wrong answer. Two AAC files with the same
    payload hash hold the same encoded audio, and yet ``_compare_lossy`` would
    call them incomparable, because an AAC bitrate comes from the container
    header and is not a measurement that can be compared. The group would then
    be reported ``unresolved`` when the quality question had already been
    settled by stronger evidence than a bitrate.

    So for those groups the quality step is skipped and the decision falls to
    metadata, artwork, location and the tie-breaker — which is exactly what
    distinguishes two otherwise identical copies. Quality comparison is for
    pairs the *owner* has confirmed equivalent on acoustic evidence, where the
    encodings genuinely differ and the question is genuinely open.

    Returns :attr:`~trackledger.persistence.analysis.KeeperOutcome.UNRESOLVED`
    rather than forcing a winner when quality cannot be compared, and
    ``NO_VALID_FILE`` when nothing in the group is playable. Both are answers,
    and both are more useful than a confident wrong one.
    """
    if len(candidates) < 2:
        return KeeperDecision(
            outcome=KeeperOutcome.UNRESOLVED,
            recommended_file_id=None,
            reason_code="group_too_small",
            explanation={
                "summary": "A group needs at least two members to have a keeper.",
                "members": len(candidates),
            },
        )

    valid = [candidate for candidate in candidates if candidate.is_valid]
    invalid = [candidate for candidate in candidates if not candidate.is_valid]

    if not valid:
        return KeeperDecision(
            outcome=KeeperOutcome.NO_VALID_FILE,
            recommended_file_id=None,
            reason_code="no_valid_audio",
            explanation={
                "summary": (
                    "No member of this group is valid, playable audio, so there is "
                    "nothing to recommend and nothing may be marked unwanted."
                ),
                "invalid": [
                    {"path": c.relative_path, "parse_status": c.parse_status} for c in invalid
                ],
            },
        )

    if len(valid) == 1:
        return KeeperDecision(
            outcome=KeeperOutcome.RECOMMENDED,
            recommended_file_id=valid[0].file_id,
            reason_code="only_valid_audio",
            explanation={
                "summary": (
                    f"{valid[0].relative_path} is the only member that is valid, playable audio."
                ),
                "criterion": "valid_audio",
                "invalid": [
                    {"path": c.relative_path, "parse_status": c.parse_status} for c in invalid
                ],
            },
        )

    if audio_is_identical:
        return _decide_among_equals(
            valid,
            path_preferences=path_preferences,
            quality_note=(
                "Every copy in this group holds the same audio — that is what the "
                "group means — so audio quality cannot separate them and the later "
                "criteria decide."
            ),
            comparisons=[],
        )

    # Step 2: quality. Everything not beaten by something else survives.
    comparisons: list[dict[str, Any]] = []
    dominated: set[UUID] = set()
    for first in valid:
        for second in valid:
            if first.revision_id == second.revision_id:
                continue
            comparison = compare_quality(first, second, lossy_floor_bps=lossy_floor_bps)
            if comparison.verdict is QualityVerdict.BETTER:
                dominated.add(second.file_id)
            # Recorded once per unordered pair, so the explanation is readable.
            if str(first.revision_id) < str(second.revision_id):
                comparisons.append(
                    {
                        "a": first.relative_path,
                        "b": second.relative_path,
                        **comparison.as_dict(),
                    }
                )

    best = [candidate for candidate in valid if candidate.file_id not in dominated]
    if not best:  # pragma: no cover - a cycle is impossible with these rules
        best = list(valid)

    if len(best) == 1:
        return KeeperDecision(
            outcome=KeeperOutcome.RECOMMENDED,
            recommended_file_id=best[0].file_id,
            reason_code="best_audio_quality",
            explanation={
                "summary": (
                    f"{best[0].relative_path} has the best supported audio quality in this group."
                ),
                "criterion": "audio_quality",
                "comparisons": comparisons,
                "ranking": _ranking_detail(valid),
            },
        )

    # Several survivors. They are either genuinely equal, in which case the
    # later criteria apply, or incomparable, in which case nothing below
    # quality is allowed to break the tie: choosing on tags would be exactly
    # the "lower-quality copy wins because it is better tagged" DUP-05 forbids.
    incomparable = [
        comparison
        for comparison in comparisons
        if comparison["verdict"] == QualityVerdict.INCOMPARABLE.value
        and {comparison["a"], comparison["b"]} <= {candidate.relative_path for candidate in best}
    ]
    if incomparable:
        return KeeperDecision(
            outcome=KeeperOutcome.UNRESOLVED,
            recommended_file_id=None,
            reason_code="quality_incomparable",
            explanation={
                "summary": (
                    "The best candidates in this group cannot be compared on audio "
                    "quality with the evidence available, so no keeper is recommended. "
                    "Compare them yourself below — the properties that differ are "
                    "shown side by side."
                ),
                "criterion": "audio_quality",
                "tied": [candidate.relative_path for candidate in best],
                "comparisons": comparisons,
                "unresolved_pairs": incomparable,
                "ranking": _ranking_detail(valid),
            },
        )

    # Equal on quality. Steps 3 to 6, in order.
    return _decide_among_equals(
        best,
        path_preferences=path_preferences,
        quality_note="equal across the best candidates",
        comparisons=comparisons,
    )


def _decide_among_equals(
    candidates: Sequence[KeeperCandidate],
    *,
    path_preferences: Sequence[str],
    quality_note: str,
    comparisons: list[dict[str, Any]],
) -> KeeperDecision:
    """Apply steps 3 to 6 to candidates that quality could not separate.

    Metadata completeness, then artwork, then location, then a deterministic
    tie-breaker. Reached only once quality is settled or is identical by
    construction — DUP-05 is explicit that a lower-quality copy must not win
    for being better tagged, and this is the function that would do it if it
    were reached too early.
    """
    ranked = sorted(
        candidates,
        key=lambda candidate: (
            -metadata_score(candidate),
            tuple(-value for value in _artwork_rank(candidate)),
            _path_rank(candidate, path_preferences),
            _tie_break(candidate),
        ),
    )
    winner = ranked[0]
    if len(ranked) == 1:  # pragma: no cover - callers pass at least two
        return KeeperDecision(
            outcome=KeeperOutcome.RECOMMENDED,
            recommended_file_id=winner.file_id,
            reason_code="only_candidate",
            explanation={
                "summary": f"{winner.relative_path} is the only candidate.",
                "ranking": _ranking_detail(ranked),
            },
        )
    criterion, reason_code, summary = _which_criterion_decided(winner, ranked[1], path_preferences)

    return KeeperDecision(
        outcome=KeeperOutcome.RECOMMENDED,
        recommended_file_id=winner.file_id,
        reason_code=reason_code,
        explanation={
            "summary": summary,
            "criterion": criterion,
            "quality": quality_note,
            "comparisons": comparisons,
            "ranking": _ranking_detail(ranked),
        },
    )


def _path_rank(candidate: KeeperCandidate, preferences: Sequence[str]) -> tuple[int, int, int]:
    """Location *preference*, lowest first. Criterion 5 of six.

    A configured prefix wins if one matches; otherwise the shallower path, then
    the shorter name. "Preferred file location" with nothing configured still
    has to mean something, and both fallbacks earn their place: a file two
    directories down is more likely to be the organised copy than one five
    directories down in a dated import folder, and between ``01 - Track.mp3``
    and ``01 - Track (copy).mp3`` the shorter name is the original.

    Deliberately **not** including the path itself. An earlier version did, and
    because a library's paths are unique it always separated two candidates —
    which made criterion 6, the deterministic tie-breaker, unreachable. Two
    copies at the same depth with the same name length are genuinely equally
    preferred, and saying so is more honest than inventing a preference out of
    alphabetical order.
    """
    matched = len(preferences)
    for index, prefix in enumerate(preferences):
        if candidate.relative_path.startswith(prefix):
            matched = index
            break
    return (matched, candidate.path_depth, len(candidate.relative_path))


def _tie_break(candidate: KeeperCandidate) -> tuple[str, str, str]:
    """Criterion 6: stable, arbitrary, and the same on every rerun.

    Path first, because alphabetical order is something a person can predict;
    then the content hash and the file id, which guarantee an answer even for
    two files whose paths somehow compare equal.
    """
    return (candidate.relative_path, candidate.sha256, str(candidate.file_id))


def _which_criterion_decided(
    winner: KeeperCandidate, runner_up: KeeperCandidate, preferences: Sequence[str]
) -> tuple[str, str, str]:
    """Which of steps 3 to 6 separated the winner from the next candidate.

    Reported rather than inferred, because "why did it pick that one?" is the
    question an owner asks about every recommendation they disagree with.
    """
    if metadata_score(winner) != metadata_score(runner_up):
        return (
            "metadata_completeness",
            "metadata_completeness",
            (
                f"Equal audio quality, so the more completely tagged copy wins: "
                f"{winner.relative_path} scores {metadata_score(winner)} against "
                f"{metadata_score(runner_up)}."
            ),
        )
    if _artwork_rank(winner) != _artwork_rank(runner_up):
        return (
            "artwork_quality",
            "artwork_quality",
            (
                "Equal audio quality and metadata, so the better embedded artwork "
                f"wins: {winner.relative_path} carries {winner.artwork_count} image(s) "
                f"against {runner_up.artwork_count}."
            ),
        )
    if _path_rank(winner, preferences) != _path_rank(runner_up, preferences):
        return (
            "preferred_location",
            "preferred_location",
            (
                "Equal on audio, metadata and artwork, so location decides: "
                f"{winner.relative_path} is preferred over {runner_up.relative_path}."
            ),
        )
    return (
        "deterministic_tie_break",
        "deterministic_tie_break",
        (
            "These copies are indistinguishable on every criterion, so the choice is "
            f"an arbitrary but stable one: {winner.relative_path}. It will be the same "
            "on every rerun. Any of them is as good as another."
        ),
    )


def _ranking_detail(candidates: Sequence[KeeperCandidate]) -> list[dict[str, Any]]:
    """The values the ranking actually used, per candidate.

    Stored with the recommendation so the reasoning survives a later threshold
    change: an owner asking why last week's recommendation said what it did gets
    the numbers it was computed from, not today's.
    """
    return [
        {
            "path": candidate.relative_path,
            "valid": candidate.is_valid,
            "parse_status": candidate.parse_status,
            "codec": candidate.audio_codec,
            "container": candidate.container,
            "lossless": candidate.lossless,
            "bitrate_bps": candidate.bitrate_bps,
            "bitrate_source": candidate.bitrate_source,
            "sample_rate_hz": candidate.sample_rate_hz,
            "bit_depth": candidate.bit_depth,
            "channels": candidate.channels,
            "duration_seconds": candidate.duration_seconds,
            "size_bytes": candidate.size_bytes,
            "metadata_score": metadata_score(candidate),
            "artwork_count": candidate.artwork_count,
            "artwork_pixels": candidate.artwork_pixels,
        }
        for candidate in candidates
    ]
