"""The observer, and the reader paths no committed fixture reaches.

``observe_file`` was verified by running it against real tagged, untagged and
malformed MP3s and never unit tested, so its own branches (a file that changes
while it is read, a size that moved since traversal, an extension nobody reads)
had never been exercised in isolation.

The second half covers reader paths the committed fixtures cannot carry, each
generated at test time from a fixture that is already committed rather than
adding binary files to the repository:

* a FLAC whose artwork is a base64 ``METADATA_BLOCK_PICTURE`` *comment*, which some
  taggers write instead of a real PICTURE block;
* artwork over the size limit in FLAC and in M4A, not just MP3;
* an upper-case ``.M4A`` extension.

A 24-bit ALAC fixture was considered and not added: the reader copies mutagen's
``bits_per_sample`` for every lossless codec without branching on its value, so a
second depth would test mutagen, not this code.
"""

# mypy: disable-error-code="no-untyped-call"
# mutagen ships no type information; every call into it from this file is untyped.
from __future__ import annotations

import base64
import shutil
from pathlib import Path

import pytest
from mutagen.flac import FLAC, Picture
from mutagen.mp4 import MP4, MP4Cover

from trackledger.catalogue import observer as observer_module
from trackledger.catalogue.formats import AudioCodec, Container
from trackledger.catalogue.observer import (
    FileChangedDuringReadError,
    normalise_text,
    observe_file,
)
from trackledger.catalogue.readers import base
from trackledger.persistence.catalogue import ParseStatus

_MUSIC = Path(__file__).resolve().parents[2] / "fixtures" / "music"
FLAC_TAGGED = _MUSIC / "Synthetic Artist" / "Lossless Album" / "01 - Lossless Tone.flac"
FLAC_UNTAGGED = _MUSIC / "Synthetic Artist" / "Lossless Album" / "02 - High Resolution.flac"
M4A_AAC = _MUSIC / "Synthetic Artist" / "MP4 Album" / "01 - Lossy Tone.m4a"
PLAIN_MP3 = _MUSIC / "Synthetic Artist" / "Tone Album" / "01 - First Tone.mp3"
NOT_A_FLAC = _MUSIC / "Various" / "not-really-a-flac.flac"
NOTES = _MUSIC / "notes.txt"

# A 1x1 PNG, enough to be a plausible cover.
_PIXEL = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


@pytest.fixture(autouse=True)
def _require_fixtures() -> None:
    missing = [p.name for p in (FLAC_UNTAGGED, M4A_AAC, PLAIN_MP3) if not p.exists()]
    if missing:
        pytest.skip(f"audio fixtures absent: {missing}")


def _copy(source: Path, tmp_path: Path, name: str | None = None) -> Path:
    target = tmp_path / (name or source.name)
    shutil.copy(source, target)
    return target


# ---------------------------------------------------------------------------
# observe_file
# ---------------------------------------------------------------------------


