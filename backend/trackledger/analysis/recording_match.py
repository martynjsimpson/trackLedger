"""Full-track comparison for opt-in recording verdicts.

Use a sample alignment and short-window agreement through both fades. This is
a deliberately conservative second pass for candidates already discovered.
"""

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from trackledger.config import Settings
from trackledger.media.resolution import MediaUnavailable, ResolvedFile

RATE = 22050
WINDOW = RATE // 10
MAX_SECONDS = 1200


class VerificationError(Exception):
    """Full-track comparison could not measure this revision."""


class RecordingRules(BaseModel):
    audio: bool = False
    tags: bool = False
    similarity: float = Field(default=0.99, ge=0.90, le=1)
    coverage: float = Field(default=0.99, ge=0.9, le=1)
    duration: float = Field(default=0.25, ge=0, le=5)
    leading: float = Field(default=2, ge=0, le=10)
    trailing: float = Field(default=2, ge=0, le=10)


def decode(
    source: ResolvedFile, dest: Path, settings: Settings, checkpoint: Callable[[], None]
) -> None:
    with (
        os.fdopen(os.open(source.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file,
        dest.open("wb") as out,
    ):

        def validate() -> None:
            stat = os.fstat(file.fileno())
            if not os.path.samestat(stat, source.stat_result) or (
                stat.st_size,
                stat.st_mtime_ns,
            ) != (source.size_bytes, source.mtime_ns):
                raise MediaUnavailable("changed_on_disk")

        validate()
        args = [
            settings.ffmpeg_path,
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov" if source.container == "mp4" else source.container,
            "-i",
            f"/dev/fd/{file.fileno()}",
            "-map",
            "0:a:0",
            "-t",
            str(MAX_SECONDS + 1),
            "-ar",
            str(RATE),
            "-ac",
            "2",
            "-f",
            "s16le",
            "-",
        ]
        with subprocess.Popen(  # noqa: S603 - pinned descriptor and fixed demuxer
            args, stdout=out, stderr=subprocess.DEVNULL, pass_fds=(file.fileno(),)
        ) as proc:
            deadline = time.monotonic() + settings.peaks_decode_timeout_seconds
            try:
                while True:
                    checkpoint()
                    try:
                        status = proc.wait(timeout=3)
                        break
                    except subprocess.TimeoutExpired:
                        if time.monotonic() >= deadline:
                            raise VerificationError("decode timeout") from None
            finally:
                if proc.poll() is None:
                    proc.kill()
            if status or not 0 < out.tell() <= MAX_SECONDS * RATE * 4:
                raise VerificationError("full track unavailable or exceeds 20 minutes")
        validate()


def measure(left: Any, right: Any) -> dict[str, Any]:
    """Compare stereo int16 samples. Only near-digital silence counts as padding."""
    tracks = []
    pads = []
    for data in (left, right):
        start, end = len(data), 0
        for offset in range(0, len(data), RATE * 10):
            part = data[offset : offset + RATE * 10]
            audible = np.flatnonzero(np.any((part > 3) | (part < -3), axis=1))
            if len(audible):
                start = min(start, offset + int(audible[0]))
                end = offset + int(audible[-1]) + 1
        if end - start < RATE:
            return {"reason": "Insufficient audible material"}
        tracks.append(data[start:end])
        pads.append((start, len(data) - end))
    a, b = tracks
    n = min(len(a), len(b), 4 * RATE)
    if n < RATE:
        return {"reason": "Recording too short for alignment"}
    # Anchor on an energetic passage, including recordings with a very quiet opening.
    probe = a[: min(len(a), 30 * RATE) : 10].astype(float)
    pivot = int(np.argmax(np.max(np.abs(probe), axis=1))) * 10
    pivot = max(0, min(pivot - n // 2, len(a) - n, len(b) - n))
    radius = RATE // 4
    lo = max(0, pivot - radius)
    hi = min(len(b), pivot + n + radius)
    anchor = a[pivot : pivot + n].astype(float)
    channel = int(np.argmax(np.sum(anchor * anchor, axis=0)))
    target = b[lo:hi, channel].astype(float)
    fft_len = 1 << (len(target) + n - 1).bit_length()
    cross = np.fft.irfft(
        np.fft.rfft(target, fft_len) * np.fft.rfft(anchor[::-1, channel], fft_len), fft_len
    )
    energy = np.concatenate(([0.0], np.cumsum(target * target)))
    norms = np.sqrt(np.maximum(1.0, energy[n:] - energy[:-n]))
    shift = int(np.argmax(cross[n - 1 : len(target)] / norms)) + lo - pivot
    ai, bi = max(0, -shift), max(0, shift)
    length = min(len(a) - ai, len(b) - bi)
    delta = abs(len(a) - len(b)) / RATE
    # Unaligned sound at either boundary is evidence of an edit. Allow only a
    # short, very quiet encoder transient, even when the duration tolerance is loose.
    extras = (a[:ai], b[:bi], a[ai + length :], b[bi + length :])
    boundary_ok = all(
        len(part) <= RATE // 20 and (not len(part) or np.max(np.abs(part.astype(float))) <= 32)
        for part in extras
    )
    scores = []
    for offset in range(0, length, WINDOW * 100):
        size = min(length - offset, WINDOW * 100)
        x = a[ai + offset : ai + offset + size].astype(float)
        y = b[bi + offset : bi + offset + size].astype(float)
        pad = (-size) % WINDOW
        if pad:
            x = np.pad(x, ((0, pad), (0, 0)))
            y = np.pad(y, ((0, pad), (0, 0)))
        x = x.reshape(-1, WINDOW, 2)
        y = y.reshape(-1, WINDOW, 2)
        # Relative waveform error preserves both timing and level through a fade.
        energy = np.maximum(np.sum(x * x, axis=(1, 2)), np.sum(y * y, axis=(1, 2)))
        error = np.sum((x - y) ** 2, axis=(1, 2))
        scores.extend(np.clip(1 - error / np.maximum(energy, 1), 0, 1).tolist())
    values = np.asarray(scores)
    worst = int(np.argmin(values))
    return {
        "score": float(values.mean()),
        "coverage": float(np.mean(values >= 0.90)) * length / max(len(a), len(b)),
        "weakest": float(values[worst]),
        "opening_score": float(values[:30].min()),
        "ending_score": float(values[-30:].min()),
        "weakest_at": (worst * WINDOW + ai + pads[0][0]) / RATE,
        "weakest_b_at": (worst * WINDOW + bi + pads[1][0]) / RATE,
        "boundary_ok": boundary_ok,
        "duration": delta,
        "leading": abs(pads[0][0] - pads[1][0]) / RATE,
        "trailing": abs(pads[0][1] - pads[1][1]) / RATE,
    }


def evaluate(
    rules: RecordingRules, measurement: dict[str, Any], *, audio: bool, tags: bool
) -> tuple[str | None, str]:
    method = (
        "Audio"
        if audio and rules.audio
        else "Tags and verified audio"
        if tags and rules.tags
        else None
    )
    if not method:
        return None, "No enabled rule matches the candidate evidence"
    if "score" not in measurement:
        return None, measurement.get("reason", "Full-track audio verification pending")
    for key, limit in (
        ("leading", rules.leading),
        ("trailing", rules.trailing),
        ("duration", rules.duration),
    ):
        if measurement[key] > limit:
            return (
                None,
                f"{key.capitalize()} difference {measurement[key]:.3f} s exceeds {limit:g} s",
            )
    if not measurement["boundary_ok"] or measurement["weakest"] < 0.88:
        return None, f"Audio differs near {measurement['weakest_at']:.1f} s" if measurement[
            "boundary_ok"
        ] else "Unmatched audio at the opening or ending"
    for section in ("opening", "ending"):
        score = measurement.get(f"{section}_score", measurement["weakest"])
        if score < rules.similarity:
            return None, f"The {section} agrees by {score:.2%}, below {rules.similarity:.2%}"
    for key, limit in (("score", rules.similarity), ("coverage", rules.coverage)):
        if measurement[key] < limit:
            return None, f"{key.capitalize()} {measurement[key]:.2%} is below {limit:.2%}"
    return method, f"{method} rule · {measurement['score']:.2%} full-track agreement"
