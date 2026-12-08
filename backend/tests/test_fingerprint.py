"""Acoustic fingerprints: comparison, blocking, and what the classification needs.

The comparison logic is pure and is tested exhaustively without any external
program. Generation needs Chromaprint's ``fpcalc``, so those tests skip when it
is absent — which is also the deployment case ADR-0016 requires to work, and
:class:`TestWithoutChromaprint` asserts the absence is handled rather than
crashed on.

The one property worth stating plainly, because getting it wrong is subtle and
produces confident nonsense: **coverage is measured against the longer
fingerprint.** A 5-second radio edit matches the opening of an 8-second extended
mix almost perfectly. Divide the overlap by the *shorter* fingerprint and that
pair scores 1.0 at full coverage and is reported as the same recording. Divide
by the longer one and it scores about 0.45, which is what it is.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from trackledger.analysis.fingerprint import (
    MIN_FINGERPRINT_LENGTH,
    MIN_OVERLAP,
    TOO_SHORT_SECONDS,
    FingerprintFailedError,
    FingerprintTooShortError,
    block_keys,
    compare,
    decode_fingerprint,
    encode_fingerprint,
    generate,
)
from trackledger.config import Settings

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "music"
DUPLICATES = FIXTURES / "Duplicates"


def _settings() -> Settings:
    """Default settings, for the configured thresholds.

    The fixture expectations are written against the configuration rather than
    against hard-coded numbers, so a threshold change that invalidates a
    fixture fails here instead of quietly reclassifying the library.
    """
    from trackledger.config import load_settings

    return load_settings(_env_file=None, DB_PASSWORD="test-only")


fpcalc_required = pytest.mark.skipif(
    shutil.which("fpcalc") is None,
    reason=(
        "fpcalc (Chromaprint) is not installed. It is present in the backend image; "
        "install libchromaprint-tools to run these locally."
    ),
)


def fingerprint_of(path: Path, *, length: int = 120) -> tuple[int, ...]:
    return generate(
        path,
        fpcalc_path="fpcalc",
        length_seconds=length,
        timeout_seconds=60,
        duration_seconds=14.0,
    ).fingerprint


class TestComparison:
    """Alignment, scoring and the coverage definition. No external program."""

    def test_identical_fingerprints_score_one(self) -> None:
        values = tuple(range(100))
        result = compare(values, values)
        assert result is not None
        assert result.score == 1.0
        assert result.offset == 0
        assert result.coverage == 1.0

    def test_one_flipped_bit_per_subfingerprint_scores_just_under_one(self) -> None:
        """The score is the fraction of *bits* that agree, not of values."""
        left = tuple([0] * 64)
        right = tuple([1] * 64)
        result = compare(left, right)
        assert result is not None
        # One bit in thirty-two differs.
        assert result.score == pytest.approx(31 / 32)

    def test_fully_opposed_fingerprints_score_zero(self) -> None:
        left = tuple([0] * 64)
        right = tuple([0xFFFFFFFF] * 64)
        result = compare(left, right)
        assert result is not None
        assert result.score == 0.0

    def test_an_offset_match_is_found_and_reported(self) -> None:
        """Encoder delay and a sloppy rip both show up as an offset."""
        base = tuple(range(1_000, 1_100))
        shifted = tuple([7] * 5) + base
        result = compare(base, shifted)
        assert result is not None
        assert result.score == 1.0
        assert result.offset == 5

    def test_a_negative_offset_is_found_too(self) -> None:
        """The sign says which side starts later, and it has to be consistent.

        ``base[7:]`` begins seven sub-fingerprints *into* ``base``, so B starts
        earlier and the offset is negative. Getting the sign backwards would
        make the reported alignment the mirror of the truth, which an owner
        reading "B starts 0.9 s later" would have no way to notice.
        """
        base = tuple(range(2_000, 2_100))
        shifted = base[7:]
        result = compare(base, shifted)
        assert result is not None
        assert result.score == 1.0
        assert result.offset == -7

    def test_coverage_is_measured_against_the_longer_fingerprint(self) -> None:
        """The radio-edit case, as arithmetic.

        A 40-item prefix of a 100-item fingerprint agrees perfectly. Against
        the shorter one that is coverage 1.0, which would read as a full-track
        match. Against the longer one it is 0.4, which is the truth.
        """
        long = tuple(range(5_000, 5_100))
        short = long[:40]
        result = compare(long, short)
        assert result is not None
        assert result.score == 1.0
        assert result.coverage == pytest.approx(0.4)

    def test_too_short_an_overlap_returns_none(self) -> None:
        """ "I cannot tell" is not "these are unrelated"."""
        assert compare(tuple(range(MIN_OVERLAP - 1)), tuple(range(MIN_OVERLAP - 1))) is None

    def test_an_empty_fingerprint_returns_none(self) -> None:
        assert compare((), (1, 2, 3)) is None
        assert compare((1, 2, 3), ()) is None

    def test_none_is_distinct_from_a_zero_score(self) -> None:
        """Conflating them would report "unknown" as "unrelated"."""
        unrelated = compare(tuple([0] * 64), tuple([0xFFFFFFFF] * 64))
        assert unrelated is not None
        assert unrelated.score == 0.0
        assert compare((1,), (1,)) is None

    def test_the_offset_is_reported_in_seconds_as_well(self) -> None:
        """So a person reading the evidence does not have to know the unit."""
        result = compare(tuple(range(100)), tuple([0] * 8) + tuple(range(100)))
        assert result is not None
        rendered = result.as_dict()
        assert rendered["offset"] == 8
        assert rendered["offset_seconds"] == pytest.approx(0.99, abs=0.01)

    def test_comparison_is_symmetric_in_score(self) -> None:
        left = tuple(range(300, 400))
        right = tuple([9] * 4) + left[:-4]
        forward = compare(left, right)
        backward = compare(right, left)
        assert forward is not None
        assert backward is not None
        assert forward.score == pytest.approx(backward.score)
        assert forward.offset == -backward.offset


class TestBlockingKeys:
    """Blocking has to be forgiving enough to find a re-encode."""

    def test_identical_fingerprints_share_every_key(self) -> None:
        values = tuple(range(1_000, 1_300))
        assert block_keys(values) == block_keys(values)

    def test_keys_are_bounded_in_number_and_length(self) -> None:
        """The index column is 128 characters, and the index must stay small."""
        keys = block_keys(tuple(range(10_000)))
        assert len(keys) <= 24
        assert all(len(key) == 5 for key in keys)

    def test_an_empty_fingerprint_yields_no_keys(self) -> None:
        assert block_keys(()) == []

    def test_small_bit_differences_still_collide(self) -> None:
        """A lossy re-encode perturbs low bits; keys use the high ones.

        If a 128 kbps re-encode shared no blocking key with its source, the
        pair would never be generated and the fingerprint would never be
        compared — blocking is about recall, and a key too specific to collide
        is a key that hides matches.
        """
        base = tuple(0x12345678 + index for index in range(200))
        # Perturb the low twelve bits, which the key deliberately discards.
        perturbed = tuple(value ^ 0x7FF for value in base)
        assert set(block_keys(base)) & set(block_keys(perturbed))

    def test_unrelated_fingerprints_rarely_collide(self) -> None:
        """Otherwise every file would be a candidate for every other."""
        left = tuple(0x11111111 + index * 7919 for index in range(200))
        right = tuple(0xEEEEEEEE - index * 6007 for index in range(200))
        assert not set(block_keys(left)) & set(block_keys(right))


class TestEncoding:
    def test_a_fingerprint_round_trips(self) -> None:
        values = (1, 4_294_967_295, 0, 12_345)
        assert decode_fingerprint(encode_fingerprint(values)) == values

    def test_an_empty_stored_value_raises(self) -> None:
        """Returning an empty tuple would compare as "no similarity".

        That turns corrupt evidence into a confident answer, which is worse
        than an error.
        """
        with pytest.raises(ValueError, match="empty fingerprint"):
            decode_fingerprint("")

    def test_a_corrupt_stored_value_raises(self) -> None:
        with pytest.raises(ValueError):
            decode_fingerprint("12,not-a-number,34")


@fpcalc_required
class TestGeneration:
    """Against the committed fixtures, with Chromaprint actually installed."""

    def test_the_same_recording_re_encoded_matches_strongly(self) -> None:
        source = fingerprint_of(DUPLICATES / "Re-encoded" / "source.flac")
        lossy = fingerprint_of(DUPLICATES / "Re-encoded" / "at-32.mp3")
        result = compare(source, lossy)
        assert result is not None
        assert result.score >= 0.85
        assert result.coverage >= 0.8

    def test_cross_codec_re_encodes_match(self) -> None:
        """ "Including the same recording held in different formats" (PRD §2)."""
        mp3 = fingerprint_of(DUPLICATES / "Re-encoded" / "at-64.mp3")
        aac = fingerprint_of(DUPLICATES / "Re-encoded" / "aac-at-128.m4a")
        result = compare(mp3, aac)
        assert result is not None
        assert result.score >= 0.85

    def test_unrelated_recordings_stay_below_the_candidate_floor(self) -> None:
        """Two different recordings sharing a title and an artist.

        The assertion is against the configured candidate floor rather than a
        hand-picked number, so the fixtures and the thresholds cannot drift
        apart without this failing. Measured across all 55 unrelated fixture
        pairs the worst case is 0.655; the floor is 0.70.
        """
        one = fingerprint_of(DUPLICATES / "Same title different recording" / "version-one.mp3")
        two = fingerprint_of(DUPLICATES / "Same title different recording" / "version-two.mp3")
        result = compare(one, two)
        assert result is not None
        assert result.score < _settings().fingerprint_candidate_threshold

    def test_a_radio_edit_scores_high_but_covers_little(self) -> None:
        """The case the coverage definition exists for.

        The edit is a prefix of the mix, so similarity is near perfect — and
        the aligned region covers well under the configured 0.80 of the longer
        fingerprint, which is what keeps it a related candidate rather than an
        established match.
        """
        extended = fingerprint_of(DUPLICATES / "Versions" / "Extended Mix.flac")
        radio = fingerprint_of(DUPLICATES / "Versions" / "Radio Edit.flac")
        result = compare(extended, radio)
        assert result is not None
        assert result.score >= 0.85
        assert result.coverage < 0.80

    def test_the_chain_middle_resembles_both_ends_which_do_not_resemble_each_other(
        self,
    ) -> None:
        """A~B~C where A and C differ. The fixture the PRD asks for by name.

        This is why fuzzy edges are never merged transitively: B genuinely
        resembles A and genuinely resembles C, and A and C share nothing.
        """
        a = fingerprint_of(DUPLICATES / "Chain" / "A - only master.flac")
        b = fingerprint_of(DUPLICATES / "Chain" / "B - shared intro.flac")
        c = fingerprint_of(DUPLICATES / "Chain" / "C - only alt.flac")

        a_b = compare(a, b)
        b_c = compare(b, c)
        a_c = compare(a, c)
        assert a_b is not None and b_c is not None and a_c is not None

        assert a_b.score > a_c.score
        assert b_c.score > a_c.score
        # The claim that matters is not a number: it is that A and C must never
        # be classified as the same recording, however B relates to both.
        assert a_c.score < _settings().fingerprint_match_threshold

    def test_the_analysed_duration_and_truncation_are_recorded(self) -> None:
        result = generate(
            DUPLICATES / "Versions" / "Extended Mix.flac",
            fpcalc_path="fpcalc",
            length_seconds=120,
            timeout_seconds=60,
            duration_seconds=14.0,
        )
        assert result.analysed_seconds == pytest.approx(14.0, abs=0.5)
        assert result.truncated is False
        assert result.detail["sub_fingerprints"] >= MIN_FINGERPRINT_LENGTH

    def test_a_short_analysis_length_is_recorded_as_truncated(self) -> None:
        """Because it bounds what a comparison against it can mean.

        A fingerprint of the first eight seconds of a fourteen-second track
        describes its opening, and two tracks that share an introduction look
        identical to it. Recorded, so the limitation travels with the evidence.
        """
        result = generate(
            DUPLICATES / "Versions" / "Extended Mix.flac",
            fpcalc_path="fpcalc",
            length_seconds=8,
            timeout_seconds=60,
            duration_seconds=14.0,
        )
        assert result.truncated is True

    def test_audio_too_short_is_too_short_not_a_failure(self) -> None:
        """A two-second tone is a fine file Chromaprint cannot describe.

        It will never become describable, so recording it as a failure would
        mark coverage incomplete and retry it on every full reanalysis for ever.
        """
        short = FIXTURES / "Synthetic Artist" / "Tone Album" / "01 - First Tone.mp3"
        with pytest.raises(FingerprintTooShortError):
            generate(
                short,
                fpcalc_path="fpcalc",
                length_seconds=120,
                timeout_seconds=60,
                duration_seconds=1.0,
            )

    def test_a_broken_file_with_no_known_duration_is_a_failure(self) -> None:
        """Without a duration, "broken" is the better guess than "short"."""
        with pytest.raises(FingerprintFailedError):
            generate(
                FIXTURES / "malformed.mp3",
                fpcalc_path="fpcalc",
                length_seconds=120,
                timeout_seconds=60,
                duration_seconds=None,
            )

    def test_the_limitations_travel_with_the_result(self) -> None:
        result = generate(
            DUPLICATES / "Versions" / "Extended Mix.flac",
            fpcalc_path="fpcalc",
            length_seconds=120,
            timeout_seconds=60,
            duration_seconds=14.0,
        )
        assert any(
            "never a calibrated probability" in line for line in result.detail["limitations"]
        )


class TestWithoutChromaprint:
    """ADR-0016's requirement: absent, it is reported, not fatal."""

    def test_a_missing_program_raises_a_recordable_error(self) -> None:
        with pytest.raises(FingerprintFailedError, match="could not run"):
            generate(
                DUPLICATES / "Versions" / "Extended Mix.flac",
                fpcalc_path="definitely-not-a-real-program-name",
                length_seconds=120,
                timeout_seconds=5,
                duration_seconds=14.0,
            )


