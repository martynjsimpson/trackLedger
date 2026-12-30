"""Bandwidth, clipping and where the high sound stops, from the middle of a file.

Pure: blocks of float32 ``(frames, channels)`` in, readings out. The method behind
the figures in ADR-0107. Changing any number here is a new version of the method.
"""

from __future__ import annotations

from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

__all__ = ["METHODS", "SHORTEST", "Listener", "readings"]

#: ``(algorithm, version)`` of each measure.
METHODS: Final[dict[str, tuple[str, str]]] = {
    "bandwidth": ("tl-quality", "1"),
    "clipping": ("tl-quality", "1"),
    "transcode": ("tl-quality", "1"),
}
#: Seconds of audio below which nothing is said.
SHORTEST: Final = 10

_BINS: Final = 16
#: The level of 16-bit dither in one band, dB below a full-scale sine.
_FLOOR: Final = -124.0
#: A wave using fewer distinct levels than this is made of steps.
_STEPS_AT_LEAST: Final = 64
_CLIPPED_AT_LEAST: Final = 10
#: A lossy file this loud may have had flat peaks that encoding smoothed away.
_HIDDEN_PEAK: Final = 0.89

_Array = NDArray[Any]


def _size(rate: int) -> int:
    return 4096 * (1 if rate <= 48000 else 2 if rate <= 96000 else 4)


def _window(n: int) -> _Array:
    i = np.arange(n)
    return (
        0.35875
        - 0.48829 * np.cos(2 * np.pi * i / n)
        + 0.14128 * np.cos(4 * np.pi * i / n)
        - 0.01168 * np.cos(6 * np.pi * i / n)
    ).astype("f4")


def _spans(mask: _Array) -> tuple[_Array, _Array]:
    """The starts and ends of the runs of True."""
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    return edges[::2], edges[1::2]


def _runs(mask: _Array, n: int) -> _Array:
    """Where ``n`` neighbouring bands of a frame are all set."""
    out = mask[:, : mask.shape[1] - n + 1].copy()
    for offset in range(1, n):
        out &= mask[:, offset : offset + out.shape[1]]
    return out


