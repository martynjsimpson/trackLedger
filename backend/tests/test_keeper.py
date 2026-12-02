"""Keeper recommendations: the ranking, and where it refuses to decide.

DUP-05's ranking, tested as a matrix rather than by example, because the
interesting cases are the ones where it must *not* produce an answer. Three
properties carry most of the weight:

**Better audio wins, even with worse tags.** "Lower-quality copies must not win
simply because they are better tagged" is the requirement, and the only way to
be sure of it is to construct the case deliberately: a 320 kbps file with no
tags at all against a 128 kbps file with everything.

**A bitrate belongs to its codec.** 256 kbps AAC against 320 kbps MP3 is not a
comparison, and neither is an ALAC file's container-declared rate against
anything, because for ALAC that number is the decoded PCM rate.

**Incomparable is an answer.** A group whose best candidates cannot be
separated on evidence reports ``unresolved`` with its reasoning, rather than
picking one and sounding certain.

These are pure functions over flat candidates, so the whole matrix runs without
a database or a file.
"""

from __future__ import annotations

import uuid

import pytest

from trackledger.analysis.keeper import (
    KeeperCandidate,
    QualityVerdict,
    compare_quality,
    metadata_score,
    recommend_keeper,
)
from trackledger.persistence.analysis import KeeperOutcome

FLOOR = 192_000

FULL_TAGS = {
    "artist": "An Artist",
    "title": "A Title",
    "album": "An Album",
    "album_artist": "An Artist",
    "genre": "Electronic",
    "year": "1999",
    "track_number": "4",
}


def candidate(
    path: str,
    *,
    codec: str | None = "mp3",
    container: str = "mp3",
    lossless: bool | None = False,
    bitrate: int | None = 320_000,
    bitrate_source: str | None = "frame_header",
    sample_rate: int | None = 44_100,
    bit_depth: int | None = None,
    channels: int | None = 2,
    parse_status: str = "ok",
    tags: dict[str, str] | None = None,
    artwork: int = 0,
    artwork_pixels: int = 0,
    sha256: str | None = None,
    size: int = 5_000_000,
) -> KeeperCandidate:
    """A candidate with sensible defaults, so each test states only what it means."""
    return KeeperCandidate(
        file_id=uuid.uuid4(),
        revision_id=uuid.uuid4(),
        relative_path=path,
        size_bytes=size,
        sha256=sha256 or uuid.uuid4().hex * 2,
        parse_status=parse_status,
        container=container,
        audio_codec=codec,
        lossless=lossless,
        bit_depth=bit_depth,
        bitrate_bps=bitrate,
        bitrate_source=bitrate_source,
        sample_rate_hz=sample_rate,
        channels=channels,
        duration_seconds=240.0,
        tags=dict(tags or {}),
        artwork_count=artwork,
        artwork_pixels=artwork_pixels,
    )


def flac(
    path: str, *, bit_depth: int = 16, sample_rate: int = 44_100, **kwargs: object
) -> KeeperCandidate:
    return candidate(
        path,
        codec="flac",
        container="flac",
        lossless=True,
        bitrate=900_000,
        bitrate_source="frame_sizes",
        bit_depth=bit_depth,
        sample_rate=sample_rate,
        **kwargs,  # type: ignore[arg-type]
    )


