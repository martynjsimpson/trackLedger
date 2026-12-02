"""Text, filename and duration candidate generation.

The requirement is narrow and the risk is wide. DUP-02 asks for candidates from
normalised artist, title, version, filename and duration with indexed blocking,
and is explicit that "text alone is insufficient for automatic removal".

The failure these tests guard against is specific to a DJ's library: the naive
normalisation turns "Blue Monday (Extended Mix)" and "Blue Monday (Radio Edit)"
into strings that differ by one word in four, which a fuzzy ratio will call a
match. Both files are wanted and neither is a copy of the other. So version
tokens are extracted *before* the comparison and a disagreement is recorded
against the pair.
"""

from __future__ import annotations

import pytest

from trackledger.analysis.text import (
    VERSION_TOKENS,
    TextProfile,
    block_keys,
    compare,
    extract_version_tokens,
    normalise_for_matching,
    profile_for,
)


def profile(
    *,
    artist: str | None = "Royksopp",
    title: str | None = "Eple",
    album: str | None = None,
    path: str = "Music/track.mp3",
    duration: float | None = 240.0,
) -> TextProfile:
    return profile_for(
        artist=artist, title=title, album=album, relative_path=path, duration_seconds=duration
    )


class TestNormalisation:
    """Lossy on purpose, and stored alongside the original rather than instead."""

    def test_accents_fold(self) -> None:
        """ "Röyksopp" and "Royksopp" are one artist written two ways."""
        assert normalise_for_matching("Röyksopp") == normalise_for_matching("Royksopp")

    def test_case_folds(self) -> None:
        assert normalise_for_matching("ROYKSOPP") == normalise_for_matching("royksopp")

    def test_punctuation_and_separators_collapse(self) -> None:
        assert normalise_for_matching("Artist - Title") == normalise_for_matching("Artist_Title")
        assert normalise_for_matching("Don't Stop!") == "don t stop"

    def test_compatibility_forms_fold(self) -> None:
        """Full-width characters come from tags written on Japanese systems.

        Built from code points rather than written literally, because the
        linter correctly objects to a source file whose characters cannot be
        told apart by eye — which is the same reason this normalisation exists.
        """
        full_width = "".join(chr(ord(char) - ord("A") + 0xFF21) for char in "ARTIST")
        assert normalise_for_matching(full_width) == "artist"

    def test_empty_and_none_are_empty(self) -> None:
        assert normalise_for_matching(None) == ""
        assert normalise_for_matching("   ") == ""


class TestVersionTokens:
    """The distinction that protects a DJ's library."""

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("Nightfall (Extended Mix)", "extended"),
            ("Nightfall - Radio Edit", "radio"),
            ("Nightfall (Live at Wembley)", "live"),
            ("Nightfall (Instrumental)", "instrumental"),
            ("Nightfall (Someone's Remix)", "remix"),
            ("Nightfall [Acapella]", "acapella"),
            ("Nightfall (Dub Mix)", "dub"),
            ("Nightfall (Acoustic)", "acoustic"),
            ("Nightfall (Demo)", "demo"),
            ("Nightfall (Bootleg)", "bootleg"),
            ("Nightfall (Remastered)", "remaster"),
            ("Nightfall (Club Mix)", "club"),
            ("Nightfall (Karaoke Version)", "karaoke"),
        ],
    )
    def test_each_marker_is_found(self, title: str, expected: str) -> None:
        assert expected in extract_version_tokens(title)

    def test_brackets_are_not_required(self) -> None:
        """ "Blue Monday - Extended" and "Blue Monday (Extended Mix)" agree."""
        assert extract_version_tokens("Nightfall - Extended") == extract_version_tokens(
            "Nightfall (Extended Mix)"
        )

    def test_a_token_is_not_found_inside_another_word(self) -> None:
        """Matched on word boundaries, or "Delivery" would be a live recording."""
        assert "live" not in extract_version_tokens("Delivery Service")
        assert "dub" not in extract_version_tokens("Dubai Nights")
        assert "edit" not in extract_version_tokens("Editorial")

    def test_tokens_are_taken_from_the_filename_too(self) -> None:
        """A tag can be incomplete where the filename is not."""
        built = profile(title="Nightfall", path="Music/Nightfall (Extended Mix).mp3")
        assert "extended" in built.version_tokens

    def test_an_untitled_track_has_no_tokens(self) -> None:
        assert extract_version_tokens(None) == frozenset()

    def test_every_declared_token_has_patterns(self) -> None:
        """A token with no patterns can never be found, which would be silent."""
        for token, patterns in VERSION_TOKENS.items():
            assert patterns, token


