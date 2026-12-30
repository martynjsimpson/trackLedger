"""Generated sound with a known tempo and key, for the measurement tests."""

from __future__ import annotations

import io
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from trackledger.measurement.tempo_key import RATE

Sound = np.ndarray[Any, Any]


def beats(bpm: float, seconds: float = 40, *, tone: float = 1.0) -> Sound:
    """A kick on every beat. With no ``tone`` it is noise alone, which has no pitch."""
    out = np.zeros(int(seconds * RATE), "f4")
    t = np.arange(int(0.08 * RATE)) / RATE
    random = np.random.default_rng(1)
    note = tone * np.sin(2 * np.pi * 70 * t)
    at = 0.0
    while (start := int(at * RATE)) + len(t) < len(out):
        out[start : start + len(t)] += (
            (note + 0.4 * random.uniform(-1, 1, len(t))) * np.exp(-t * 45) * 0.6
        )
        at += 60 / bpm
    return out


def scattered(seconds: float = 40) -> Sound:
    """Clicks at random moments."""
    random = np.random.default_rng(3)
    out = np.zeros(int(seconds * RATE), "f4")
    for start in random.integers(0, len(out) - 200, int(seconds * 3)):
        out[start : start + 200] += random.uniform(-0.8, 0.8, 200)
    return out


def chords(index: int, seconds: float = 40, cents: float = 0) -> Sound:
    """The four chords that name the key ``index`` of ``KEYS``."""
    root, minor = index % 12, index >= 12
    third = 3 if minor else 4
    # Tonic, subdominant, dominant, tonic: (semitones above the tonic, third).
    steps = ((0, third), (5, third), (7, 4), (0, third))
    t = np.arange(int(seconds / 16 * RATE)) / RATE
    out = []
    for _ in range(4):
        for degree, interval in steps:
            tone = np.zeros(len(t))
            for note in (0, interval, 7):
                semitone = root + degree + note + cents / 100
                for harmonic, level in ((1, 1.0), (2, 0.3)):
                    tone += level * np.sin(
                        2 * np.pi * 261.626 * harmonic * 2 ** (semitone / 12) * t
                    )
            out.append(tone / 8)
    return np.concatenate(out).astype("f4")


def pcm(sound: Sound) -> bytes:
    return (np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes()


def write(path: Path, sound: Sound) -> None:
    """Encode to the format the file's name says, with no tags."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg unavailable")
    held = io.BytesIO()
    with wave.open(held, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(pcm(sound))
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(  # noqa: S603 - local ffmpeg with generated input
        [ffmpeg, "-v", "error", "-y", "-i", "-", "-map_metadata", "-1", str(path)],
        input=held.getvalue(),
        check=True,
        timeout=60,
    )