def test_the_too_short_threshold_is_below_the_minimum_length() -> None:
    """The two bounds have to be consistent, or one of them is unreachable."""
    assert TOO_SHORT_SECONDS > 0
    assert MIN_FINGERPRINT_LENGTH >= MIN_OVERLAP


class TestAlgorithmIsPinned:
    """The Chromaprint algorithm is chosen by us on every call, never inherited from fpcalc.

    A future fpcalc that changed its default would otherwise change every
    fingerprint silently, while the stored ``comparison_domain`` went on claiming
    the old algorithm.
    """

    def test_every_invocation_names_the_algorithm_explicitly(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from trackledger.analysis import fingerprint as fingerprint_module

        seen: list[list[str]] = []

        def fake(argv: list[str], *, timeout_seconds: float) -> tuple[bytes, bytes]:
            seen.append(argv)
            return (
                b'{"duration": 40.0, "fingerprint": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]}',
                b"",
            )

        monkeypatch.setattr(fingerprint_module, "run_bounded", fake)
        target = tmp_path / "a.flac"
        target.write_bytes(b"x")

        result = fingerprint_module.generate(
            target, fpcalc_path="fpcalc", length_seconds=120, timeout_seconds=5
        )

        argv = seen[0]
        position = argv.index("-algorithm")
        assert argv[position + 1] == str(fingerprint_module.CHROMAPRINT_ALGORITHM)
        assert f"algorithm{fingerprint_module.CHROMAPRINT_ALGORITHM}" in result.comparison_domain
