"""Generated sound that does and does not look as if it came from a lossy file."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest

Sound = Any
RATE = 44100


def shape(x: Sound, rate: int, gain: Any) -> Sound:
    """Gain by frequency, ``gain`` being a function giving dB."""
    spectrum = np.fft.rfft(x, axis=0)
    level = 10 ** (gain(np.fft.rfftfreq(len(x), 1 / rate)) / 20)
    return np.fft.irfft(spectrum * level[:, None], len(x), axis=0)


def noise(random: np.random.Generator, n: int, channels: int = 2) -> Sound:
    return random.standard_normal((n, channels))


def curve(at: list[int], db: list[int]) -> Any:
    return lambda f: np.interp(np.log2(np.maximum(f, 20)), np.log2(at), db)


def music(seed: int, rate: int = RATE, bright: float = 0.1, seconds: float = 40) -> Sound:
    """Notes, hats, a kick and some room. Keep ``seconds`` and seeds: results rest on them."""
    random = np.random.default_rng(seed)
    n = int(rate * seconds)
    y = np.zeros((n, 2))
    beat = 60 / random.uniform(85, 150)
    for b in range(int(seconds / beat)):
        s = int(b * beat * rate)
        root = 55 * 2 ** (random.integers(0, 12) / 12)
        m = min(int(beat * rate * 1.5), n - s)
        tt = np.arange(m) / rate
        env = np.exp(-tt * 3)[:, None]
        for k in (1, 1.26, 1.5, 2, 3, 4):
            f = root * k
            harmonics = np.arange(1, int(min(rate / 2, 20000) / f) + 1)[:200]
            tone = np.zeros(m)
            for q in harmonics[:60]:
                tone += np.sin(2 * np.pi * f * q * tt + random.uniform(0, 6)) / q**1.2
            y[s : s + m] += (
                tone[:, None]
                * env
                * np.array([random.uniform(0.5, 1), random.uniform(0.5, 1)])
                * 0.1
            )
        for d in (0, 0.5):
            a = int((b + d) * beat * rate)
            m2 = min(int(0.12 * rate), n - a)
            if m2 > 0:
                y[a : a + m2] += (
                    noise(random, m2) * np.exp(-np.arange(m2) / rate * 40)[:, None] * (bright)
                )
        m3 = min(int(0.3 * rate), n - s)
        tk = np.arange(m3) / rate
        kick = np.sin(2 * np.pi * (50 * tk + 20 * (1 - np.exp(-tk * 30)) / 3)) * np.exp(-tk * 12)
        y[s : s + m3] += kick[:, None] * 0.8
    y += shape(
        noise(random, n),
        rate,
        curve([20, 1000, 8000, 24000, 48000], [-50, -55, -62, -72, -85]),
    )
    return y / np.abs(y).max() * 0.8


def steep(x: Sound, rate: int, cut: int, width: int = 300, depth: int = 100) -> Sound:
    """Band-limited as a resampler or a mastering filter leaves it."""
    return shape(
        x, rate, lambda f: np.where(f < cut, 0, np.maximum(-depth, -(f - cut) / width * depth))
    )


def lead(low: int, high: int, seconds: float = 30) -> Sound:
    """A thin synthetic lead: the sparse harmonics that once fooled the rule."""
    random = np.random.default_rng(low)
    n, length = int(RATE * seconds), int(0.2 * RATE)
    y = np.zeros((n, 2))
    for s in range(0, n - length, length):
        f0 = random.uniform(low, high)
        tt = np.arange(length) / RATE
        ramp = np.minimum(1, np.minimum(tt, tt[::-1]) * 200)
        for q in range(1, int(21000 / f0) + 1):
            y[s : s + length] += (np.sin(2 * np.pi * f0 * q * tt) / q * ramp)[:, None] * 0.2
    return y


def quantised(y: Sound, bits: int = 16) -> Sound:
    """As a dithered file of ``bits`` holds it, decoded to float."""
    random = np.random.default_rng(1)
    full = 2 ** (bits - 1)
    if y.any():
        y = y * full + (random.random(y.shape) - random.random(y.shape))
    return (np.round(y).clip(-full, full - 1) / full).astype("f4")


def _ffmpeg(*args: str, data: bytes | None = None) -> bytes:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg unavailable")
    return subprocess.run(  # noqa: S603 - local ffmpeg with generated input
        [ffmpeg, "-v", "error", "-y", *args],
        input=data,
        capture_output=True,
        check=True,
        timeout=120,
    ).stdout


def save(path: Path, sound: Sound, rate: int = RATE, *options: str) -> Path:
    """Quantised float ``sound`` in the format the file's name says, with no tags."""
    raw = (sound * 2**31).astype("<i4").tobytes()
    path.parent.mkdir(parents=True, exist_ok=True)
    depth = ["-sample_fmt", "s16"] if path.suffix == ".flac" and "s32" not in options else []
    _ffmpeg(
        "-f", "s32le", "-ar", str(rate), "-ac", str(sound.shape[1]), "-i", "-",
        "-map_metadata", "-1", *depth, *options, str(path),
        data=raw,
    )  # fmt: skip
    return path


def through(codec: str, bitrate: str, sound: Sound, rate: int, work: Path) -> tuple[Path, Sound]:
    """``sound`` encoded to a lossy file: that file, and what it decodes to."""
    extension = "mp3" if codec == "libmp3lame" else "m4a"
    lossy = save(work / f"lossy.{extension}", sound, rate, "-c:a", codec, "-b:a", bitrate)
    raw = _ffmpeg("-i", str(lossy), "-f", "s32le", "-c:a", "pcm_s32le", "-")
    decoded = np.frombuffer(raw, "<i4").reshape(-1, sound.shape[1]) / 2**31
    return lossy, quantised(decoded)