class TestQualityWithinOneCodec:
    """Where a bitrate comparison is actually valid."""

    def test_the_higher_bitrate_wins(self) -> None:
        high = candidate("high.mp3", bitrate=320_000)
        low = candidate("low.mp3", bitrate=128_000)
        assert compare_quality(high, low, lossy_floor_bps=FLOOR).verdict is QualityVerdict.BETTER
        assert compare_quality(low, high, lossy_floor_bps=FLOOR).verdict is QualityVerdict.WORSE

    def test_equal_bitrate_and_rate_is_equal(self) -> None:
        verdict = compare_quality(
            candidate("a.mp3"), candidate("b.mp3"), lossy_floor_bps=FLOOR
        ).verdict
        assert verdict is QualityVerdict.EQUAL

    def test_a_higher_sample_rate_breaks_an_equal_bitrate(self) -> None:
        wide = candidate("wide.mp3", sample_rate=48_000)
        narrow = candidate("narrow.mp3", sample_rate=44_100)
        assert compare_quality(wide, narrow, lossy_floor_bps=FLOOR).verdict is QualityVerdict.BETTER

    def test_bitrates_from_different_sources_are_not_compared(self) -> None:
        """They are not the same measurement, so the numbers do not relate.

        ADR-0015's rule, applied within a codec as well as across codecs.
        """
        measured = candidate("measured.mp3", bitrate_source="frame_header")
        declared = candidate("declared.mp3", bitrate=128_000, bitrate_source="container_header")
        result = compare_quality(measured, declared, lossy_floor_bps=FLOOR)
        assert result.verdict is QualityVerdict.INCOMPARABLE
        assert "not the same measurement" in result.reason

    def test_container_declared_bitrates_alone_are_not_compared(self) -> None:
        """Two AAC files whose only bitrate is the container's claim.

        For AAC that figure is usually right and for ALAC it is the decoded PCM
        rate, so the rule refuses the class rather than special-casing codecs.
        """
        first = candidate("a.m4a", codec="aac", container="mp4", bitrate_source="container_header")
        second = candidate(
            "b.m4a",
            codec="aac",
            container="mp4",
            bitrate=128_000,
            bitrate_source="container_header",
        )
        result = compare_quality(first, second, lossy_floor_bps=FLOOR)
        assert result.verdict is QualityVerdict.INCOMPARABLE
        assert "container header" in result.reason

    def test_a_missing_bitrate_is_not_a_zero(self) -> None:
        known = candidate("known.mp3")
        unknown = candidate("unknown.mp3", bitrate=None)
        assert (
            compare_quality(known, unknown, lossy_floor_bps=FLOOR).verdict
            is QualityVerdict.INCOMPARABLE
        )


class TestQualityAcrossCodecs:
    """ADR-0015 and ADR-0020, which is where most of the care went."""

    def test_aac_against_mp3_is_never_compared(self) -> None:
        """The example from the brief, stated as a test.

        "A 256 kbps AAC is not automatically worse than a 320 kbps MP3."
        """
        aac = candidate("x.m4a", codec="aac", container="mp4", bitrate=256_000)
        mp3 = candidate("y.mp3", codec="mp3", bitrate=320_000)
        result = compare_quality(aac, mp3, lossy_floor_bps=FLOOR)
        assert result.verdict is QualityVerdict.INCOMPARABLE
        assert "do not describe the same thing" in result.reason

    def test_lossless_beats_a_lossy_copy_below_the_floor(self) -> None:
        """The single configured exception, and it is configured."""
        lossless = flac("master.flac")
        lossy = candidate("rip.mp3", bitrate=96_000)
        assert (
            compare_quality(lossless, lossy, lossy_floor_bps=FLOOR).verdict is QualityVerdict.BETTER
        )
        assert (
            compare_quality(lossy, lossless, lossy_floor_bps=FLOOR).verdict is QualityVerdict.WORSE
        )

    def test_lossless_against_a_lossy_copy_at_the_floor_is_held_for_review(self) -> None:
        """ "A FLAC extension does not prove high-quality provenance."""
        lossless = flac("master.flac")
        lossy = candidate("good.mp3", bitrate=320_000)
        result = compare_quality(lossless, lossy, lossy_floor_bps=FLOOR)
        assert result.verdict is QualityVerdict.INCOMPARABLE
        assert "not proof of lossless provenance" in result.reason

    def test_the_floor_is_configurable_and_changes_the_answer(self) -> None:
        lossless = flac("master.flac")
        lossy = candidate("rip.mp3", bitrate=200_000)
        assert (
            compare_quality(lossless, lossy, lossy_floor_bps=192_000).verdict
            is QualityVerdict.INCOMPARABLE
        )
        assert (
            compare_quality(lossless, lossy, lossy_floor_bps=256_000).verdict
            is QualityVerdict.BETTER
        )

    def test_lossless_against_a_lossy_copy_with_no_usable_bitrate(self) -> None:
        lossless = flac("master.flac")
        lossy = candidate("mystery.m4a", codec="aac", bitrate_source="container_header")
        result = compare_quality(lossless, lossy, lossy_floor_bps=FLOOR)
        assert result.verdict is QualityVerdict.INCOMPARABLE
        assert "no comparably measured bitrate" in result.reason

    def test_flac_and_alac_at_the_same_parameters_are_equal(self) -> None:
        """Both store the audio without loss, so the container is irrelevant."""
        as_flac = flac("same.flac")
        as_alac = candidate(
            "same.m4a",
            codec="alac",
            container="mp4",
            lossless=True,
            bit_depth=16,
            bitrate=1_411_200,
            bitrate_source="container_header",
        )
        result = compare_quality(as_flac, as_alac, lossy_floor_bps=FLOOR)
        assert result.verdict is QualityVerdict.EQUAL
        assert "without loss" in result.reason

    def test_lossless_at_different_parameters_is_held_for_review(self) -> None:
        """A 24/96 file is not evidence of a better master.

        "An upconverted or re-encoded file can be lossless and poor." Deciding
        this on numbers would assert a provenance nothing here establishes.
        """
        hi_res = flac("hi-res.flac", bit_depth=24, sample_rate=96_000)
        cd = flac("cd.flac", bit_depth=16, sample_rate=44_100)
        result = compare_quality(hi_res, cd, lossy_floor_bps=FLOOR)
        assert result.verdict is QualityVerdict.INCOMPARABLE
        assert "not evidence of better provenance" in result.reason


