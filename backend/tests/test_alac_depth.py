"""ALAC bit depth beyond the one committed 16-bit fixture.

The committed library carries a 16-bit ALAC file only, and a 24-bit one would
change every count the smoke gate and the catalogue tests assert about it. So the
file is generated here, into the test's own temporary directory, from a pure tone.
"""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from trackledger.catalogue.observer import observe_file

if TYPE_CHECKING:
    from pathlib import Path

FFMPEG = shutil.which("ffmpeg")

pytestmark = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is needed to build the 24-bit ALAC")


def _alac(path: Path, sample_format: str) -> Path:
    assert FFMPEG is not None
    subprocess.run(  # noqa: S603 - fixed argument list, no shell
        [
            FFMPEG,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:a",
            "alac",
            "-sample_fmt",
            sample_format,
            "-y",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


def test_a_24_bit_alac_reports_24_bits(tmp_path: Path) -> None:
    observation = observe_file(_alac(tmp_path / "deep.m4a", "s32p"))
    assert observation.bit_depth == 24
    assert observation.audio_codec == "alac"


def test_a_16_bit_alac_still_reports_16_bits(tmp_path: Path) -> None:
    observation = observe_file(_alac(tmp_path / "cd.m4a", "s16p"))
    assert observation.bit_depth == 16
    assert observation.audio_codec == "alac"
