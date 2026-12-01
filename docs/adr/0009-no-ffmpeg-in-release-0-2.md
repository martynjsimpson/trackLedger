# 0009. No FFmpeg in release 0.2

**Status:** Accepted — owner approved 2026-12-01
**Date:** 2026-12-01
**Deviates from specification:** **Yes** — `TECHNICAL_ARCHITECTURE.md` v0.3 §6.2 says "Parse via Mutagen and
FFprobe". This proposes Mutagen alone for release 0.2.

## Context

Release 0.2 must record duration, codec, sample rate, channels and bitrate mode, with bitrate "measured from
audio, not trusted from a tag" (CAT-04). The architecture names Mutagen and FFprobe together as the parsing
path.

FFprobe is not in `python:3.13-slim-trixie` and would have to be installed. That carries two real costs:

1. **Image size.** Debian's `ffmpeg` package pulls in roughly 100 MB of codecs and libraries, on an image
   currently 234 MB. For a NAS deployment pulled over a home connection, that is not nothing.
2. **Licensing.** FFmpeg's licence depends on its build configuration — LGPL or GPL, and the Debian build's
   exact terms would need review before distribution. `PRD.md` §7 and `TECHNICAL_ARCHITECTURE.md` §11 both
   require a third-party licence review including "FFmpeg build options" before distribution, and this
   project ships Apache-2.0 images. That review is tracked as known issue K4.

Both costs would be worth paying for something 0.2 needs. The question is whether it does.

## Options considered

### Option A — install FFmpeg in the backend image for 0.2

Faithful to the architecture's wording, and the dependency is there when 0.6 needs it. But it pays the size
and licensing costs a release early, and the licence review is a blocking question for distribution rather
than a formality.

### Option B — Mutagen alone in 0.2; FFmpeg in 0.6 when it is needed

Verified feasible. `mutagen.mp3.MPEGInfo` populates `length`, `bitrate`, `sample_rate`, `channels`,
`bitrate_mode` (CBR/VBR/ABR/UNKNOWN), `layer`, `version` and `mode` **from the MPEG frame headers** — not
from tags. That covers CAT-04 exactly, and satisfies the "measured from audio" requirement, since frame
headers are part of the audio stream rather than metadata attached to it.

What Mutagen cannot do is spectral analysis, clipping detection and transcode heuristics (AUD-02), and
decoded-audio comparison (DUP-07). None of those are in 0.2; the earliest is release 0.3.

## Decision

**Option B.** Mutagen alone for release 0.2. Introduce FFmpeg in the release that first needs it — 0.3 for
decoded-audio comparison, or 0.6 for audio analysis — together with the licence review K4 requires.

The parsing layer is written so the technical-properties source is a seam rather than an assumption:
`audio_analysis` already records an analyser version and the source of each value, so adding FFprobe later
supplements the record rather than rewriting it.

## Consequences

- The backend image stays around 234 MB rather than approaching 340 MB.
- The FFmpeg licence review happens when FFmpeg is actually shipped, which is also when its build
  configuration is known. Deciding it now would mean reviewing a dependency we had not committed to.
- Release 0.2 cannot report spectral or transcode indicators. It is not asked to.
- If a technical property turns out to be unobtainable from Mutagen on a real library — a malformed file
  where frame-header parsing fails but FFprobe would succeed — 0.2 records the parse failure visibly, as
  CAT-03 requires. That is the correct behaviour either way, and it will be visible in the 0.2 NAS results.
- **Reversible.** If the full-library scan at V13 shows Mutagen failing on a material share of real files,
  adding FFmpeg is a Dockerfile change plus a parser branch, not a redesign.

## Verification

Executed on 2026-12-01, on Python 3.13.1:

```
mutagen 1.48.1   installs and imports
pillow  13.0.0   installs and imports
ffprobe          absent from python:3.13-slim-trixie
```

`MPEGInfo`'s source was read directly to confirm that `length`, `bitrate`, `sample_rate`, `channels`,
`bitrate_mode`, `layer`, `version` and `mode` are each set from the parsed frame header, not from a tag.

**This also closes known issue K3**, which asked whether the audio dependencies for releases 0.2–0.6 work on
Python 3.13. For 0.2 they do, verified. Essentia (0.6) remains unverified and is tracked separately under K4.

**Not verified:** how often Mutagen fails to parse frame headers on a real 20,000-file collection where
FFprobe would have succeeded. Measured at V13 against the owner's library; the result decides whether this
ADR is superseded.