class TestValidity:
    """An unplayable file is never the keeper."""

    def test_an_invalid_file_loses_to_a_valid_one(self) -> None:
        broken = candidate("broken.mp3", parse_status="malformed")
        fine = candidate("fine.mp3", bitrate=96_000)
        assert compare_quality(fine, broken, lossy_floor_bps=FLOOR).verdict is QualityVerdict.BETTER

    def test_a_file_with_no_detected_codec_is_invalid(self) -> None:
        unknown = candidate("unknown.mp3", codec=None)
        assert unknown.is_valid is False

    def test_two_invalid_files_are_incomparable(self) -> None:
        verdict = compare_quality(
            candidate("a.mp3", parse_status="malformed"),
            candidate("b.mp3", parse_status="unreadable"),
            lossy_floor_bps=FLOOR,
        ).verdict
        assert verdict is QualityVerdict.INCOMPARABLE


class TestTheRanking:
    """The whole ranking, in order, including when it declines."""

    def test_better_audio_beats_better_tags(self) -> None:
        """DUP-05's explicit requirement, and the most important test here."""
        good_audio = candidate("good-audio.mp3", bitrate=320_000, tags={})
        good_tags = candidate(
            "good-tags.mp3", bitrate=128_000, tags=FULL_TAGS, artwork=1, artwork_pixels=500_000
        )
        decision = recommend_keeper([good_audio, good_tags], lossy_floor_bps=FLOOR)
        assert decision.outcome is KeeperOutcome.RECOMMENDED
        assert decision.recommended_file_id == good_audio.file_id
        assert decision.reason_code == "best_audio_quality"

    def test_metadata_decides_when_quality_is_equal(self) -> None:
        bare = candidate("bare.mp3", tags={})
        tagged = candidate("tagged.mp3", tags=FULL_TAGS)
        decision = recommend_keeper([bare, tagged], lossy_floor_bps=FLOOR)
        assert decision.recommended_file_id == tagged.file_id
        assert decision.reason_code == "metadata_completeness"

    def test_artwork_decides_when_quality_and_metadata_are_equal(self) -> None:
        plain = candidate("plain.mp3", tags=FULL_TAGS)
        illustrated = candidate(
            "illustrated.mp3", tags=FULL_TAGS, artwork=1, artwork_pixels=250_000
        )
        decision = recommend_keeper([plain, illustrated], lossy_floor_bps=FLOOR)
        assert decision.recommended_file_id == illustrated.file_id
        assert decision.reason_code == "artwork_quality"

    def test_a_configured_path_preference_decides_next(self) -> None:
        organised = candidate("Albums/Artist/track.mp3", tags=FULL_TAGS)
        dumped = candidate("Inbox/2019-07/track.mp3", tags=FULL_TAGS)
        decision = recommend_keeper(
            [dumped, organised], lossy_floor_bps=FLOOR, path_preferences=["Albums"]
        )
        assert decision.recommended_file_id == organised.file_id
        assert decision.reason_code == "preferred_location"

    def test_the_shallower_path_wins_with_nothing_configured(self) -> None:
        shallow = candidate("Artist/track.mp3", tags=FULL_TAGS)
        deep = candidate("Imports/2019/July/Artist/track.mp3", tags=FULL_TAGS)
        decision = recommend_keeper([deep, shallow], lossy_floor_bps=FLOOR)
        assert decision.recommended_file_id == shallow.file_id

    def test_the_shorter_name_wins_over_a_copy_suffix(self) -> None:
        """Sorting on the path string alone picks the copy, because "(" < "."."""
        original = candidate("Album/01 - Track.mp3", tags=FULL_TAGS)
        copy = candidate("Album/01 - Track (copy).mp3", tags=FULL_TAGS)
        decision = recommend_keeper([copy, original], lossy_floor_bps=FLOOR)
        assert decision.recommended_file_id == original.file_id

    def test_the_tie_break_is_deterministic_and_says_so(self) -> None:
        first = candidate("a/x.mp3", tags=FULL_TAGS, sha256="a" * 64)
        second = candidate("b/x.mp3", tags=FULL_TAGS, sha256="b" * 64)
        one = recommend_keeper([first, second], lossy_floor_bps=FLOOR)
        other = recommend_keeper([second, first], lossy_floor_bps=FLOOR)
        assert one.recommended_file_id == other.recommended_file_id
        assert one.reason_code == "deterministic_tie_break"
        assert "stable" in one.explanation["summary"]

    def test_an_unresolvable_cross_codec_group_is_unresolved(self) -> None:
        decision = recommend_keeper(
            [
                flac("master.flac"),
                candidate("good.mp3", bitrate=320_000, tags=FULL_TAGS, artwork=1),
            ],
            lossy_floor_bps=FLOOR,
        )
        assert decision.outcome is KeeperOutcome.UNRESOLVED
        assert decision.recommended_file_id is None
        assert decision.reason_code == "quality_incomparable"
        assert decision.explanation["unresolved_pairs"]

    def test_an_unresolved_group_is_not_settled_by_tags(self) -> None:
        """The failure mode this exists to prevent.

        The lossy file is fully tagged and carries artwork. If the ranking fell
        through to metadata, it would win — and a lower-quality copy would have
        won for being better tagged, which DUP-05 forbids in as many words.
        """
        bare_lossless = flac("master.flac", tags={})
        rich_lossy = candidate(
            "good.mp3", bitrate=320_000, tags=FULL_TAGS, artwork=2, artwork_pixels=1_000_000
        )
        decision = recommend_keeper([bare_lossless, rich_lossy], lossy_floor_bps=FLOOR)
        assert decision.outcome is KeeperOutcome.UNRESOLVED

    def test_a_group_with_no_valid_file_recommends_nothing(self) -> None:
        decision = recommend_keeper(
            [
                candidate("a.mp3", parse_status="malformed"),
                candidate("b.mp3", parse_status="malformed"),
            ],
            lossy_floor_bps=FLOOR,
        )
        assert decision.outcome is KeeperOutcome.NO_VALID_FILE
        assert decision.recommended_file_id is None
        assert "nothing may be marked unwanted" in decision.explanation["summary"]

    def test_one_valid_file_among_broken_ones_is_the_keeper(self) -> None:
        good = candidate("good.mp3")
        decision = recommend_keeper(
            [candidate("broken.mp3", parse_status="malformed"), good], lossy_floor_bps=FLOOR
        )
        assert decision.recommended_file_id == good.file_id
        assert decision.reason_code == "only_valid_audio"

    def test_a_group_of_one_has_no_keeper_question(self) -> None:
        decision = recommend_keeper([candidate("alone.mp3")], lossy_floor_bps=FLOOR)
        assert decision.outcome is KeeperOutcome.UNRESOLVED
        assert decision.reason_code == "group_too_small"

    def test_three_files_pick_the_best_of_three(self) -> None:
        best = candidate("best.mp3", bitrate=320_000)
        middle = candidate("middle.mp3", bitrate=192_000)
        worst = candidate("worst.mp3", bitrate=96_000, tags=FULL_TAGS, artwork=1)
        decision = recommend_keeper([worst, middle, best], lossy_floor_bps=FLOOR)
        assert decision.recommended_file_id == best.file_id


