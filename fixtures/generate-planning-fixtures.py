#!/usr/bin/env python3
"""Regenerate the synthetic policy-simulation fixtures (release 0.4).

    cd backend && uv run ../fixtures/generate-planning-fixtures.py

Needs ffmpeg plus the backend's dependencies. Three copies of one synthesised
signal, differing only in their ID3 tags, so they share an audio payload while
each lacks or disputes something another has. kept.mp3 has the most weighted
metadata, which is what makes the ranking choose it. Expected results are in
planning/README.md.
"""

from __future__ import annotations

import io
import shutil
import subprocess
from pathlib import Path

from mutagen.id3 import APIC, ID3, TALB, TBPM, TCON, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK
from PIL import Image

TARGET = Path(__file__).resolve().parent / "planning" / "Blanks"
COMMON = {TPE1: "Synthetic Planner", TIT2: "Blanks"}

FILES: dict[str, dict[type, str]] = {
    "kept.mp3": COMMON | {TALB: "Gaps", TPE2: "Synthetic Planner", TRCK: "2", TPOS: "1"},
    "donor-house.mp3": COMMON | {TDRC: "2001", TCON: "House", TBPM: "124"},
    "donor-techno.mp3": COMMON | {TCON: "Techno"},
}
COVERS = {"donor-house.mp3"}


def cover() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (40, 120, 90)).save(buffer, format="PNG")
    return buffer.getvalue()


def main() -> None:
    TARGET.mkdir(parents=True, exist_ok=True)
    master = TARGET / "master.mp3"
    subprocess.run(  # noqa: S603
        [
            shutil.which("ffmpeg") or "ffmpeg",
            "-v", "error", "-y",
            "-f", "lavfi",
            "-i", "aevalsrc=0.4*sin(2*PI*(523*t+23*t*t)):s=11025:d=6",
            "-ac", "1", "-b:a", "32k",
            "-map_metadata", "-1", "-id3v2_version", "0", "-write_id3v1", "0",
            "-write_xing", "0",
            str(master),
        ],
        check=True,
    )  # fmt: skip
    payload = master.read_bytes()
    master.unlink()
    for name, frames in FILES.items():
        path = TARGET / name
        path.write_bytes(payload)
        tags = ID3()
        for frame, value in frames.items():
            tags.add(frame(encoding=3, text=value))
        if name in COVERS:
            tags.add(APIC(encoding=3, mime="image/png", type=3, desc="", data=cover()))
        tags.save(path, v2_version=4, padding=lambda _info: 0)
        if path.stat().st_size >= 256 * 1024:
            raise SystemExit(f"{name} is over the fixture size ceiling")


if __name__ == "__main__":
    main()
