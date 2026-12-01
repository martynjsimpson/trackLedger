#!/usr/bin/env python3
"""Regenerate the synthetic duplicate-analysis fixtures (release 0.3).

**A developer tool, not part of the build.** The fixtures it writes are
committed, so a fresh clone and every CI run already have them; this exists so
they can be reproduced and reviewed rather than being bytes nobody can account
for.

Everything is generated: tones and sweeps from ffmpeg's own synthesisers, and
solid-colour images from Pillow. No real audio and no copyrighted content, per
`fixtures/README.md`.

    cd backend && uv run ../fixtures/generate-duplicate-fixtures.py

Three constraints shaped these files, and they pull against each other.

**They must be small.** CI refuses any committed fixture audio over 256 KiB, on
the reasoning that a real track is megabytes and a size ceiling catches one
committed by mistake. So the source material is 8 seconds of mono audio at
22,050 Hz.

**They must still fingerprint usefully.** Chromaprint resamples to 11,025 Hz
mono internally, so a low source rate costs nothing — but a *pure tone* is
useless. Probing showed a 6-second 440 Hz sine produces the same
sub-fingerprint 302 times over, which makes every tone fixture identical to
every other and tests nothing. The source here is therefore three sweeping
tones with vibrato and a tremolo envelope: smoothly varying chroma that
compresses well enough to fit the size limit, which pink noise does not.

**They must cover the classifications, not just the mechanisms.** The hard
cases in a real library are not "two identical files" — they are a radio edit
against an extended mix, two mixes that share an introduction, and the same
title on two genuinely different recordings. Those are generated deliberately,
and `fixtures/music/Duplicates/README.md` records what each one is expected to
be classified as, so a change in behaviour shows up as a failing expectation
rather than as a number nobody checks.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
from pathlib import Path

MUSIC = Path(__file__).resolve().parent / "music"
ROOT = MUSIC / "Duplicates"

#: Mono, 22,050 Hz, 8 seconds. See the module docstring: this is the largest
#: source that keeps a FLAC of it under the 256 KiB fixture ceiling.
RATE = 22050
SECONDS = 8

#: Each fixture family gets its own "recording", so the families are
#: independent. This was not the first design and the first design was wrong:
#: generating everything from one master made every family identical to every
#: other, so "the same title on two different recordings" shared a payload hash
#: with "two copies with different tags" and neither fixture tested what it was
#: for.
#:
#: Each source is three sweeping tones with vibrato, seeded from its index, so
#: the chroma varies continuously along the track — which is what a fingerprint
#: needs in order to mean anything, and what a plain sine tone conspicuously
#: fails to provide.
def source_expression(index: int) -> str:
    """An ffmpeg filter producing recording number ``index``."""
    base = 150 + index * 23
    return (
        "aevalsrc="
        f"'0.34*sin(2*PI*({base}+{38 + index * 7}*sin(2*PI*t/{2.1 + index * 0.4:.1f}))*t)"
        f"+0.26*sin(2*PI*({base * 2 + 11}+{31 + index * 5}*sin(2*PI*t/{3.3 + index * 0.3:.1f}))*t)"
        f"+0.17*sin(2*PI*({base * 3 + 29}+{73 + index * 11}*sin(2*PI*t/{4.7 + index * 0.5:.1f}))*t)'"
        f":duration={SECONDS}:s={RATE}"
    )


#: Which recording each fixture family is built from. Named rather than
#: numbered at the call sites, so a family cannot quietly start sharing audio
#: with another one.
FAMILIES: dict[str, int] = {
    "exact": 1,
    "same_tags": 2,
    "same_pcm": 3,
    "reencoded": 4,
    "versions": 5,
    "chain_a": 6,
    "chain_c": 7,
    "same_title_one": 8,
    "same_title_two": 9,
    "compilation": 10,
    "quality_floor": 11,
    "quality_tags": 12,
}

#: Applied to every generated source, so each one has a varying envelope rather
#: than a constant level. A fingerprint of constant-level audio is far less
#: distinctive than one of audio that moves.
SHAPE = "tremolo=f=0.7:d=0.5,aformat=sample_fmts=s16:channel_layouts=mono"


def ffmpeg(*args: str) -> None:
    """Run ffmpeg quietly, failing loudly."""
    subprocess.run(  # noqa: S603 - fixed executable, no shell, literal arguments
        ["ffmpeg", "-nostdin", "-y", "-v", "error", *args],
        check=True,
    )


def source(family: str, target: Path, *, filters: str = "") -> None:
    """Write one family's generated recording to ``target`` as FLAC."""
    target.parent.mkdir(parents=True, exist_ok=True)
    chain = SHAPE if not filters else f"{SHAPE},{filters}"
    ffmpeg(
        "-f", "lavfi",
        "-i", source_expression(FAMILIES[family]),
        "-af", chain,
        "-c:a", "flac",
        str(target),
    )