class TestIdenticalAudioGroups:
    """Equality groups skip quality, because the question is already settled."""

    def test_two_aac_copies_with_the_same_payload_resolve(self) -> None:
        """The defect found by running the engine on real fixtures.

        Both files have the same payload hash, so their audio is identical by
        definition — and yet an AAC bitrate comes from the container header and
        is not comparable, so the quality step called them incomparable and the
        group came back unresolved. Inside an equality group there is nothing
        for quality to decide.
        """
        first = candidate(
            "album.m4a",
            codec="aac",
            container="mp4",
            bitrate_source="container_header",
            tags=FULL_TAGS,
        )
        second = candidate(
            "single.m4a", codec="aac", container="mp4", bitrate_source="container_header", tags={}
        )
        unresolved = recommend_keeper([first, second], lossy_floor_bps=FLOOR)
        assert unresolved.outcome is KeeperOutcome.UNRESOLVED

        resolved = recommend_keeper([first, second], lossy_floor_bps=FLOOR, audio_is_identical=True)
        assert resolved.outcome is KeeperOutcome.RECOMMENDED
        assert resolved.recommended_file_id == first.file_id
        assert resolved.reason_code == "metadata_completeness"

    def test_the_explanation_says_why_quality_was_not_consulted(self) -> None:
        decision = recommend_keeper(
            [candidate("a.mp3", tags=FULL_TAGS), candidate("b.mp3")],
            lossy_floor_bps=FLOOR,
            audio_is_identical=True,
        )
        assert "the same audio" in decision.explanation["quality"]

    def test_an_invalid_member_still_cannot_be_the_keeper(self) -> None:
        """Identical bytes do not make an unparseable file playable."""
        broken = candidate("broken.mp3", parse_status="malformed", tags=FULL_TAGS)
        fine = candidate("fine.mp3", tags={})
        decision = recommend_keeper([broken, fine], lossy_floor_bps=FLOOR, audio_is_identical=True)
        assert decision.recommended_file_id == fine.file_id


