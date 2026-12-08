"""Metadata this release does not capture is disclosed, not passed over (CAT-03).

None of the committed fixtures carries an MP4 freeform atom with a binary data
type, nor a FLAC CUESHEET or APPLICATION block, so these are built from a copy of
a committed file in the test's own temporary directory.
"""

# mypy: disable-error-code="no-untyped-call, unreachable, no-any-return"
from __future__ import annotations

import shutil
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from mutagen.flac import FLAC, CueSheet, MetadataBlock
from mutagen.mp4 import MP4, AtomDataType, MP4FreeForm

from trackledger.catalogue.observer import observe_file

_MUSIC = Path(__file__).resolve().parents[2] / "fixtures" / "music"
M4A = _MUSIC / "Synthetic Artist" / "MP4 Album" / "01 - Lossy Tone.m4a"
FLAC_FILE = _MUSIC / "Synthetic Artist" / "Lossless Album" / "01 - Lossless Tone.flac"

pytestmark = pytest.mark.skipif(
    not (M4A.exists() and FLAC_FILE.exists()), reason="committed audio fixtures are absent"
)


def _freeform(frames: list[dict[str, Any]], name: str) -> dict[str, Any]:
    matches = [frame for frame in frames if name in str(frame.get("key", frame.get("id", "")))]
    assert len(matches) == 1, [frame.get("key") for frame in frames]
    return matches[0]


class TestFreeformAtoms:
    def _with_atom(self, tmp_path: Path, name: str, value: MP4FreeForm) -> Path:
        copy = tmp_path / "copy.m4a"
        shutil.copy(M4A, copy)
        audio = MP4(copy)
        assert audio.tags is not None
        audio.tags[f"----:com.example:{name}"] = [value]
        audio.save()
        return copy

    def test_a_binary_atom_is_recorded_with_its_size_not_mangled_into_text(
        self, tmp_path: Path
    ) -> None:
        payload = bytes(range(16))
        path = self._with_atom(tmp_path, "opaque", MP4FreeForm(payload, AtomDataType.IMPLICIT))

        observation = observe_file(path)

        entry = _freeform(observation.raw_frames, "opaque")
        assert entry["captured"] is False
        assert entry["binary_bytes"] == len(payload)
        assert entry["value"] in (None, "")

    def test_a_utf16_atom_is_decoded_as_text(self, tmp_path: Path) -> None:
        path = self._with_atom(
            tmp_path, "wide", MP4FreeForm("héllo".encode("utf-16"), AtomDataType.UTF16)
        )
        entry = _freeform(observe_file(path).raw_frames, "wide")
        assert entry["value"] == "héllo"
        assert entry.get("captured", True) is not False

    def test_an_atom_declaring_utf8_but_holding_other_bytes_is_not_guessed_at(
        self, tmp_path: Path
    ) -> None:
        path = self._with_atom(
            tmp_path, "lying", MP4FreeForm(b"\xff\xfe\x00\x80", AtomDataType.UTF8)
        )
        entry = _freeform(observe_file(path).raw_frames, "lying")
        assert entry["captured"] is False
        assert entry["binary_bytes"] == 4


class _Application(MetadataBlock):
    """A FLAC APPLICATION block (code 2): a four-byte id and opaque data."""

    code = 2

    def __init__(self, data: bytes) -> None:
        self.data = data

    def write(self) -> bytes:
        return self.data


class TestFlacBlocks:
    def _copy(self, tmp_path: Path) -> Path:
        copy = tmp_path / "copy.flac"
        shutil.copy(FLAC_FILE, copy)
        return copy

    def test_a_cuesheet_is_recorded_as_present_and_not_captured(self, tmp_path: Path) -> None:
        path = self._copy(tmp_path)
        audio = FLAC(path)
        audio.metadata_blocks.append(CueSheet(BytesIO(bytes(396))))
        audio.save()

        blocks = [f for f in observe_file(path).raw_frames if f.get("kind") == "block"]

        assert [b["id"] for b in blocks if b["block_code"] == 5] == ["CUESHEET"]
        assert all(b["captured"] is False for b in blocks)

    def test_an_application_block_is_recorded_as_present_and_not_captured(
        self, tmp_path: Path
    ) -> None:
        path = self._copy(tmp_path)
        audio = FLAC(path)
        audio.metadata_blocks.append(_Application(b"abcd" + b"payload"))
        audio.save()

        blocks = [f for f in observe_file(path).raw_frames if f.get("kind") == "block"]

        assert [b["id"] for b in blocks if b["block_code"] == 2] == ["APPLICATION"]

    def test_the_captured_blocks_are_not_listed_as_uncaptured(self) -> None:
        blocks = [f for f in observe_file(FLAC_FILE).raw_frames if f.get("kind") == "block"]
        assert {b["block_code"] for b in blocks}.isdisjoint({0, 1, 4, 6})


class TestTrailingApeTag:
    """A FLAC with an APEv2 tag appended after its audio is still read as a FLAC.

    Some taggers add one. The committed library has an ID3v1 trailer but no APE
    one, so this builds it from a copy.
    """

    def test_the_file_is_read_as_before_and_the_audio_is_not_disturbed(
        self, tmp_path: Path
    ) -> None:
        from mutagen.apev2 import APEv2

        plain = tmp_path / "plain.flac"
        shutil.copy(FLAC_FILE, plain)
        tagged = tmp_path / "ape.flac"
        shutil.copy(FLAC_FILE, tagged)
        ape = APEv2()
        ape["Title"] = "Trailing tag"
        ape.save(tagged)

        before = observe_file(plain)
        after = observe_file(tagged)

        assert after.parse_status == before.parse_status
        assert after.duration_seconds == before.duration_seconds
        assert after.bit_depth == before.bit_depth
        assert after.tags["title"] == before.tags["title"], "the Vorbis comment still wins"
        assert after.sha256 != before.sha256, "the bytes differ, so the revision does"