def transcode(src: Path, target: Path, *codec: str, trim: float | None = None) -> None:
    """Re-encode ``src`` into ``target``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    args = ["-i", str(src)]
    if trim is not None:
        args += ["-t", f"{trim}"]
    ffmpeg(*args, *codec, str(target))


def concat(parts: list[Path], target: Path) -> None:
    """Join ``parts`` into ``target``, re-encoding to FLAC."""
    target.parent.mkdir(parents=True, exist_ok=True)
    listing = target.parent / "_concat.txt"
    listing.write_text("".join(f"file '{part.resolve()}'\n" for part in parts))
    try:
        ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing), "-c:a", "flac", str(target))
    finally:
        listing.unlink(missing_ok=True)


def image(colour: tuple[int, int, int], fmt: str, size: int = 24) -> bytes:
    """A solid-colour image, generated rather than sourced."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (size, size), colour).save(buffer, format=fmt)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Tagging. The point of several fixtures is that the *audio* matches and the
# metadata does not, so the tagging is as much the fixture as the audio is.
# ---------------------------------------------------------------------------


def tag_mp3(path: Path, **fields: str | None) -> None:
    from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1, TPE2, TRCK, TYER

    tags = ID3()
    mapping = {
        "title": TIT2,
        "artist": TPE1,
        "album": TALB,
        "album_artist": TPE2,
        "track": TRCK,
        "year": TYER,
    }
    for key, frame in mapping.items():
        value = fields.get(key)
        if value:
            tags.add(frame(encoding=3, text=value))
    if fields.get("artwork"):
        tags.add(
            APIC(
                encoding=3,
                mime="image/png",
                type=3,
                desc="cover",
                data=image((30, 90, 160), "PNG"),
            )
        )
    tags.save(path)


def tag_flac(path: Path, **fields: str | None) -> None:
    from mutagen.flac import FLAC, Picture

    audio = FLAC(path)
    audio.delete()
    audio.clear_pictures()
    for key, name in (
        ("title", "TITLE"),
        ("artist", "ARTIST"),
        ("album", "ALBUM"),
        ("album_artist", "ALBUMARTIST"),
        ("track", "TRACKNUMBER"),
        ("year", "DATE"),
    ):
        value = fields.get(key)
        if value:
            audio[name] = [value]
    if fields.get("artwork"):
        picture = Picture()
        picture.data = image((160, 60, 30), "PNG")
        picture.mime = "image/png"
        picture.type = 3
        audio.add_picture(picture)
    audio.save()


def tag_m4a(path: Path, **fields: str | None) -> None:
    from mutagen.mp4 import MP4, MP4Cover

    audio = MP4(path)
    for key, atom in (
        ("title", "\xa9nam"),
        ("artist", "\xa9ART"),
        ("album", "\xa9alb"),
        ("album_artist", "aART"),
        ("year", "\xa9day"),
    ):
        value = fields.get(key)
        if value:
            audio[atom] = [value]
    if fields.get("artwork"):
        audio["covr"] = [MP4Cover(image((60, 160, 90), "PNG"), imageformat=MP4Cover.FORMAT_PNG)]
    audio.save()


MP3_320 = ("-c:a", "libmp3lame", "-b:a", "320k")
MP3_128 = ("-c:a", "libmp3lame", "-b:a", "128k")
MP3_96 = ("-c:a", "libmp3lame", "-b:a", "96k")
AAC_128 = ("-c:a", "aac", "-b:a", "128k")
ALAC = ("-c:a", "alac",)
FLAC = ("-c:a", "flac")