class TestMetadataScore:
    def test_identity_fields_count_for_more_than_genre(self) -> None:
        identity = candidate("a.mp3", tags={"artist": "A", "title": "T"})
        trimmings = candidate("b.mp3", tags={"genre": "G", "year": "1999"})
        assert metadata_score(identity) > metadata_score(trimmings)

    def test_whitespace_is_not_a_value(self) -> None:
        assert metadata_score(candidate("a.mp3", tags={"artist": "   "})) == 0

    def test_a_full_set_scores_everything(self) -> None:
        assert metadata_score(candidate("a.mp3", tags=FULL_TAGS)) == 12


class TestTheExplanation:
    """DUP-05's "show why", which is the difference between a tool and an oracle."""

    def test_every_recommendation_carries_its_reasoning(self) -> None:
        decision = recommend_keeper(
            [candidate("a.mp3", bitrate=320_000), candidate("b.mp3", bitrate=128_000)],
            lossy_floor_bps=FLOOR,
        )
        assert decision.explanation["summary"]
        assert decision.explanation["criterion"]
        assert decision.explanation["ranking"]

    def test_the_ranking_records_the_values_it_used(self) -> None:
        """So "why did it say that?" is answerable after a threshold change."""
        decision = recommend_keeper(
            [candidate("a.mp3", bitrate=320_000), candidate("b.mp3", bitrate=128_000)],
            lossy_floor_bps=FLOOR,
        )
        rows = decision.explanation["ranking"]
        assert {row["path"] for row in rows} == {"a.mp3", "b.mp3"}
        assert all("bitrate_source" in row for row in rows)
        assert all("metadata_score" in row for row in rows)

    def test_an_unresolved_group_names_the_tied_candidates(self) -> None:
        decision = recommend_keeper(
            [flac("master.flac"), candidate("good.mp3", bitrate=320_000)],
            lossy_floor_bps=FLOOR,
        )
        assert set(decision.explanation["tied"]) == {"master.flac", "good.mp3"}


