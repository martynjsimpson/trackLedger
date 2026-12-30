"""Tempo and key of up to six minutes of mono audio. Pure: samples in, readings out.

The method behind the figures in ADR-0101 and ADR-0102. Changing any number here
is a new version of the method.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

__all__ = [
    "KEYS",
    "METHODS",
    "RATE",
    "Key",
    "Tempo",
    "camelot",
    "key",
    "key_level",
    "onsets",
    "open_key",
    "relative",
    "tempo",
    "tempo_level",
    "tempo_value",
]

RATE: Final = 11_025
#: ``(algorithm, version)`` of each measure, versioned apart.
METHODS: Final[dict[str, tuple[str, str]]] = {"tempo": ("tl-tempo", "1"), "key": ("tl-key", "1")}
#: Standard spelling, C to B then Cm to Bm. The tag holds these and nothing else.
KEYS: Final = (
    "C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B",
    "Cm", "C#m", "Dm", "Ebm", "Em", "Fm", "F#m", "Gm", "G#m", "Am", "Bbm", "Bm",
)  # fmt: skip

_HOP, _WIN, _BANDS = 128, 512, 40
_KEY_WIN, _KEY_HOP, _KEY_BINS = 8192, 4096, 1500
_FPS = RATE / _HOP
_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

_Floats = NDArray[Any]


@dataclass(frozen=True, slots=True)
class Tempo:
    bpm: float
    strength: float
    agree: float


@dataclass(frozen=True, slots=True)
class Key:
    index: int
    clarity: float


def _bank() -> _Floats:
    f = np.fft.rfftfreq(_WIN, 1 / RATE)
    edges = np.geomspace(30, 5400, _BANDS + 1)
    bank = np.zeros((_BANDS, len(f)), "f4")
    for i in range(_BANDS):
        m = (f >= edges[i]) & (f < edges[i + 1])
        if not m.any():
            m[np.argmin(abs(f - edges[i]))] = True
        bank[i, m] = 1 / m.sum()
    return bank


def onsets(x: _Floats) -> _Floats:
    """Mean rise in log energy, one value for every hop. ``x`` is float32 in -1..1."""
    if len(x) < _WIN:
        return np.zeros(0)
    bank, w = _bank(), np.hanning(_WIN).astype("f4")
    frames = np.lib.stride_tricks.sliding_window_view(x, _WIN)[::_HOP]
    out: list[_Floats] = []
    prev: _Floats | None = None
    for s in range(0, len(frames), 1722):
        m = np.log1p(
            1000 * np.abs(np.fft.rfft(frames[s : s + 1722] * w, axis=1)).astype("f4") @ bank.T
        )
        prev = m[:1] if prev is None else prev
        out.append(np.maximum(np.diff(np.concatenate([prev, m]), axis=0), 0).mean(1))
        prev = m[-1:]
    return np.concatenate(out)


def tempo(o: _Floats) -> Tempo | None:
    """The tempo of an onset curve, or None where there is too little of it."""
    if len(o) < _FPS * 12 or o.max() <= 1e-6:
        return None
    k = int(_FPS * 0.4)
    o = np.maximum(o - np.convolve(o, np.ones(k) / k, "same"), 0)
    span = int(_FPS * 12)
    lags = int(_FPS * 60 / 40 * 2) + 4
    found: list[_Floats] = []
    for s in range(0, len(o) - span + 1, span // 2):
        y = o[s : s + span]
        y = y - y.mean()
        ac = np.fft.irfft(np.abs(np.fft.rfft(y, 2 * span)) ** 2)[:lags] / np.arange(
            span, span - lags, -1
        )
        if ac[0] > 0:
            found.append(ac / ac[0])
    if not found:
        return None
    every = np.array(found)
    mean = every.mean(0)
    c = np.arange(60, 200, 0.1)

    def at(a: _Floats, b: Any) -> Any:
        return np.interp(_FPS * 60 / b, np.arange(len(a)), a)

    prior = np.exp(-0.5 * (np.log2(c / 125) / 0.9) ** 2)

    def best(a: _Floats) -> Any:
        return c[np.argmax((at(a, c) + 0.5 * at(a, c / 2) + 0.25 * at(a, c * 2)) * prior)]

    b0 = best(mean)
    t = np.arange(len(o)) / _FPS
    z = o - o.mean()

    def comb(bs: _Floats) -> _Floats:
        r = np.zeros(len(bs))
        for h in (1, 2, 4):
            r += np.abs(np.array([np.exp(-2j * np.pi * b / 60 * h * t) @ z for b in bs]))
        return r

    g = np.arange(b0 * 0.985, b0 * 1.015, 0.05)
    b1 = g[np.argmax(comb(g))]
    g = np.arange(b1 - 0.06, b1 + 0.06, 0.005)
    b = float(g[np.argmax(comb(g))])
    agree = float(np.mean([abs(best(a) / b - 1) < 0.03 for a in every]))
    return Tempo(round(b, 2), round(max(0.0, float(at(mean, b))), 3), round(agree, 2))


def key(x: _Floats) -> Key | None:
    """Our own estimate of the key, which the key program's is checked against."""
    if len(x) < _KEY_WIN * 5:
        return None
    w = np.hanning(_KEY_WIN).astype("f4")
    lo, hi = np.searchsorted(np.arange(_KEY_BINS) * RATE / _KEY_WIN, [50, 1900])
    frames = np.lib.stride_tricks.sliding_window_view(x, _KEY_WIN)[::_KEY_HOP]
    bins = np.arange(lo, hi)
    weight = np.minimum(1, bins * RATE / _KEY_WIN / 100)
    peaks: list[_Floats] = []
    notes: list[_Floats] = []
    top = 0.0
    for s in range(0, len(frames), 64):
        p = np.abs(np.fft.rfft(frames[s : s + 64] * w, axis=1)).astype("f4")[:, lo - 1 : hi + 1]
        mid = p[:, 1:-1]
        top = max(top, float(p.max()))
        pk = np.where((mid > p[:, :-2]) & (mid >= p[:, 2:]), mid, 0)
        left, right, m = np.log(p[:, :-2] + 1e-9), np.log(p[:, 2:] + 1e-9), np.log(mid + 1e-9)
        d = np.clip(0.5 * (left - right) / np.minimum(left - 2 * m + right, -1e-6), -0.5, 0.5)
        pk = np.where(pk > 0.02 * pk.max(1, keepdims=True), np.log1p(pk), 0) * weight
        i = np.nonzero(pk)
        peaks.append(pk[i])
        notes.append((69 + 12 * np.log2((bins[None] + d) * RATE / _KEY_WIN / 440))[i])
    if top <= 1e-3:
        return None
    pk, mi = np.concatenate(peaks), np.concatenate(notes)
    if not len(pk):
        return None
    tune = np.angle((pk * np.exp(2j * np.pi * mi)).sum()) / 2 / np.pi
    chroma = np.bincount(np.round(mi - tune).astype(int) % 12, weights=pk, minlength=12)
    scores = [np.corrcoef(chroma, np.roll(p, t))[0, 1] for p in (_MAJOR, _MINOR) for t in range(12)]
    if not np.isfinite(scores).all():
        return None
    best = int(np.argmax(scores))
    return Key(best, round(float(scores[best]), 3))


def tempo_level(t: Tempo | None) -> str:
    if t is None or t.strength < 0.5 or t.agree < 0.6:
        return "unknown"
    return "clear" if 95 <= t.bpm <= 135 else "check"


def key_level(own: Key | None, found: str | None) -> str:
    if own is None or found is None or own.clarity < 0.55:
        return "unknown"
    return "clear" if KEYS[own.index] == found else "check"


def tempo_value(bpm: float) -> str:
    """As a tag holds it: a whole number if within 0.05 of one."""
    whole = round(bpm)
    return str(whole) if abs(bpm - whole) <= 0.05 else f"{bpm:.2f}".rstrip("0")


def relative(i: int) -> int:
    """The relative minor or major of a key."""
    return (i + 9) % 12 + 12 if i < 12 else (i - 12 + 3) % 12


def camelot(i: int) -> str:
    return f"{(i * 7 + 7) % 12 + 1}B" if i < 12 else f"{((i - 12) * 7 + 4) % 12 + 1}A"


def open_key(i: int) -> str:
    return f"{(i * 7) % 12 + 1}d" if i < 12 else f"{((i - 12) * 7 + 9) % 12 + 1}m"