def main() -> int:
    if shutil.which("ffmpeg") is None:
        print("ffmpeg is required and was not found on PATH.", file=sys.stderr)
        return 2

    if ROOT.exists():
        shutil.rmtree(ROOT)
    work = ROOT / "_work"
    work.mkdir(parents=True)

    recordings = {}
    for family in FAMILIES:
        path = work / f"{family}.flac"
        source(family, path)
        recordings[family] = path

    # -- 1. Byte-identical copies -------------------------------------------
    # The same file in two places. Real libraries are full of these, from
    # playlists copied rather than referenced.
    exact = ROOT / "Exact copies"
    transcode(recordings["exact"], exact / "01 - Identical.mp3", *MP3_320)
    tag_mp3(
        exact / "01 - Identical.mp3",
        title="Identical",
        artist="Synthetic Duplicates",
        album="Exact",
        track="1",
        artwork="yes",
    )
    shutil.copy2(exact / "01 - Identical.mp3", exact / "01 - Identical (copy).mp3")
    # A third copy under a name that gives nothing away, so text matching has
    # nothing to work with and byte equality has to carry it alone.
    misleading = ROOT / "Misleading names"
    misleading.mkdir(parents=True, exist_ok=True)
    shutil.copy2(exact / "01 - Identical.mp3", misleading / "dl_0049823.mp3")

    # -- 2. Same encoded audio, different metadata, in all three containers --
    payload = ROOT / "Same audio different tags"
    for name, codec, tagger in (
        ("mp3", MP3_320, tag_mp3),
        ("flac", FLAC, tag_flac),
        ("m4a", AAC_128, tag_m4a),
    ):
        first = payload / f"album-edition.{name}"
        second = payload / f"single-edition.{name}"
        transcode(recordings["same_tags"], first, *codec)
        shutil.copy2(first, second)
        tagger(
            first,
            title="Same Audio",
            artist="Synthetic Duplicates",
            album="The Album",
            album_artist="Synthetic Duplicates",
            track="4",
            year="1999",
            artwork="yes",
        )
        # Deliberately sparser, and with a *different* album: the keeper's
        # album must be preserved and the competing value reviewed, never
        # merged (DUP-08).
        tagger(second, title="Same Audio", artist="Synthetic Duplicates", album="The Single")

    # -- 3. Same PCM, two lossless containers -------------------------------
    # The case decoded comparison exists for: identical samples, different
    # stored bytes, so payload equality cannot see it and decoded equality can.
    decoded = ROOT / "Same PCM across containers"
    transcode(recordings["same_pcm"], decoded / "as-flac.flac", *FLAC)
    transcode(recordings["same_pcm"], decoded / "as-alac.m4a", *ALAC)
    tag_flac(decoded / "as-flac.flac", title="Lossless Both Ways", artist="Synthetic Duplicates")
    tag_m4a(decoded / "as-alac.m4a", title="Lossless Both Ways", artist="Synthetic Duplicates")

    # -- 4. The same recording re-encoded ------------------------------------
    # Nothing here shares bytes, a payload or decoded samples. Only the
    # fingerprint can relate them, which is the point.
    reencoded = ROOT / "Re-encoded"
    transcode(recordings["reencoded"], reencoded / "source.flac", *FLAC)
    transcode(recordings["reencoded"], reencoded / "at-320.mp3", *MP3_320)
    transcode(recordings["reencoded"], reencoded / "at-128.mp3", *MP3_128)
    transcode(recordings["reencoded"], reencoded / "aac-at-128.m4a", *AAC_128)
    for path, tagger in (
        (reencoded / "source.flac", tag_flac),
        (reencoded / "at-320.mp3", tag_mp3),
        (reencoded / "at-128.mp3", tag_mp3),
        (reencoded / "aac-at-128.m4a", tag_m4a),
    ):
        tagger(path, title="Re-encoded Everywhere", artist="Synthetic Duplicates")

    # -- 5. Versions that must be preserved ----------------------------------
    # A radio edit is the same recording, truncated. Coverage against the
    # longer fingerprint is what stops it being called a full-track match.
    versions = ROOT / "Versions"
    transcode(recordings["versions"], versions / "Extended Mix.flac", *FLAC)
    transcode(recordings["versions"], versions / "Radio Edit.flac", *FLAC, trim=SECONDS * 5 / 8)
    tag_flac(versions / "Extended Mix.flac", title="Nightfall (Extended Mix)", artist="Synthetic Duplicates")
    tag_flac(versions / "Radio Edit.flac", title="Nightfall (Radio Edit)", artist="Synthetic Duplicates")

    # A different mix of the same material: filtered, so it is recognisably
    # related and genuinely different audio.
    source("versions", versions / "Dub Mix.flac", filters="highpass=f=300,aecho=0.8:0.9:60:0.4")
    tag_flac(versions / "Dub Mix.flac", title="Nightfall (Dub Mix)", artist="Synthetic Duplicates")

    # A "live" take: the same material with room reverb and audience-like
    # noise, which is a different recording of the same song.
    source(
        "versions",
        versions / "Live Version.flac",
        filters="aecho=0.9:0.8:140:0.22,lowpass=f=7000,volume=0.85",
    )
    tag_flac(versions / "Live Version.flac", title="Nightfall (Live)", artist="Synthetic Duplicates")

    # -- 6. The A~B~C chain --------------------------------------------------
    # B shares its opening with A and its ending with C, while A and C share
    # nothing. Transitively merging fuzzy edges would make these one group of
    # three, which is exactly what must not happen.
    chain = ROOT / "Chain"
    head = work / "head.flac"
    tail = work / "tail.flac"
    transcode(recordings["chain_a"], head, *FLAC, trim=SECONDS * 3 / 8)
    ffmpeg("-i", str(recordings["chain_c"]), "-ss", f"{SECONDS * 3 / 8}", *FLAC, str(tail))
    transcode(recordings["chain_a"], chain / "A - only master.flac", *FLAC)
    concat([head, tail], chain / "B - shared intro.flac")
    transcode(recordings["chain_c"], chain / "C - only alt.flac", *FLAC)
    for name in ("A - only master.flac", "B - shared intro.flac", "C - only alt.flac"):
        tag_flac(chain / name, title=name.split(" - ")[1].title(), artist="Synthetic Duplicates")

    # -- 7. Same title, different recording ----------------------------------
    # Identical tags, unrelated audio. Text matching will pair them and must
    # never raise them above a candidate.
    same_title = ROOT / "Same title different recording"
    transcode(recordings["same_title_one"], same_title / "version-one.mp3", *MP3_320)
    transcode(recordings["same_title_two"], same_title / "version-two.mp3", *MP3_320)
    for name in ("version-one.mp3", "version-two.mp3"):
        tag_mp3(
            same_title / name,
            title="Common Title",
            artist="Synthetic Duplicates",
            album="Different Albums",
        )

    # -- 8. Compilation context and an untagged copy -------------------------
    # Same audio, three different release contexts and one with no tags at
    # all. The inheritance suggestions and the release-specific conflict
    # handling are what this is for.
    compilation = ROOT / "Compilation context"
    transcode(recordings["compilation"], compilation / "from-the-album.mp3", *MP3_320)
    shutil.copy2(compilation / "from-the-album.mp3", compilation / "from-a-compilation.mp3")
    shutil.copy2(compilation / "from-the-album.mp3", compilation / "untagged-rip.mp3")
    tag_mp3(
        compilation / "from-the-album.mp3",
        title="Context Matters",
        artist="Synthetic Duplicates",
        album="Original Album",
        album_artist="Synthetic Duplicates",
        track="7",
        year="1998",
        artwork="yes",
    )
    tag_mp3(
        compilation / "from-a-compilation.mp3",
        title="Context Matters",
        artist="Synthetic Duplicates",
        album="Massive Hits Volume 4",
        album_artist="Various Artists",
        track="12",
        year="2004",
    )
    # `untagged-rip.mp3` is deliberately left exactly as copied: no tags at
    # all, so its filename is the only text evidence it has — and the
    # inheritance suggestions have somewhere real to put everything.

    # -- 9. Quality cases ----------------------------------------------------
    quality = ROOT / "Quality"
    # Below the lossy floor: the one cross-codec case the ranking will settle.
    transcode(recordings["quality_floor"], quality / "lossless.flac", *FLAC)
    transcode(recordings["quality_floor"], quality / "at-96.mp3", *MP3_96)
    tag_flac(quality / "lossless.flac", title="Quality Floor", artist="Synthetic Duplicates")
    tag_mp3(
        quality / "at-96.mp3",
        title="Quality Floor",
        artist="Synthetic Duplicates",
        album="Well Tagged",
        album_artist="Synthetic Duplicates",
        track="2",
        year="2001",
        artwork="yes",
    )
    # Better audio with worse tags, within one codec. The keeper must be the
    # 320 kbps file despite the 128 kbps one being fully tagged (DUP-05).
    transcode(recordings["quality_tags"], quality / "better-audio-no-tags.mp3", *MP3_320)
    transcode(recordings["quality_tags"], quality / "worse-audio-full-tags.mp3", *MP3_128)
    tag_mp3(
        quality / "worse-audio-full-tags.mp3",
        title="Tags Are Not Quality",
        artist="Synthetic Duplicates",
        album="Fully Tagged",
        album_artist="Synthetic Duplicates",
        track="3",
        year="2002",
        artwork="yes",
    )

    # -- 10. A file whose payload cannot be established ----------------------
    # Truncated inside its audio. Its bytes still hash, so byte equality still
    # applies to it; its payload must fail closed rather than hash a fragment.
    broken = ROOT / "Broken"
    broken.mkdir(parents=True, exist_ok=True)
    whole = (reencoded / "at-320.mp3").read_bytes()
    (broken / "truncated.mp3").write_bytes(whole[: len(whole) // 3])

    shutil.rmtree(work)

    oversized = []
    total = 0
    for path in sorted(ROOT.rglob("*")):
        if path.is_file():
            size = path.stat().st_size
            total += size
            marker = "  <-- OVER 256 KiB" if size > 256 * 1024 else ""
            print(f"{size:>8,}  {path.relative_to(MUSIC)}{marker}")
            if size > 256 * 1024:
                oversized.append(path)
    print(f"\n{total:,} bytes total")
    if oversized:
        print(
            f"\n{len(oversized)} fixture(s) exceed the 256 KiB ceiling CI enforces.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
