"""What each format reader records, against real generated files.

These run against the committed fixtures in ``fixtures/music`` rather than
mocks, because every interesting fact here is a fact about Mutagen's behaviour
on actual bytes. Three of them were surprises found by probing, and each one
changed the implementation:

- **An ALAC file's reported bitrate is the decoded PCM rate.** 1,411,200 bps for
  a file storing roughly a tenth of that.
- **AAC reports a bit depth of 16, and it is meaningless.**
- **FLAC picture blocks report width, height and depth of 0** when the writer
  did not state them.

A reader that recorded any of those at face value would be producing numbers
that look like evidence and are not.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from trackledger.catalogue.formats import AudioCodec, BitrateSource, Container
from trackledger.catalogue.observer import observe_file
from trackledger.catalogue.readers import mp4
from trackledger.persistence.catalogue import ParseStatus

_MUSIC = Path(__file__).resolve().parents[2] / "fixtures" / "music"

FLAC_TAGGED = _MUSIC / "Synthetic Artist" / "Lossless Album" / "01 - Lossless Tone.flac"
FLAC_UNTAGGED = _MUSIC / "Synthetic Artist" / "Lossless Album" / "02 - High Resolution.flac"
FLAC_UPPERCASE = _MUSIC / "Synthetic Artist" / "Lossless Album" / "03 - Upper Case.FLAC"
M4A_AAC = _MUSIC / "Synthetic Artist" / "MP4 Album" / "01 - Lossy Tone.m4a"
M4A_ALAC = _MUSIC / "Synthetic Artist" / "MP4 Album" / "02 - Apple Lossless.m4a"
NOT_A_FLAC = _MUSIC / "Various" / "not-really-a-flac.flac"
TRUNCATED = _MUSIC / "Various" / "truncated.flac"
SHARED_FLAC = _MUSIC / "Various" / "shared-artwork.flac"
SHARED_MP3 = _MUSIC / "Various" / "shared-artwork.mp3"
PLAIN_MP3 = _MUSIC / "Synthetic Artist" / "Tone Album" / "01 - First Tone.mp3"


@pytest.fixture(autouse=True)
def _require_fixtures() -> None:
    missing = [p.name for p in (FLAC_TAGGED, M4A_AAC, M4A_ALAC) if not p.exists()]
    if missing:
        pytest.skip(f"audio fixtures absent: {missing}")


class TestFlac:
    """Vorbis comments, picture blocks and genuine lossless properties."""

    def test_container_codec_and_lossless(self) -> None:
        observation = observe_file(FLAC_TAGGED)
        assert observation.parse_status is ParseStatus.OK
        assert observation.container == Container.FLAC.value
        assert observation.audio_codec == AudioCodec.FLAC.value
        assert observation.lossless is True

    def test_bit_depth_is_recorded_for_lossless(self) -> None:
        assert observe_file(FLAC_TAGGED).bit_depth == 16
        assert observe_file(FLAC_UNTAGGED).bit_depth == 24

    def test_bitrate_carries_its_source(self) -> None:
        """Mutagen derives FLAC's bitrate from real compressed frame sizes, so
        it describes what is stored — but it still must not be compared with an
        MP3's, which is why the source travels with it."""
        observation = observe_file(FLAC_TAGGED)
        assert observation.bitrate_bps is not None
        assert observation.bitrate_source == BitrateSource.FRAME_SIZES.value

    def test_repeated_fields_are_both_kept(self) -> None:
        """Two ARTIST fields means two artists. The searchable column joins
        them; `raw_frames` keeps them as two separate entries."""
        observation = observe_file(FLAC_TAGGED)
        assert observation.tags["artist"] == "Synthetic Artist; Guest Collaborator"
        artists = [e for e in observation.raw_frames if e.get("id") == "ARTIST"]
        assert len(artists) == 2
        assert [e["value"] for e in artists] == ["Synthetic Artist", "Guest Collaborator"]

    def test_custom_fields_survive(self) -> None:
        """A DJ's library is full of fields no standard defines."""
        observation = observe_file(FLAC_TAGGED)
        custom = [e for e in observation.raw_frames if e.get("id") == "REKORDBOX_CUE"]
        assert custom and custom[0]["value"] == "0.000;hot;red"

    def test_original_field_case_is_preserved(self) -> None:
        """Mutagen's dict view lowercases keys. The raw record must not."""
        observation = observe_file(FLAC_TAGGED)
        keys = {e.get("id") for e in observation.raw_frames}
        assert "ARTIST" in keys
        assert "artist" not in keys

    def test_picture_blocks_with_their_types(self) -> None:
        observation = observe_file(FLAC_TAGGED)
        assert [a.picture_type for a in observation.artwork] == [3, 4]
        assert [a.source for a in observation.artwork] == ["flac-picture", "flac-picture"]
        assert [a.description for a in observation.artwork] == ["front cover", "back cover"]

    def test_undeclared_picture_dimensions_are_not_recorded_as_zero(self) -> None:
        """Mutagen reports 0 for a dimension the writer omitted. Zero would be
        a size; absent is the truth."""
        observation = observe_file(FLAC_TAGGED)
        pictures = [e for e in observation.raw_frames if e.get("kind") == "picture"]
        assert pictures
        for entry in pictures:
            assert entry["declared_width"] is None or entry["declared_width"] > 0

    def test_an_untagged_file_is_not_an_error(self) -> None:
        observation = observe_file(FLAC_UNTAGGED)
        assert observation.parse_status is ParseStatus.OK
        assert observation.duration_seconds is not None

    def test_the_vendor_string_is_kept_as_evidence(self) -> None:
        observation = observe_file(FLAC_UNTAGGED)
        assert any(e.get("kind") == "vendor" for e in observation.raw_frames)

    def test_an_uppercase_extension_is_read(self) -> None:
        observation = observe_file(FLAC_UPPERCASE)
        assert observation.parse_status is ParseStatus.OK
        assert observation.container == Container.FLAC.value

    def test_tag_version_names_the_native_vocabulary(self) -> None:
        assert observe_file(FLAC_TAGGED).tag_versions == ["Vorbis Comment"]


