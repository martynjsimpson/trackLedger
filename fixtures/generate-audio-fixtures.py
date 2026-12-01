#!/usr/bin/env python3
"""Regenerate the synthetic FLAC and M4A fixtures (release 0.2.5).

**A developer tool, not part of the build.** The fixtures it writes are
committed, so a fresh clone and every CI run already have them; this script
exists so they can be reproduced and reviewed rather than being bytes nobody
can account for.

Everything it produces is generated: a sine tone from ffmpeg's own synthesiser
and solid-colour images from Pillow. No real audio and no copyrighted content,
per `fixtures/README.md`.

Requires ffmpeg on PATH, plus the backend's own dependencies (mutagen, Pillow):

    cd backend && uv run ../fixtures/generate-audio-fixtures.py

What it deliberately creates, and why each one is here:

- **FLAC 16-bit, richly tagged** — repeated ``ARTIST`` fields, a custom field,
  and two PICTURE blocks with different picture types. Repeats and custom
  fields are the FLAC equivalent of the awkward ID3 frames that broke the
  owner's first scan.
- **FLAC 24-bit, untagged** — bit depth is recorded for lossless codecs, and an
  untagged file must not be an error.
- **FLAC with an uppercase extension** — a library assembled over twenty years
  has them, and treating them as unsupported would be a silent omission.
- **M4A/AAC** — standard atoms, a ``trkn`` tuple, a freeform atom and two
  ``covr`` entries of different formats.
- **M4A/ALAC** — the same container, the opposite quality story. The pair is
  what proves container and codec are recorded separately.
- **A WAV with a `.flac` extension** — a misleading extension must produce a
  recorded error, never a trusted parse.
- **A truncated FLAC** — a malformed supported format.
- **An MP3 and a FLAC carrying byte-identical artwork** — proves the asset
  store deduplicates across formats, which it does by content hash.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
from pathlib import Path

MUSIC = Path(__file__).resolve().parent / "music"
LOSSLESS = MUSIC / "Synthetic Artist" / "Lossless Album"
MP4_ALBUM = MUSIC / "Synthetic Artist" / "MP4 Album"
VARIOUS = MUSIC / "Various"


def ffmpeg(*args: str) -> None:
    """Run ffmpeg quietly, failing loudly."""
    subprocess.run(  # noqa: S603 - fixed executable, no shell, literal arguments
        ["ffmpeg", "-nostdin", "-y", "-v", "error", *args],
        check=True,
    )


def tone(
    target: Path,
    *,
    seconds: float,
    frequency: int,
    codec: list[str],
    muxer: str | None = None,
) -> None:
    """Write a generated sine tone to ``target``.

    ``muxer`` forces the output container, which matters for exactly one
    fixture: ffmpeg infers the format from the extension, so writing WAV bytes
    to a `.flac` name has to be asked for explicitly.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(
        "-f", "lavfi",
        "-i", f"sine=frequency={frequency}:duration={seconds}:sample_rate=44100",
        "-ac", "2", *codec, *(["-f", muxer] if muxer else []), str(target),
    )


