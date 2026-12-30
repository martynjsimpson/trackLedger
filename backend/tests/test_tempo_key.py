"""WORK-079: the measuring method itself, on generated sound (ADR-0101, ADR-0102)."""

from __future__ import annotations

import io
import shutil
import subprocess
import wave

import numpy as np
import pytest

from tests.audio_synth import beats, chords, pcm, scattered
from trackledger.measurement.states import key_of
from trackledger.measurement.tempo_key import (
    KEYS,
    RATE,
    camelot,
    key,
    key_level,
    onsets,
    open_key,
    relative,
    tempo,
    tempo_level,
    tempo_value,
)


@pytest.mark.parametrize("bpm", [60, 87.5, 127.98, 128, 140, 174.5])
def test_a_steady_beat_is_read_as_its_tempo_or_half_or_double(bpm: float) -> None:
    found = tempo(onsets(beats(bpm)))
    assert found is not None and tempo_level(found) in ("clear", "check")
    assert min(abs(found.bpm - bpm * times) / times for times in (0.5, 1, 2)) <= 0.05
    # Outside 95 to 135 it could be half or double, so it is approved one at a time.
    assert tempo_level(found) == ("clear" if 95 <= found.bpm <= 135 else "check")


def test_a_tempo_tag_keeps_a_decimal_and_drops_one_that_is_nearly_whole() -> None:
    assert [tempo_value(b) for b in (127.9, 127.98, 128.04, 87.5)] == [
        "127.9",
        "128",
        "128",
        "87.5",
    ]


@pytest.mark.parametrize(
    "sound",
    [
        np.zeros(40 * RATE, "f4"),
        np.random.default_rng(2).uniform(-0.5, 0.5, 40 * RATE).astype("f4"),
        chords(0),
        scattered(),
    ],
    ids=["silence", "noise", "held chords", "random clicks"],
)
def test_sound_with_no_beat_has_no_tempo(sound: np.ndarray) -> None:
    assert tempo_level(tempo(onsets(sound))) == "unknown"


def test_every_key_is_recognised_even_when_tuned_sharp() -> None:
    for index, name in enumerate(KEYS):
        found = key(chords(index, 20))
        assert key_level(found, name) == "clear", name
    assert key_level(key(chords(9, 20, cents=30)), "A") == "clear"
    assert key_level(key(chords(9, 20)), "Em") == "check"


@pytest.mark.parametrize(
    "sound", [np.zeros(20 * RATE, "f4"), beats(128, 20, tone=0)], ids=["silence", "drums"]
)
def test_sound_with_no_notes_has_no_key(sound: np.ndarray) -> None:
    assert key_level(key(sound), "Am") == "unknown"


def test_the_wheels_and_the_tags_the_owner_may_hold_name_the_same_keys() -> None:
    majors, minors = range(12), range(12, 24)
    assert [camelot(i) for i in majors] == [
        "8B",
        "3B",
        "10B",
        "5B",
        "12B",
        "7B",
        "2B",
        "9B",
        "4B",
        "11B",
        "6B",
        "1B",
    ]
    assert [camelot(i) for i in minors] == [
        "5A",
        "12A",
        "7A",
        "2A",
        "9A",
        "4A",
        "11A",
        "6A",
        "1A",
        "8A",
        "3A",
        "10A",
    ]
    assert [open_key(i) for i in majors] == [
        "1d",
        "8d",
        "3d",
        "10d",
        "5d",
        "12d",
        "7d",
        "2d",
        "9d",
        "4d",
        "11d",
        "6d",
    ]
    assert [open_key(i) for i in minors] == [
        "10m",
        "5m",
        "12m",
        "7m",
        "2m",
        "9m",
        "4m",
        "11m",
        "6m",
        "1m",
        "8m",
        "3m",
    ]
    for index, name in enumerate(KEYS):
        assert {key_of(name), key_of(camelot(index)), key_of(open_key(index))} == {index}
        assert relative(relative(index)) == index
    spelled = ["A minor", "Amin", "A", "A major", "G#m", "a♭m", "F♯", "BM"]
    assert [key_of(t) for t in spelled] == [21, 21, 9, 9, 20, 20, 6, 11]
    assert [key_of(t) for t in ("H", "13A", "128", "Am/C", "")] == [None] * 5


def test_the_key_program_reads_the_generated_key() -> None:
    program = shutil.which("keyfinder-cli")
    if program is None:
        pytest.skip("keyfinder-cli is not installed; the image build and release gate run it")
    held = io.BytesIO()
    with wave.open(held, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(pcm(chords(21)))
    said = subprocess.run(  # noqa: S603 - the configured key program on generated sound
        [program, "pipe:0"], input=held.getvalue(), capture_output=True, check=True, timeout=60
    )
    assert said.stdout.decode().strip() == "Am"