class TestM4a:
    """The container that holds two codecs, which is the point of supporting it."""

    def test_aac_is_lossy(self) -> None:
        observation = observe_file(M4A_AAC)
        assert observation.parse_status is ParseStatus.OK
        assert observation.container == Container.MP4.value
        assert observation.audio_codec == AudioCodec.AAC.value
        assert observation.lossless is False
        assert observation.codec == "aac-lc"

    def test_alac_is_lossless(self) -> None:
        observation = observe_file(M4A_ALAC)
        assert observation.audio_codec == AudioCodec.ALAC.value
        assert observation.lossless is True
        assert observation.container == Container.MP4.value

    def test_the_same_extension_yields_opposite_codecs(self) -> None:
        """The whole reason M4A gets a native reader rather than a format guess."""
        assert M4A_AAC.suffix == M4A_ALAC.suffix
        assert observe_file(M4A_AAC).audio_codec != observe_file(M4A_ALAC).audio_codec

    def test_aac_bit_depth_is_withheld(self) -> None:
        """Mutagen reports 16. A lossy transform codec has no sample precision,
        so recording it would invent a property the format does not have."""
        assert observe_file(M4A_AAC).bit_depth is None

    def test_alac_bit_depth_is_recorded(self) -> None:
        assert observe_file(M4A_ALAC).bit_depth == 16

    def test_alac_bitrate_is_marked_as_container_declared(self) -> None:
        """It is the decoded PCM rate: 1,411,200 bps for a file storing far
        less. The number is kept, and so is the means of reading it correctly."""
        observation = observe_file(M4A_ALAC)
        assert observation.bitrate_source == BitrateSource.CONTAINER_HEADER.value
        # Sanity: the declared rate really is wildly above what is stored.
        stored_bitrate = M4A_ALAC.stat().st_size * 8 / (observation.duration_seconds or 1)
        assert observation.bitrate_bps is not None
        assert observation.bitrate_bps > stored_bitrate * 4

    def test_standard_atoms_map_to_columns(self) -> None:
        tags = observe_file(M4A_AAC).tags
        assert tags["title"] == "Lossy Tone"
        assert tags["artist"] == "Synthetic Artist; Guest Collaborator"
        assert tags["album"] == "MP4 Album"
        assert tags["album_artist"] == "Synthetic Artist"

    def test_track_tuples_are_rendered_as_numbers(self) -> None:
        """`trkn` holds (1, 2). Coercing it through str() would record "[(1, 2)]"."""
        tags = observe_file(M4A_AAC).tags
        assert tags["track_number"] == "1/2"
        assert tags["disc_number"] == "1/1"

    def test_freeform_atoms_are_decoded_and_namespaced(self) -> None:
        observation = observe_file(M4A_AAC)
        assert observation.tags["musical_key"] == "8A"
        freeform = [e for e in observation.raw_frames if e.get("kind") == "freeform"]
        assert freeform
        assert freeform[0]["namespace"] == "com.apple.iTunes"

    def test_covers_claim_no_picture_type(self) -> None:
        """An MP4 cover atom carries bytes and a format hint, nothing more.
        Recording 3 would assert a front cover the file never claimed."""
        observation = observe_file(M4A_AAC)
        assert len(observation.artwork) == 2
        assert all(a.picture_type is None for a in observation.artwork)
        assert all(a.description is None for a in observation.artwork)
        assert all(a.source == "mp4-covr" for a in observation.artwork)

    def test_cover_mime_types_are_distinguished(self) -> None:
        mimes = {a.mime_type for a in observe_file(M4A_AAC).artwork}
        assert mimes == {"image/png", "image/jpeg"}

    @pytest.mark.parametrize(
        ("codec", "expected"),
        [
            ("mp4a.40.2", AudioCodec.AAC),
            ("mp4a.40.5", AudioCodec.AAC),
            ("alac", AudioCodec.ALAC),
            ("drms", None),
            ("drmi", None),
            ("ac-3", None),
            ("mp4v", None),
            ("", None),
        ],
    )
    def test_codec_families_including_the_refusals(
        self, codec: str, expected: AudioCodec | None
    ) -> None:
        """DRM and non-audio codecs are refused by name rather than falling
        through as something half-understood. Tested directly because a
        DRM-protected file cannot be synthesised."""
        assert mp4._codec_family(codec) == expected


