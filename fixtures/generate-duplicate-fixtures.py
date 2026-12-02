#!/usr/bin/env python3
"""Regenerate the synthetic duplicate-analysis fixtures (release 0.3).

**A developer tool, not part of the build.** The fixtures it writes are
committed, so a fresh clone and every CI run already have them; this exists so
they can be reproduced and reviewed rather than being bytes nobody can account
for.

Everything is generated: tones and arpeggios from ffmpeg's own synthesisers, and
solid-colour images from Pillow. No real audio and no copyrighted content, per
`fixtures/README.md`.

    cd backend && uv run ../fixtures/generate-duplicate-fixtures.py

## What the source material has to satisfy, and what it took to get there

Three constraints pull against each other, and the first two attempts failed
measurably rather than theoretically.

**Each file must stay under 256 KiB**, which CI enforces on the reasoning that a
real track is megabytes and a ceiling catches one committed by mistake.

**Unrelated fixtures must fingerprint as unrelated.** This is where the first two
designs failed. A plain sine tone produces the *same* sub-fingerprint for its
whole length, so every tone fixture was identical to every other and tested
nothing. Replacing it with three slowly-swept tones gave unrelated pairs a
similarity of **0.75** — above the 0.70 candidate floor — because they shared a
fundamental, integer harmonics and a rhythm. Adding noise made it **worse**, at
0.79: noise-heavy audio has flat chroma, so Chromaprint emits low-entropy
sub-fingerprints that agree between different files.

What works is **fast arpeggios over distinct pitch sets**, with only a trace of
noise. Chroma then varies continuously and differs between sources, and unrelated
pairs measure at most **0.655** with a median of 0.569 — comfortably below the
candidate floor. Measured over all 66 pairs, not assumed.

**MP3 bitrates must differ where a test compares them.** At 11,025 Hz, MP3 is
MPEG-2.5 Layer III and LAME clamps hard: ``-b:a 192k`` and ``-b:a 96k`` both
came out at about 64 kbps, so the fixture that exists to prove "better audio
beats better tags" had two files of the same quality.

So there are two source profiles. Everything fingerprint-related uses 14 seconds
at 11,025 Hz — Chromaprint's own internal rate, so nothing is lost — and the one
family that compares bitrates within a codec uses 8 seconds at 44,100 Hz, where
LAME honours the rate it is given.

`fixtures/music/Duplicates/README.md` records what each fixture is expected to be
classified as, so a change in behaviour shows up as a failing expectation rather
than as a number nobody checks.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
from pathlib import Path

MUSIC = Path(__file__).resolve().parent / "music"
ROOT = MUSIC / "Duplicates"

#: What CI refuses, on the reasoning that a real track is megabytes and a size
#: ceiling catches one committed by mistake even when it lands in the right
#: directory.
FIXTURE_SIZE_LIMIT = 256 * 1024

#: Fingerprint-oriented profile: 14 seconds at Chromaprint's own internal rate.
#: Long enough for 92 sub-fingerprints, which is what keeps the alignment search
#: from inflating unrelated scores; small enough that a FLAC of it fits.
LONG_RATE, LONG_SECONDS = 11025, 14

#: Bitrate-comparison profile. 44,100 Hz so LAME honours the bitrate asked for,
#: and 8 seconds so a 192 kbps MP3 of it stays under the size ceiling.
SHORT_RATE, SHORT_SECONDS = 44100, 8

#: Distinct pitch sets, arpeggio rates, harmonic mixes and glides per source.
#: Chosen to separate rather than for musical reasons: the point is that no two
#: sources share a fundamental, a rhythm, a harmonic series or a direction.
_BASES = (165, 196, 247, 294, 330, 392, 185, 220, 262, 349, 440)
_RATES = (1.7, 2.3, 2.9, 1.9, 2.6, 3.3, 2.1, 3.1, 1.6, 2.7, 2.2)
_STEPS = (7, 5, 3, 8, 2, 10, 4, 9, 6, 11, 1)

#: A slow pitch glide over the whole track, in semitone-equivalent octaves per
#: second, alternating direction. **This is the detail that makes alignment
#: work.** Without it the arpeggio repeats every few notes, so a fingerprint
#: aligns against itself at a dozen different offsets — a 32 kbps re-encode of
#: one fixture reported its best match at an offset of 3.2 seconds with
#: coverage 0.72, when the true answer was offset zero and full coverage. The
#: glide makes every moment of the track sound unlike every other, which is
#: what unambiguous alignment requires.
#:
#: The signs alternate because a first attempt glided every source upward, and
#: that shared sweep pushed the worst unrelated pair to 0.758 — above the
#: candidate floor. Alternating brought it back to 0.688.
_GLIDES = (9, -13, 16, -8, 11, -19, 7, -11, 14, -9, 12)

#: Which recording each fixture family is built from, and which profile.
#:
#: Named rather than numbered at the call sites, so a family cannot quietly
#: start sharing audio with another one. The first version of these fixtures
#: generated everything from one master, which made "the same title on two
#: different recordings" share a payload hash with "two copies with different
#: tags" — neither fixture tested what it was for.
#: The indices are not arbitrary. Measured across all 55 pairs, unrelated
#: sources score between 0.571 and 0.688 — all below the 0.70 candidate floor,
#: but the margin varies. The two families whose tests assert that unrelated
#: audio stays unrelated are given the best-separated pairs available:
#: ``same_title_one``/``same_title_two`` at 0.577 and ``chain_a``/``chain_c`` at
#: 0.606.
#:
#: These fixtures are a harder case than real music, which scores about 0.5 for
#: unrelated recordings: every source here is the same *kind* of signal.
FAMILIES: dict[str, int] = {
    "exact": 0,
    "same_tags": 1,
    "same_pcm": 2,
    "same_title_one": 3,
    "reencoded": 4,
    "versions": 5,
    "chain_a": 6,
    "same_title_two": 7,
    "chain_c": 8,
    "compilation": 9,
    "quality_tags": 10,
}

#: The one family that needs a rate where MP3 bitrates mean something.
SHORT_PROFILE_FAMILIES = frozenset({"quality_tags"})

#: Families whose recording is shortened, with the reason.
#:
#: ALAC compresses this material noticeably worse than FLAC — 249 KB against
#: 212 KB for the same 14 seconds — and once tagged with a cover the ALAC
#: fixture crossed the 256 KiB ceiling CI enforces. This family exists to prove
#: that a FLAC and an ALAC of one master decode identically, which needs no
#: fingerprint discrimination against anything, so it can be shorter.
SHORTENED_FAMILIES: dict[str, int] = {"same_pcm": 10}


def source_expression(index: int, *, rate: int, seconds: int) -> str:
    """An ffmpeg filter producing recording number ``index``.

    A three-harmonic arpeggio stepping through a twelve-tone set, plus a trace
    of pink noise so the encoder has something to work on other than pure
    tones. The noise amplitude is 0.03 deliberately: more of it flattens the
    chroma and makes unrelated files *more* alike, which is the opposite of
    what these fixtures need.
    """
    base, rate_hz, step = _BASES[index], _RATES[index], _STEPS[index]
    note = (
        f"{base}*pow(2,(mod(floor(t*{rate_hz})*{step}+{index * 5},12))/12)"
        f"*pow(2,t/{_GLIDES[index]})"
    )
    return (
        "aevalsrc="
        f"'0.42*sin(2*PI*({note})*t)"
        f"+0.22*sin(2*PI*{2 + index % 3}*({note})*t)"
        f"+0.12*sin(2*PI*{4 + index % 4}*({note})*t)'"
        f":duration={seconds}:s={rate}"
    )


def noise_expression(index: int, *, rate: int, seconds: int) -> str:
    return (
        f"anoisesrc=color=pink:duration={seconds}:sample_rate={rate}"
        f":amplitude=0.03:seed={index * 31 + 5}"
    )


#: Applied to every generated source. Mono 16-bit, so every fixture has the
#: same shape and a comparison between two of them is about their content.
SHAPE = "aformat=sample_fmts=s16:channel_layouts=mono"


def ffmpeg(*args: str) -> None:
    """Run ffmpeg quietly, failing loudly."""
    subprocess.run(  # noqa: S603 - fixed executable, no shell, literal arguments
        ["ffmpeg", "-nostdin", "-y", "-v", "error", *args],
        check=True,
    )


def source(family: str, target: Path, *, filters: str = "") -> None:
    """Write one family's generated recording to ``target`` as FLAC."""
    target.parent.mkdir(parents=True, exist_ok=True)
    index = FAMILIES[family]
    short = family in SHORT_PROFILE_FAMILIES
    rate = SHORT_RATE if short else LONG_RATE
    seconds = SHORTENED_FAMILIES.get(
        family, SHORT_SECONDS if short else LONG_SECONDS
    )
    chain = f"{filters},{SHAPE}" if filters else SHAPE
    ffmpeg(
        "-f", "lavfi",
        "-i", source_expression(index, rate=rate, seconds=seconds),
        "-f", "lavfi",
        "-i", noise_expression(index, rate=rate, seconds=seconds),
        "-filter_complex", f"[0][1]amix=inputs=2:normalize=0,{chain}",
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


#: At 11,025 Hz, MP3 is MPEG-2.5 Layer III and LAME clamps to 160 kbps and
#: below. These two are honoured at that rate, which is what makes the
#: re-encoded family's within-codec bitrate comparison mean something — asking
#: for 320 and 128 there produced two files at about 64 kbps each.
MP3_64 = ("-c:a", "libmp3lame", "-b:a", "64k")
MP3_32 = ("-c:a", "libmp3lame", "-b:a", "32k")
MP3_320 = ("-c:a", "libmp3lame", "-b:a", "320k")
MP3_192 = ("-c:a", "libmp3lame", "-b:a", "192k")
MP3_128 = ("-c:a", "libmp3lame", "-b:a", "128k")
MP3_96 = ("-c:a", "libmp3lame", "-b:a", "96k")
AAC_128 = ("-c:a", "aac", "-b:a", "128k")
ALAC = ("-c:a", "alac",)
FLAC = ("-c:a", "flac")


def main() -> int:
    if shutil.which("ffmpeg") is None:
        print("ffmpeg is required and was not found on PATH.", file=sys.stderr)
        return 2

    # Clear the audio, keep the documentation. An earlier version removed the
    # whole directory, which deleted README.md — the file that records what
    # every fixture is expected to be classified as, and the only reason these
    # bytes are accountable.
    if ROOT.exists():
        for child in ROOT.iterdir():
            if child.is_dir():
                shutil.rmtree(child)
            elif child.suffix.lower() != ".md":
                child.unlink()
    work = ROOT / "_work"
    work.mkdir(parents=True, exist_ok=True)

    recordings = {}
    for family in FAMILIES:
        path = work / f"{family}.flac"
        source(family, path)
        recordings[family] = path

    # -- 1. Byte-identical copies -------------------------------------------
    # The same file in two places. Real libraries are full of these, from
    # playlists copied rather than referenced.
    exact = ROOT / "Exact copies"
    transcode(recordings["exact"], exact / "01 - Identical.mp3", *MP3_64)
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
        ("mp3", MP3_64, tag_mp3),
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
    transcode(recordings["reencoded"], reencoded / "at-64.mp3", *MP3_64)
    transcode(recordings["reencoded"], reencoded / "at-32.mp3", *MP3_32)
    transcode(recordings["reencoded"], reencoded / "aac-at-128.m4a", *AAC_128)
    for path, tagger in (
        (reencoded / "source.flac", tag_flac),
        (reencoded / "at-64.mp3", tag_mp3),
        (reencoded / "at-32.mp3", tag_mp3),
        (reencoded / "aac-at-128.m4a", tag_m4a),
    ):
        tagger(path, title="Re-encoded Everywhere", artist="Synthetic Duplicates")

    # -- 5. Versions that must be preserved ----------------------------------
    # A radio edit is the same recording, truncated. Coverage against the
    # longer fingerprint is what stops it being called a full-track match.
    versions = ROOT / "Versions"
    transcode(recordings["versions"], versions / "Extended Mix.flac", *FLAC)
    transcode(recordings["versions"], versions / "Radio Edit.flac", *FLAC, trim=LONG_SECONDS * 5 / 8)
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
    transcode(recordings["chain_a"], head, *FLAC, trim=LONG_SECONDS * 3 / 8)
    ffmpeg("-i", str(recordings["chain_c"]), "-ss", f"{LONG_SECONDS * 3 / 8}", *FLAC, str(tail))
    transcode(recordings["chain_a"], chain / "A - only master.flac", *FLAC)
    concat([head, tail], chain / "B - shared intro.flac")
    transcode(recordings["chain_c"], chain / "C - only alt.flac", *FLAC)
    for name in ("A - only master.flac", "B - shared intro.flac", "C - only alt.flac"):
        tag_flac(chain / name, title=name.split(" - ")[1].title(), artist="Synthetic Duplicates")

    # -- 7. Same title, different recording ----------------------------------
    # Identical tags, unrelated audio. Text matching will pair them and must
    # never raise them above a candidate.
    same_title = ROOT / "Same title different recording"
    transcode(recordings["same_title_one"], same_title / "version-one.mp3", *MP3_64)
    transcode(recordings["same_title_two"], same_title / "version-two.mp3", *MP3_64)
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
    transcode(recordings["compilation"], compilation / "from-the-album.mp3", *MP3_64)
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
    # Better audio with worse tags, within one codec. The keeper must be the
    # 192 kbps file despite the 96 kbps one being fully tagged (DUP-05).
    #
    # This family uses the 44,100 Hz profile for a measured reason: at 11,025 Hz
    # LAME clamps both files to about 64 kbps, which left the fixture comparing
    # two files of identical quality.
    quality = ROOT / "Quality"
    transcode(recordings["quality_tags"], quality / "better-audio-no-tags.mp3", *MP3_192)
    transcode(recordings["quality_tags"], quality / "worse-audio-full-tags.mp3", *MP3_96)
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
    whole = (reencoded / "at-64.mp3").read_bytes()
    (broken / "truncated.mp3").write_bytes(whole[: len(whole) // 3])

    shutil.rmtree(work)

    # The ceiling is enforced in three places on purpose: here, so a bad
    # regeneration is caught at the moment it happens; in the test suite, so it
    # is caught before pushing; and in CI, so it is caught regardless. The
    # middle one was missing and CI found an oversized ALAC fixture that this
    # script had already flagged into a terminal nobody read.
    oversized = []
    total = 0
    for path in sorted(ROOT.rglob("*")):
        if path.is_file():
            size = path.stat().st_size
            total += size
            marker = "  <-- OVER 256 KiB" if size > FIXTURE_SIZE_LIMIT else ""
            print(f"{size:>8,}  {path.relative_to(MUSIC)}{marker}")
            if size > FIXTURE_SIZE_LIMIT:
                oversized.append(path)
    print(f"\n{total:,} bytes total")
    if oversized:
        print(
            f"\n{len(oversized)} fixture(s) exceed the 256 KiB ceiling CI enforces:",
            file=sys.stderr,
        )
        for path in oversized:
            print(f"  {path.stat().st_size:,}  {path.relative_to(MUSIC)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
