"""WORK-078: each sign of poor audio appears when it should and stays away when not.

The method alone, on generated sound (ADR-0107). The job is in ``test_audio_quality``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pytest

from tests.quality_synth import (
    RATE,
    curve,
    lead,
    music,
    noise,
    quantised,
    shape,
    steep,
    through,
)
from trackledger.measurement.quality import Listener, readings

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


def _read(sound: Any, rate: int = RATE, *, lossless: bool = True) -> dict[str, Any]:
    listener = Listener(rate, sound.shape[1])
    block = listener.size * 32
    for start in range(0, len(sound), block):
        listener.feed(sound[start : start + block])
    return readings(listener.result(), lossless=lossless)


def _said(reading: dict[str, Any]) -> str:
    return str(reading.get("level") or reading["reason"])


def test_music_made_from_mp3_is_a_sign_and_320_and_aac_are_never_asserted(tmp_path: Path) -> None:
    for seed, rate, bright in ((1, RATE, 0.1), (3, 48000, 0.2)):
        source = quantised(music(seed, rate, bright))
        for bitrate in ("128k", "192k"):
            _lossy, back = through("libmp3lame", bitrate, source, rate, tmp_path)
            assert _said(_read(back, rate)["transcode"]) == "sign", (seed, bitrate)
    source = quantised(music(1))
    _lossy, back = through("libmp3lame", "320k", source, RATE, tmp_path)
    assert _read(back)["transcode"]["status"] == "unknown"
    _lossy, back = through("aac", "256k", source, RATE, tmp_path)
    assert _said(_read(back)["transcode"]) != "sign"


def _genuine() -> Iterator[tuple[str, int, Any]]:
    random = np.random.default_rng(50)
    n = RATE * 40
    m = music(50, bright=0.2)
    yield "music", RATE, m
    yield "bright", RATE, music(5, bright=0.6)
    yield "pink", RATE, shape(noise(random, n), RATE, lambda f: -10 * np.log10(
        np.maximum(f, 20) / 20)) * 0.8  # fmt: skip
    yield "white", RATE, noise(random, n) * 0.15
    yield "quiet", RATE, m * 10 ** (-50 / 20)
    yield "mono", RATE, m[:, :1]
    yield "short", RATE, m[: RATE * 12]
    yield "soft", RATE, shape(m, RATE, curve([20, 3000, 6000, 12000, 22050], [0, 0, -15, -45, -80]))
    old = shape(
        m,
        RATE,
        curve([20, 150, 300, 5000, 7000, 9000, 22050], [-30, -10, 0, 0, -20, -40, -60]),
    )
    yield "old", RATE, old + noise(random, n) * 0.004
    tape = shape(m, RATE, curve([20, 12000, 16000, 22050], [0, 0, -18, -40]))
    yield "tape", RATE, tape + noise(random, n) * 0.0008
    for cut in (11000, 15000, 16000, 17000, 18000, 19000, 20000):
        yield f"filtered at {cut}", RATE, steep(m, RATE, cut) * 0.9
    yield "32 to 44.1", RATE, steep(m, RATE, 15500, 500)
    yield "44.1 to 48", 48000, steep(music(77, 48000, 0.2), 48000, 21000, 900)
    yield "48 to 96", 96000, steep(music(78, 96000, 0.2), 96000, 23000, 900)
    for low, high in ((900, 1500), (3000, 6000)):
        for cut in (16000, 19000):
            yield f"lead {low} at {cut}", RATE, steep(lead(low, high), RATE, cut) * 0.9


def test_no_genuine_sound_is_accused_of_a_lossy_source() -> None:
    accused = [
        name
        for name, rate, sound in _genuine()
        if _said(_read(quantised(sound), rate)["transcode"]) == "sign"
    ]
    assert accused == []


def test_what_cannot_be_judged_is_unknown_with_its_reason() -> None:
    silent = _read(np.zeros((RATE * 20, 2), "f4"))
    assert [_said(silent[m]) for m in ("bandwidth", "transcode")] == ["too_quiet"] * 2
    high = _read(quantised(noise(np.random.default_rng(1), 192000 * 12) * 0.1), 192000)
    assert _said(high["transcode"]) != "sign"
    low = _read(quantised(noise(np.random.default_rng(1), 22050 * 15) * 0.1), 22050)
    assert (_said(low["bandwidth"]), _said(low["transcode"])) == ("reading", "low_rate")


def test_clipping_is_flat_peaks_and_not_merely_loud_sound(tmp_path: Path) -> None:
    m = music(1, seconds=15)
    m = m / np.abs(m).max()
    t = np.arange(RATE * 15) / RATE

    def clipping(y: Any, *, lossless: bool = True) -> str:
        return _said(_read(quantised(y), lossless=lossless)["clipping"])

    # A tone whose cycles differ in height, so how far it is driven decides how
    # many are cut: two of them reach full scale and thirty nearly do.
    cycle = (t * 200).astype(int)
    height = np.full(cycle[-1] + 1, 0.6)
    height[100:130], height[500:502] = 0.9, 1.0
    notes = (np.sin(2 * np.pi * 200 * t) * height[cycle])[:, None]
    assert clipping(np.clip(notes * 1.2, -1, 1)) == "sign"
    click = m * 0.5
    click[1000] = 1.0
    for name, sound in (
        ("barely over", np.clip(notes * 1.05, -1, 1)),
        ("full scale", m),
        ("20 Hz", np.sin(2 * np.pi * 20 * t)[:, None]),
        ("one click", click),
        ("square", np.sign(np.sin(2 * np.pi * 440.3 * t))[:, None] * 0.4),
    ):
        assert clipping(sound) == "none", name
    loud = quantised(np.clip(m * 1.5, -1, 1))
    _lossy, back = through("libmp3lame", "192k", loud, RATE, tmp_path)
    assert _said(_read(back, lossless=False)["clipping"]) in ("hidden_by_codec", "sign")


def _broken_up(
    seconds: float, break_frames: int, notch: bool = False, stop: int = 16000, rate: int = RATE
) -> Any:
    """Noise stopping at ``stop``, with a passage of ``break_frames`` windows where only a
    tone and the top 2.5 kHz play."""
    n = int(rate * seconds)
    random = np.random.default_rng(3)
    full = noise(random, n) * 0.1
    if notch:
        # Louder above the hole, so that the stop at 16 kHz is still the sharpest drop.
        full = shape(
            full, rate, lambda f: np.where((f > 13000) & (f < 14500), -100, 12 * (f >= 14500))
        )
    top = shape(noise(random, n), rate, lambda f: np.where(f < stop - 2500, -100, 0)) * 0.05
    top += (np.sin(2 * np.pi * 330 * np.arange(n) / rate) * 0.3)[:, None]
    full[: break_frames * 4096] = top[: break_frames * 4096]
    return quantised(steep(full, rate, stop))


@pytest.mark.parametrize(("seconds", "frames"), [(12, 4), (90, 7)], ids=["under 6", "under 1%"])
def test_too_few_windows_with_gaps_are_not_a_sign(seconds: int, frames: int) -> None:
    assert _said(_read(_broken_up(seconds, frames))["transcode"]) == "stops_sharply"


def test_a_band_that_is_always_empty_is_not_a_gap() -> None:
    assert _said(_read(_broken_up(30, 0, notch=True))["transcode"]) == "stops_sharply"


def test_a_stop_at_the_top_and_a_shallow_one_are_not_questioned() -> None:
    assert _said(_read(_broken_up(30, 40, stop=21600, rate=48000), 48000)["transcode"]) == "none"
    soft = noise(np.random.default_rng(5), RATE * 20) * 0.1
    assert _said(_read(quantised(steep(soft, RATE, 16000, depth=20)))["transcode"]) == "fades"


def test_flat_peaks_below_half_of_full_scale_are_not_called_clipping() -> None:
    tone = np.sin(2 * np.pi * 220 * np.arange(RATE * 12) / RATE)[:, None]
    quiet = np.clip(tone * 0.45, -0.3, 0.3)
    assert _said(_read(quantised(quiet))["clipping"]) == "none"