class TestMisleadingExtensions:
    """A supported extension is not a successful parse."""

    def test_a_wav_named_flac_is_malformed(self) -> None:
        observation = observe_file(NOT_A_FLAC)
        assert observation.parse_status is ParseStatus.MALFORMED
        assert observation.parse_error is not None

    def test_a_malformed_file_claims_no_container(self) -> None:
        """Nothing was identified, so nothing is asserted. The extension said
        FLAC; the extension is a claim, not evidence."""
        observation = observe_file(NOT_A_FLAC)
        assert observation.container is None
        assert observation.audio_codec is None
        assert observation.lossless is None
        assert observation.bitrate_bps is None

    def test_a_truncated_file_is_malformed_not_empty(self) -> None:
        observation = observe_file(TRUNCATED)
        assert observation.parse_status is ParseStatus.MALFORMED

    def test_a_malformed_file_still_has_its_hash(self) -> None:
        """CAT-02: explicit errors rather than silent omissions. The file is
        still catalogued, with evidence of what it is."""
        observation = observe_file(TRUNCATED)
        assert len(observation.sha256) == 64
        assert observation.size_bytes > 0

    def test_an_unsupported_extension_is_distinguished_from_malformed(self) -> None:
        observation = observe_file(_MUSIC / "tone-440hz.wav")
        assert observation.parse_status is ParseStatus.UNSUPPORTED_FORMAT
        # Not an error: nobody tried to read it.
        assert observation.parse_error is None


class TestCrossFormat:
    """Facts that only hold across readers."""

    def test_identical_artwork_hashes_to_one_asset_key(self) -> None:
        """The same cover in an MP3 and a FLAC. The asset store is
        content-addressed, so this is what makes one row serve both."""
        flac = observe_file(SHARED_FLAC)
        mp3 = observe_file(SHARED_MP3)
        assert len(flac.artwork) == 1
        assert len(mp3.artwork) == 1
        assert flac.artwork[0].sha256 == mp3.artwork[0].sha256
        # Different native structures, same bytes.
        assert flac.artwork[0].source != mp3.artwork[0].source

    def test_every_reader_records_a_version(self) -> None:
        for path in (FLAC_TAGGED, M4A_AAC, PLAIN_MP3):
            assert observe_file(path).observer_version

    def test_mp3_observations_still_carry_the_release_0_2_version(self) -> None:
        """If this changes, every MP3 in the library is re-read on upgrade."""
        assert observe_file(PLAIN_MP3).observer_version == "0.2.0"

    def test_mp3_reading_is_unchanged_by_the_refactor(self) -> None:
        """The MP3 logic moved module without changing behaviour, which is what
        holding its reader version at 0.2.0 asserts."""
        observation = observe_file(PLAIN_MP3)
        assert observation.parse_status is ParseStatus.OK
        assert observation.container == Container.MP3.value
        assert observation.lossless is False
        assert observation.bit_depth is None
        assert observation.bitrate_source == BitrateSource.FRAME_HEADER.value
        assert observation.tag_versions and observation.tag_versions[0].startswith("ID3v")