def image(colour: tuple[int, int, int], fmt: str, size: int = 24) -> bytes:
    """A tiny solid-colour image. Small on purpose: these are checked in."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (size, size), colour).save(buffer, format=fmt)
    return buffer.getvalue()


def main() -> int:
    if shutil.which("ffmpeg") is None:
        print("ffmpeg is not on PATH; cannot regenerate the audio fixtures.", file=sys.stderr)
        return 2

    from mutagen.flac import FLAC, Picture
    from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1
    from mutagen.mp4 import MP4, AtomDataType, MP4Cover, MP4FreeForm

    front = image((20, 80, 160), "PNG")
    back = image((160, 60, 20), "JPEG")
    #: The one image that must appear in two different formats, so the asset
    #: store's cross-format deduplication is exercised by real files.
    shared = image((40, 140, 90), "JPEG", size=32)

    # -- FLAC ------------------------------------------------------------
    tagged = LOSSLESS / "01 - Lossless Tone.flac"
    tone(tagged, seconds=1, frequency=440, codec=["-c:a", "flac"])
    audio = FLAC(tagged)
    # Repeated field, not a single joined value: two ARTIST entries means two
    # artists, and the catalogue must preserve both.
    audio["ARTIST"] = ["Synthetic Artist", "Guest Collaborator"]
    audio["TITLE"] = ["Lossless Tone"]
    audio["ALBUM"] = ["Lossless Album"]
    audio["ALBUMARTIST"] = ["Synthetic Artist"]
    audio["DATE"] = ["2026"]
    audio["TRACKNUMBER"] = ["1"]
    audio["GENRE"] = ["Test Tone"]
    audio["BPM"] = ["128"]
    audio["INITIALKEY"] = ["8A"]
    # A field no standard defines. A DJ's library is full of these.
    audio["REKORDBOX_CUE"] = ["0.000;hot;red"]
    for picture_type, mime, data, description in (
        (3, "image/png", front, "front cover"),
        (4, "image/jpeg", back, "back cover"),
    ):
        picture = Picture()
        picture.type = picture_type
        picture.mime = mime
        picture.desc = description
        picture.data = data
        audio.add_picture(picture)
    audio.save()

    untagged = LOSSLESS / "02 - High Resolution.flac"
    tone(untagged, seconds=0.3, frequency=880, codec=["-c:a", "flac", "-sample_fmt", "s32"])

    upper = LOSSLESS / "03 - Upper Case.FLAC"
    tone(upper, seconds=1, frequency=660, codec=["-c:a", "flac"])

    # -- M4A -------------------------------------------------------------
    aac = MP4_ALBUM / "01 - Lossy Tone.m4a"
    tone(aac, seconds=1, frequency=440, codec=["-c:a", "aac", "-b:a", "128k"])
    mp4 = MP4(aac)
    mp4["\xa9nam"] = ["Lossy Tone"]
    mp4["\xa9ART"] = ["Synthetic Artist", "Guest Collaborator"]
    mp4["\xa9alb"] = ["MP4 Album"]
    mp4["aART"] = ["Synthetic Artist"]
    mp4["\xa9day"] = ["2026"]
    mp4["\xa9gen"] = ["Test Tone"]
    mp4["trkn"] = [(1, 2)]
    mp4["disk"] = [(1, 1)]
    mp4["tmpo"] = [128]
    mp4["----:com.apple.iTunes:initialkey"] = [MP4FreeForm(b"8A", AtomDataType.UTF8)]
    mp4["covr"] = [
        MP4Cover(front, imageformat=MP4Cover.FORMAT_PNG),
        MP4Cover(back, imageformat=MP4Cover.FORMAT_JPEG),
    ]
    mp4.save()

    alac = MP4_ALBUM / "02 - Apple Lossless.m4a"
    tone(alac, seconds=1, frequency=880, codec=["-c:a", "alac"])
    mp4 = MP4(alac)
    mp4["\xa9nam"] = ["Apple Lossless"]
    mp4["\xa9ART"] = ["Synthetic Artist"]
    mp4["\xa9alb"] = ["MP4 Album"]
    mp4["trkn"] = [(2, 2)]
    mp4.save()

    # -- cross-format artwork --------------------------------------------
    # The same image bytes embedded in two containers. The asset store is
    # content-addressed, so these must resolve to one asset.
    shared_flac = VARIOUS / "shared-artwork.flac"
    tone(shared_flac, seconds=1, frequency=520, codec=["-c:a", "flac"])
    audio = FLAC(shared_flac)
    audio["ARTIST"] = ["Shared Artwork"]
    audio["TITLE"] = ["Lossless Copy"]
    picture = Picture()
    picture.type = 3
    picture.mime = "image/jpeg"
    picture.desc = "shared"
    picture.data = shared
    audio.add_picture(picture)
    audio.save()

    shared_mp3 = VARIOUS / "shared-artwork.mp3"
    tone(shared_mp3, seconds=1, frequency=520, codec=["-c:a", "libmp3lame", "-b:a", "192k"])
    tags = ID3()
    tags.add(TPE1(encoding=3, text=["Shared Artwork"]))
    tags.add(TIT2(encoding=3, text=["Lossy Copy"]))
    tags.add(TALB(encoding=3, text=["Various"]))
    tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="shared", data=shared))
    tags.save(shared_mp3)

    # -- deliberately broken --------------------------------------------
    # A WAV wearing a .flac extension. The extension decides which reader is
    # asked; the reader decides what the file actually is.
    liar = VARIOUS / "not-really-a-flac.flac"
    tone(liar, seconds=0.1, frequency=300, codec=["-c:a", "pcm_s16le"], muxer="wav")

    truncated = VARIOUS / "truncated.flac"
    truncated.write_bytes(tagged.read_bytes()[:512])

    print("Regenerated:")
    for path in sorted(MUSIC.rglob("*")):
        if path.is_file() and path.suffix.lower() in {".flac", ".m4a"} or path.name.startswith(
            "shared-artwork"
        ):
            print(f"  {path.relative_to(MUSIC)}  {path.stat().st_size:,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