class TestComparison:
    def test_identical_text_scores_one(self) -> None:
        assert compare(profile(), profile()).score == 1.0

    def test_a_reordered_credit_still_matches(self) -> None:
        """Two rippers name the same file "Artist - Title" and "Title - Artist"."""
        result = compare(
            profile(artist="Royksopp", title="Eple"),
            profile(artist="Eple", title="Royksopp"),
        )
        assert result.score == 1.0

    def test_a_featured_credit_moved_between_fields_still_matches(self) -> None:
        with_feature_in_title = profile(artist="Artist", title="Title feat. Someone")
        with_feature_in_artist = profile(artist="Artist feat. Someone", title="Title")
        assert compare(with_feature_in_title, with_feature_in_artist).score > 0.9

    def test_unrelated_text_scores_low(self) -> None:
        result = compare(
            profile(artist="Royksopp", title="Eple"),
            profile(artist="Portishead", title="Glory Box"),
        )
        assert result.score < 0.5

    def test_a_version_disagreement_is_recorded_as_a_contradiction(self) -> None:
        """The case that makes text matching dangerous on a DJ's library.

        These two score highly on text and are both wanted. The contradiction
        is what the review shows so the owner is not invited to delete one.
        """
        extended = profile(title="Nightfall (Extended Mix)")
        radio = profile(title="Nightfall (Radio Edit)")
        result = compare(extended, radio)
        assert result.score > 0.7, "they really are textually similar"
        assert result.has_contradiction
        # "Radio Edit" carries both markers, which is correct: the title really
        # does say both things, and over-pruning the token set would lose one.
        assert {"extended", "radio"} <= result.contradictions

    def test_matching_version_tokens_are_not_a_contradiction(self) -> None:
        result = compare(
            profile(title="Nightfall (Extended Mix)"),
            profile(title="Nightfall (Extended)"),
        )
        assert not result.has_contradiction

    def test_the_duration_difference_is_reported(self) -> None:
        result = compare(profile(duration=240.0), profile(duration=252.5))
        assert result.duration_delta == pytest.approx(12.5)

    def test_an_unknown_duration_is_not_a_zero_difference(self) -> None:
        assert compare(profile(duration=None), profile(duration=240.0)).duration_delta is None

    def test_a_matching_album_is_reported(self) -> None:
        result = compare(profile(album="Melody AM"), profile(album="melody am"))
        assert result.detail["album_match"] is True

    def test_the_limitation_travels_with_the_comparison(self) -> None:
        """So no caller can present text agreement as equivalence."""
        result = compare(profile(), profile())
        assert any(
            "candidate-generation evidence only" in line for line in result.detail["limitations"]
        )


class TestUntaggedFiles:
    """CAT-02 inventories them, so matching has to reach them."""

    def test_a_file_with_no_tags_still_has_text(self) -> None:
        built = profile(artist=None, title=None, path="Rips/Royksopp - Eple.mp3")
        assert built.has_text
        assert built.combined

    def test_an_untagged_file_matches_a_tagged_one_by_filename(self) -> None:
        """The stem usually *is* "artist - title", which is the whole point."""
        tagged = profile(artist="Royksopp", title="Eple")
        untagged = profile(artist=None, title=None, path="Rips/Royksopp - Eple.mp3")
        assert compare(tagged, untagged).score > 0.9

    def test_a_leading_track_number_is_stripped_from_the_stem(self) -> None:
        with_number = profile(artist=None, title=None, path="Album/03 - Eple.mp3")
        without = profile(artist=None, title=None, path="Album/Eple.mp3")
        assert set(block_keys(with_number)) & set(block_keys(without))

    def test_trailing_source_noise_is_stripped(self) -> None:
        noisy = profile(artist=None, title=None, path="Rips/Eple-128kbps.mp3")
        clean = profile(artist=None, title=None, path="Rips/Eple.mp3")
        assert set(block_keys(noisy)) & set(block_keys(clean))

    def test_a_file_with_nothing_at_all_has_no_keys(self) -> None:
        """A path of only an extension gives nothing to block on, honestly."""
        empty = profile(artist=None, title=None, path=".mp3")
        assert block_keys(empty) == []


class TestBlocking:
    """Candidates come from shared keys, which is what keeps this sub-quadratic."""

    def test_identical_metadata_shares_keys(self) -> None:
        assert set(block_keys(profile())) == set(block_keys(profile()))

    def test_the_same_title_across_a_duration_boundary_still_blocks(self) -> None:
        """Two rips of one track differ by a second of trailing silence.

        Bands are emitted twice, offset by half a band, so a pair either side
        of a boundary still meets.
        """
        just_under = profile(duration=239.9)
        just_over = profile(duration=240.1)
        assert set(block_keys(just_under)) & set(block_keys(just_over))

    def test_a_different_artist_spelling_still_blocks_on_title_and_duration(self) -> None:
        assert set(block_keys(profile(artist="Royksopp"))) & set(
            block_keys(profile(artist="Röyksopp feat. Someone"))
        )

    def test_unrelated_files_do_not_share_keys(self) -> None:
        """Otherwise every file is a candidate for every other."""
        assert not set(
            block_keys(profile(artist="Royksopp", title="Eple", path="a/eple.mp3"))
        ) & set(block_keys(profile(artist="Portishead", title="Glory Box", path="b/glory.mp3")))

    def test_keys_fit_the_index_column(self) -> None:
        """128 characters, and a title can be four hundred."""
        long_title = "A Very Long Title " * 40
        for key in block_keys(profile(title=long_title)):
            assert len(key) <= 128

    def test_a_long_title_is_hashed_rather_than_truncated(self) -> None:
        """Truncating would make every long title with the same opening collide."""
        first = profile(title="A Very Long Shared Opening " * 10 + "ending one")
        second = profile(title="A Very Long Shared Opening " * 10 + "ending two")
        assert set(block_keys(first)) != set(block_keys(second))

    def test_the_number_of_keys_per_file_is_bounded(self) -> None:
        """Index growth has to be linear in files with a small constant."""
        assert len(block_keys(profile())) <= 8