class Listener:
    """What is heard of a file, kept as band levels so no excerpt is ever held."""

    def __init__(self, rate: int, channels: int) -> None:
        self.rate, self.channels = rate, channels
        self.size = _size(rate)
        self.frames = 0
        self._window = _window(self.size)
        self._left = np.zeros((0, channels), "f4")
        self._power: list[_Array] = []
        self._peak = np.zeros(channels)
        self._tops = np.zeros(channels, int)
        #: Flat runs below a channel's highest level, and which levels it uses.
        self._flats = np.zeros(channels, int)
        self._levels = np.zeros((channels, 4097), bool)

    def feed(self, block: _Array) -> None:
        self.frames += len(block)
        self._clip(block)
        block = np.concatenate([self._left, block])
        count = len(block) // self.size
        if count:
            power: Any = 0
            framed = block[: count * self.size].reshape(count, self.size, self.channels)
            for channel in range(self.channels):
                power = (
                    power
                    + np.abs(np.fft.rfft(framed[:, :, channel] * self._window, axis=1)[:, :-1]) ** 2
                )
            self._power.append(
                (
                    power.reshape(count, -1, _BINS).mean(2)
                    / self.channels
                    / (self._window.sum() / 2) ** 2
                ).astype("f4")
            )
        self._left = block[count * self.size :].copy()

    def _clip(self, block: _Array) -> None:
        """Runs of 4 or more equal samples, at a channel's highest level so far and below."""
        for channel in range(self.channels):
            y = block[:, channel]
            level = np.abs(y)
            highest = float(level.max(initial=0))
            self._levels[channel][np.minimum(level * 4096, 4096).astype(int)] = True
            begins, ends = _spans(y[1:] == y[:-1])
            ends = ends + 1
            long = (ends - begins >= 4) & (level[begins] > 0) if len(begins) else np.zeros(0, bool)
            begins, ends = begins[long], ends[long]
            if highest > self._peak[channel]:
                higher = highest - self._peak[channel] > 0.001
                self._flats[channel] += self._tops[channel] * higher
                self._peak[channel] = highest
                self._tops[channel] = 0
            if not len(begins):
                continue
            top = level[begins]
            drop = np.maximum(
                np.abs(y[begins] - y[np.maximum(begins - 1, 0)]),
                np.abs(y[begins] - y[np.minimum(ends, len(y) - 1)]),
            )
            # A real corner at one end, not the top of a slow wave.
            corner = drop >= 0.0005
            begins, ends, top, drop = begins[corner], ends[corner], top[corner], drop[corner]
            # The smallest step near by is the file's real resolution there.
            step = np.empty(len(begins))
            for i in range(0, len(begins), 4096):
                near = np.concatenate(
                    [
                        begins[i : i + 4096, None] + np.arange(-32, 1),
                        ends[i : i + 4096, None] + np.arange(-1, 32),
                    ],
                    1,
                )
                moved = np.abs(np.diff(y[np.clip(near, 0, len(y) - 1)], axis=1))
                moved[moved == 0] = 9
                step[i : i + 4096] = moved.min(1)
            flat = drop >= np.where(step < 9, 4 * step, 0) - 1e-6
            self._flats[channel] += int((flat & (top < self._peak[channel] - 0.001)).sum())
            self._tops[channel] += int((flat & (top >= self._peak[channel])).sum())

    def result(self) -> dict[str, Any]:
        """``why`` and the figures behind it. ``reach`` is in Hz, ``drop`` in dB."""
        loud_run, share = 6, 0.5
        f = (np.arange(self.size // 2 // _BINS) + 0.5) * _BINS * self.rate / self.size
        nyquist = self.rate / 2

        def band(low: float, high: float) -> Any:
            return (f >= low) & (f < high)

        loudest = self._peak >= 0.5
        # Made of steps: few levels, or flat at other heights too.
        made = (self._levels.sum(1) < _STEPS_AT_LEAST) | (self._flats >= self._tops / 4)
        tops = int(self._tops[loudest & ~made].sum())
        out: dict[str, Any] = {
            "peak": round(float(self._peak.max()), 4),
            "tops": tops,
            "stepped": bool(tops < _CLIPPED_AT_LEAST <= self._tops[loudest].sum()),
        }
        power = np.concatenate(self._power) if self._power else np.zeros((0, len(f)), "f4")
        levels = 10 * np.log10(power + 1e-20)
        keep = levels[:, band(200, 5000)].max(1) > -80 if len(levels) else np.zeros(0, bool)
        seconds = keep.sum() * self.size / self.rate
        out["heard"] = round(float(seconds), 1)
        if seconds < SHORTEST:
            return {**out, "why": "too_quiet"}
        levels = levels[keep]
        average = 10 * np.log10(power[keep].mean(0) + 1e-20)
        drop = cut = 0.0
        for c in f[(f >= 9000) & (f <= nyquist - 500)]:
            step = np.median(average[band(c - 900, c - 150)]) - np.median(
                average[band(c + 250, c + 950)]
            )
            if step > drop:
                drop, cut = float(step), float(c)
        up = np.flatnonzero(average > max(_FLOOR + 10, average.max() - 100))
        out["reach"] = int(round(cut if drop >= 15 else f[up[-1]], -2))
        out["drop"] = round(drop, 1)
        if self.rate < 44100:
            return {**out, "why": "low_rate"}
        if drop >= 25 and cut >= 21000:
            return {**out, "why": "full"}
        if drop < 25:
            top = min(nyquist, 22050)
            # Ordinary converter roll-off at 21 kHz is not sound that fades.
            near_top = average[band(top - 3500, top - 1500)].min() > _FLOOR + 15
            full = (drop < 15 or cut >= 21000) and near_top
            return {**out, "why": "full" if full else "fades"}
        floor = np.median(levels[:, band(cut + 300, min(cut + 1500, nyquist - 100))], axis=1)[
            :, None
        ]
        below = levels[:, band(cut - 5000, cut - 150)]
        loud_bands = below > floor + 20
        busy = loud_bands.mean(0) >= share
        low = _runs((below < floor + 6) & busy[None, :], 4)
        loud = _runs(loud_bands, loud_run)
        n = below.shape[1]
        hit = np.zeros(len(below), bool)
        for gap in (0, 1, 2):
            k = n - (loud_run + gap + 4) + 1
            hit |= (loud[:, :k] & low[:, loud_run + gap : loud_run + gap + k]).any(1)
            hit |= (low[:, :k] & loud[:, 4 + gap : 4 + gap + k]).any(1)
        active = int(loud_bands.any(1).sum())
        out["gaps"] = round(float(hit.sum() / max(active, 1)), 4)
        # Gaps are described, never a sign: a narrower passage leaves the same ones.
        out["why"] = "gaps" if out["gaps"] >= 0.01 and hit.sum() >= 6 else "sharp"
        return out


def _measured(level: str, value: int, detail: dict[str, Any]) -> dict[str, Any]:
    return {"status": "measured", "level": level, "value": str(value), "detail": detail}


def _unknown(reason: str, detail: dict[str, Any]) -> dict[str, Any]:
    return {"status": "unknown", "reason": reason, "detail": detail}


def readings(found: dict[str, Any], *, lossless: bool) -> dict[str, dict[str, Any]]:
    """What :meth:`Listener.result` means for each measure, as it is stored.

    ``transcode`` is given whatever the file is: the caller asks for it only where
    the file is lossless.
    """
    why, heard = found["why"], {"heard": found["heard"]}

    if why == "too_quiet":
        bandwidth = _unknown("too_quiet", dict(heard))
    else:
        bandwidth = _measured("reading", found["reach"], heard | {"drop": found["drop"]})

    tops, peak = found["tops"], found["peak"]
    clipped = heard | {"peak": peak, "flat_peaks": tops}
    if tops >= _CLIPPED_AT_LEAST:
        clipping = _measured("sign", tops, clipped)
    elif found["stepped"]:
        clipping = _unknown("made_of_steps", clipped)
    elif not lossless and peak >= _HIDDEN_PEAK:
        clipping = _unknown("hidden_by_codec", clipped)
    else:
        clipping = _measured("none", tops, clipped)

    seen = heard | {name: found[name] for name in ("drop", "gaps") if name in found}
    if "reach" in found:
        seen["stops_at"] = found["reach"]
    if why == "full":
        transcode = _measured("none", found["reach"], seen)
    else:
        named = {"gaps": "stops_with_gaps", "sharp": "stops_sharply"}
        transcode = _unknown(named.get(why, why), seen)

    return {"bandwidth": bandwidth, "clipping": clipping, "transcode": transcode}