class TestObserveFile:
    def test_records_the_hash_and_size_of_what_it_read(self, tmp_path: Path) -> None:
        import hashlib

        path = _copy(PLAIN_MP3, tmp_path)
        observation = observe_file(path)
        assert observation.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
        assert observation.size_bytes == path.stat().st_size
        assert observation.mtime_ns == path.stat().st_mtime_ns
        assert observation.parse_status is ParseStatus.OK

    def test_a_file_that_changes_while_being_read_is_discarded(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Hashing a moving target yields an observation that was never true."""
        path = _copy(PLAIN_MP3, tmp_path)
        real_hash = observer_module._hash_file

        def hash_then_append(target: Path) -> tuple[str, int]:
            result = real_hash(target)
            with target.open("ab") as handle:
                handle.write(b"appended by another program")
            return result

        monkeypatch.setattr(observer_module, "_hash_file", hash_then_append)
        with pytest.raises(FileChangedDuringReadError, match="changed while being read"):
            observe_file(path)

    def test_a_size_that_moved_since_traversal_is_discarded(self, tmp_path: Path) -> None:
        path = _copy(PLAIN_MP3, tmp_path)
        with pytest.raises(FileChangedDuringReadError, match="size changed since traversal"):
            observe_file(path, expected_size=path.stat().st_size + 1)

    def test_a_modification_time_that_moved_since_traversal_is_discarded(
        self, tmp_path: Path
    ) -> None:
        path = _copy(PLAIN_MP3, tmp_path)
        with pytest.raises(FileChangedDuringReadError, match="mtime changed since traversal"):
            observe_file(path, expected_mtime_ns=path.stat().st_mtime_ns - 1)

    def test_matching_expectations_are_accepted(self, tmp_path: Path) -> None:
        path = _copy(PLAIN_MP3, tmp_path)
        stat = path.stat()
        observation = observe_file(
            path, expected_size=stat.st_size, expected_mtime_ns=stat.st_mtime_ns
        )
        assert observation.parse_status is ParseStatus.OK

    def test_an_unreadable_file_raises_rather_than_returning_a_guess(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            observe_file(tmp_path / "gone.mp3")

    @pytest.mark.skipif(not NOTES.exists(), reason="notes.txt fixture absent")
    def test_an_extension_nobody_reads_is_unsupported_but_still_hashed(
        self, tmp_path: Path
    ) -> None:
        path = _copy(NOTES, tmp_path)
        observation = observe_file(path)
        assert observation.parse_status is ParseStatus.UNSUPPORTED_FORMAT
        assert observation.sha256
        assert observation.container is None

    def test_bytes_that_are_not_what_the_extension_says_are_malformed_not_fatal(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "pretend.mp3"
        path.write_bytes(b"this is not an mp3 " * 50)
        observation = observe_file(path)
        assert observation.parse_status is ParseStatus.MALFORMED
        assert observation.parse_error
        assert observation.sha256

    def test_artwork_can_be_skipped(self, tmp_path: Path) -> None:
        path = _copy(FLAC_TAGGED if FLAC_TAGGED.exists() else FLAC_UNTAGGED, tmp_path)
        assert observe_file(path, read_artwork=False).artwork == []


class TestNormaliseText:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (None, None),
            ("", None),
            ("   \t\n ", None),
            ("  The   Same  Song ", "the same song"),
            ("STRASSE", "strasse"),
            ("Café", "café"),
            ("Café", "café"),  # decomposed accent composes, so the two compare equal
        ],
    )
    def test_collapses_whitespace_composes_and_casefolds(
        self, raw: str | None, expected: str | None
    ) -> None:
        assert normalise_text(raw) == expected


class TestZeroIsNotUnavailable:
    """CAT-04: a reported zero is not a measurement, and unavailable is not zero."""

    def test_a_zero_bitrate_is_unavailable(self) -> None:
        assert base.positive_int(0) is None

    def test_zero_is_kept_where_it_is_a_real_value(self) -> None:
        """Picture type 0 is "other"; dropping it would lose a real answer."""
        assert base.positive_int(0, allow_zero=True) == 0

    @pytest.mark.parametrize("value", [-1, -128000, None, "abc", "", [], object()])
    def test_negative_and_non_numeric_values_are_unavailable(self, value: object) -> None:
        assert base.positive_int(value) is None
        assert base.positive_int(value, allow_zero=True) is None

    @pytest.mark.parametrize(("value", "expected"), [(1, 1), ("320000", 320000), (44100.0, 44100)])
    def test_positive_values_pass_through(self, value: object, expected: int) -> None:
        assert base.positive_int(value) == expected

    @pytest.mark.parametrize("value", [0, 0.0, -1.5, None, "x"])
    def test_a_non_positive_duration_is_unavailable(self, value: object) -> None:
        assert base.positive_float(value) is None

    def test_a_positive_duration_is_kept(self) -> None:
        assert base.positive_float("12.5") == 12.5


# ---------------------------------------------------------------------------
# Reader paths the committed fixtures cannot reach
# ---------------------------------------------------------------------------


def _picture(data: bytes, *, mime: str = "image/png", description: str = "") -> Picture:
    picture = Picture()
    picture.type = 3
    picture.mime = mime
    picture.desc = description
    picture.data = data
    return picture


class TestFlacPictureComment:
    """Some taggers write artwork as a base64 comment rather than a PICTURE block."""

    def _with_comment(self, tmp_path: Path, value: str) -> Path:
        path = _copy(FLAC_UNTAGGED, tmp_path, "comment-art.flac")
        audio = FLAC(path)
        audio.clear_pictures()
        audio["METADATA_BLOCK_PICTURE"] = [value]
        audio.save()
        return path

    def test_the_artwork_is_decoded_and_attributed_to_the_comment(self, tmp_path: Path) -> None:
        encoded = base64.b64encode(_picture(_PIXEL, description="front").write()).decode()
        observation = observe_file(self._with_comment(tmp_path, encoded))

        assert observation.parse_status is ParseStatus.OK
        assert len(observation.artwork) == 1
        image = observation.artwork[0]
        assert image.data == _PIXEL
        assert image.source == "flac-picture-comment"
        assert image.mime_type == "image/png"
        assert image.picture_type == 3
        assert image.description == "front"
        entry = next(f for f in observation.raw_frames if f["key"] == "METADATA_BLOCK_PICTURE")
        assert entry["kind"] == "picture"
        assert entry["size_bytes"] == len(_PIXEL)

    def test_a_comment_that_is_not_base64_costs_the_picture_not_the_file(
        self, tmp_path: Path
    ) -> None:
        observation = observe_file(self._with_comment(tmp_path, "!!! not base64 !!!"))

        assert observation.parse_status is ParseStatus.OK
        assert observation.artwork == []
        entry = next(f for f in observation.raw_frames if f["key"] == "METADATA_BLOCK_PICTURE")
        assert entry["captured"] is False
        assert "Could not be decoded" in entry["detail"]

    def test_base64_that_is_not_a_picture_block_is_recorded_not_raised(
        self, tmp_path: Path
    ) -> None:
        observation = observe_file(
            self._with_comment(tmp_path, base64.b64encode(b"not a flac picture").decode())
        )
        assert observation.parse_status is ParseStatus.OK
        assert observation.artwork == []
        entry = next(f for f in observation.raw_frames if f["key"] == "METADATA_BLOCK_PICTURE")
        assert entry["captured"] is False

    def test_a_comment_claiming_more_than_the_limit_is_refused_before_decoding(self) -> None:
        """Called directly: a real file cannot carry this, since a Vorbis comment block
        is itself capped at 16 MiB. The guard is for a file that lies about its size."""
        from trackledger.catalogue.readers.flac import _embedded_picture

        claim = "A" * (base.MAX_ARTWORK_BYTES // 3 * 4 + 4)
        entry, artwork = _embedded_picture(claim, position=0)

        assert artwork is None
        assert entry["captured"] is False
        assert entry["detail"] == "Refused: larger than the artwork limit."

    def test_artwork_can_still_be_skipped(self, tmp_path: Path) -> None:
        encoded = base64.b64encode(_picture(_PIXEL).write()).decode()
        path = self._with_comment(tmp_path, encoded)
        assert observe_file(path, read_artwork=False).artwork == []


class TestArtworkOverTheLimit:
    """The limit lives in one shared helper; this proves M4A goes through it.

    FLAC has no equivalent test because it has no equivalent file: a metadata block
    is at most 2**24 - 1 bytes, which is below the 16 MiB limit, so a well-formed
    FLAC PICTURE block can never exceed it. The comment form is covered above.
    """

    def test_an_m4a_cover_over_the_limit_is_not_stored(self, tmp_path: Path) -> None:
        path = _copy(M4A_AAC, tmp_path, "huge-cover.m4a")
        audio = MP4(path)
        audio["covr"] = [
            MP4Cover(b"\x89PNG\r\n\x1a\n" + b"0" * base.MAX_ARTWORK_BYTES, MP4Cover.FORMAT_PNG)
        ]
        audio.save()

        observation = observe_file(path)

        assert observation.parse_status is ParseStatus.OK
        assert observation.artwork == []
        cover = next(f for f in observation.raw_frames if f["id"] == "covr")
        assert cover["size_bytes"] > base.MAX_ARTWORK_BYTES

    def test_an_ordinary_m4a_cover_is_stored(self, tmp_path: Path) -> None:
        """The control: the previous test fails for the reason it claims to."""
        path = _copy(M4A_AAC, tmp_path, "small-cover.m4a")
        audio = MP4(path)
        audio["covr"] = [MP4Cover(_PIXEL, MP4Cover.FORMAT_PNG)]
        audio.save()
        observation = observe_file(path)
        assert [a.data for a in observation.artwork] == [_PIXEL]


class TestUppercaseExtensions:
    def test_an_uppercase_m4a_is_read_as_mp4(self, tmp_path: Path) -> None:
        """`.FLAC` has a fixture; the registry is case-insensitive for all three formats."""
        observation = observe_file(_copy(M4A_AAC, tmp_path, "LOUD.M4A"))

        assert observation.parse_status is ParseStatus.OK
        assert observation.container == Container.MP4.value
        assert observation.audio_codec == AudioCodec.AAC.value

    def test_an_uppercase_mp3_is_read_as_mp3(self, tmp_path: Path) -> None:
        observation = observe_file(_copy(PLAIN_MP3, tmp_path, "LOUD.MP3"))
        assert observation.parse_status is ParseStatus.OK
        assert observation.container == Container.MP3.value