def test_comparison_is_antisymmetric() -> None:
    """If A beats B then B loses to A, for every pairing in the matrix.

    A ranking built on an inconsistent comparison would produce different
    keepers depending on the order the members happened to arrive in.
    """
    population = [
        candidate("mp3-320.mp3", bitrate=320_000),
        candidate("mp3-128.mp3", bitrate=128_000),
        candidate("aac-256.m4a", codec="aac", container="mp4", bitrate=256_000),
        flac("cd.flac"),
        flac("hi-res.flac", bit_depth=24, sample_rate=96_000),
        candidate("broken.mp3", parse_status="malformed"),
    ]
    opposite = {
        QualityVerdict.BETTER: QualityVerdict.WORSE,
        QualityVerdict.WORSE: QualityVerdict.BETTER,
        QualityVerdict.EQUAL: QualityVerdict.EQUAL,
        QualityVerdict.INCOMPARABLE: QualityVerdict.INCOMPARABLE,
    }
    for first in population:
        for second in population:
            if first is second:
                continue
            forward = compare_quality(first, second, lossy_floor_bps=FLOOR).verdict
            backward = compare_quality(second, first, lossy_floor_bps=FLOOR).verdict
            assert backward is opposite[forward], (
                f"{first.relative_path} vs {second.relative_path}: "
                f"{forward.value} but reversed gives {backward.value}"
            )


def test_the_recommendation_does_not_depend_on_member_order() -> None:
    """Otherwise a rerun could change the keeper without the library changing."""
    members = [
        candidate("a.mp3", bitrate=192_000, tags=FULL_TAGS, sha256="1" * 64),
        candidate("b.mp3", bitrate=192_000, sha256="2" * 64),
        candidate("c.mp3", bitrate=192_000, artwork=1, sha256="3" * 64),
    ]
    expected = recommend_keeper(members, lossy_floor_bps=FLOOR).recommended_file_id
    for rotation in range(1, len(members)):
        rotated = members[rotation:] + members[:rotation]
        assert recommend_keeper(rotated, lossy_floor_bps=FLOOR).recommended_file_id == expected


@pytest.mark.parametrize("disqualifying", ["malformed", "unreadable", "unsupported_format"])
def test_no_parse_failure_can_be_recommended(disqualifying: str) -> None:
    good = candidate("good.mp3", bitrate=96_000, tags={})
    bad = candidate("bad.mp3", parse_status=disqualifying, bitrate=320_000, tags=FULL_TAGS)
    decision = recommend_keeper([bad, good], lossy_floor_bps=FLOOR)
    assert decision.recommended_file_id == good.file_id
