#!/usr/bin/env python3
"""Regenerate the full-length-fingerprint fixtures (WORK-027, ADR-0025).

**A developer tool, not part of the build.** The output is committed, so a fresh
clone and every CI run already have it; this exists so the bytes are accountable.
Everything is synthesised by ffmpeg's own ``aevalsrc``. No real audio, no
copyrighted content, per ``fixtures/README.md``.

    cd fixtures && python3 generate-long-fixtures.py

Needs only ffmpeg (with libmp3lame) and ``fpcalc`` on the PATH.

## Why these exist

Every other audio fixture is a short tone of a few seconds to 14 seconds, whose
Chromaprint fingerprint is a few hundred characters. A real track's is about ten
thousand, and PostgreSQL's btree tuple limit is 2704 bytes, so every track over
roughly half a minute failed the analysis batch insert on the owner's NAS while
CI stayed green. These are 60 seconds long, which yields about 5 KB serialized:
comfortably over the limit, comfortably inside the 120 second analysis window
(so the stored fingerprint is the whole thing, not a prefix).

## What it took to get there

**The obvious source is degenerate.** ``sine=440,aeval=val(0)*random(1)`` yields
463 sub-fingerprints that are all the *same value*: a tone with noise has flat
chroma. It reaches the size but proves nothing about comparison, and would make
every pair of fixtures identical. These sources are frequency sweeps with an
amplitude-modulated second voice, which gives 457 distinct values in 463.

**The size ceiling forced a lossy encoding.** CI refuses fixture audio over
256 KiB. 60 seconds of this signal is 355 to 580 KB as FLAC at any rate or
amplitude tried, so these are mono MP3 at 11,025 Hz (Chromaprint's own internal
rate, so nothing is lost to resampling): about 180 KB at 24 kbps. Chromaprint
decodes MP3 as readily as FLAC and the fingerprint is the same length.

``-bitexact`` and stripped metadata keep the output free of encoder version
strings. LAME itself can still differ between versions; if these are
regenerated, the golden score in ``backend/tests/test_long_fingerprint.py`` has
to be re-measured rather than assumed.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent / "long-audio"
RATE = 11025
SECONDS = 60
LIMIT = 256 * 1024

#: Two unrelated recordings. Different centre frequencies, sweep rates and
#: second voices, so they do not share chroma.
SOURCES = {
    "a": (
        "0.4*sin(2*PI*(300+200*sin(2*PI*0.13*t)+150*sin(2*PI*0.031*t*t/10))*t)"
        "+0.3*sin(2*PI*(900+400*sin(2*PI*0.07*t))*t)*(0.5+0.5*sin(2*PI*0.5*t))"
    ),
    "b": (
        "0.4*sin(2*PI*(520+260*sin(2*PI*0.21*t)+90*sin(2*PI*0.017*t*t/10))*t)"
        "+0.3*sin(2*PI*(1300+300*sin(2*PI*0.11*t))*t)*(0.5+0.5*sin(2*PI*0.37*t))"
    ),
}

#: (relative path, source, MP3 bitrate)
FILES = (
    ("Full Length/original.mp3", "a", "24k"),
    ("Full Length/same-recording-re-encoded.mp3", "a", "32k"),
    ("Full Length/unrelated.mp3", "b", "24k"),
)


def render(source: str, bitrate: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-y",
        "-f", "lavfi", "-i", f"aevalsrc='{SOURCES[source]}':s={RATE}:d={SECONDS}",
        "-ac", "1", "-map_metadata", "-1", "-fflags", "+bitexact",
        "-flags:a", "+bitexact", "-c:a", "libmp3lame", "-b:a", bitrate, str(target),
    ]  # fmt: skip
    subprocess.run(command, check=True, timeout=120)


def fingerprint(path: Path) -> list[int]:
    out = subprocess.run(
        ["fpcalc", "-raw", "-length", "120", str(path)],
        check=True, capture_output=True, text=True, timeout=60,
    ).stdout  # fmt: skip
    line = next(item for item in out.splitlines() if item.startswith("FINGERPRINT="))
    return [int(value) for value in line.split("=", 1)[1].split(",")]


def main() -> int:
    failed = False
    for relative, source, bitrate in FILES:
        target = OUT / relative
        render(source, bitrate, target)
        values = fingerprint(target)
        serialized = len(",".join(str(value) for value in values))
        size = target.stat().st_size
        print(f"{relative}: {size} bytes, {len(values)} sub-fingerprints, {serialized} chars")
        if size > LIMIT or serialized <= 2704 or len(set(values)) < len(values) // 2:
            print("  ^ outside the constraints this fixture exists to meet", file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
