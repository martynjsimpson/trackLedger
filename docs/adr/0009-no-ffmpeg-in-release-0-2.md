# 0009. No FFmpeg in release 0.2

**Status:** Accepted — owner approved 2026-12-01
**Date:** 2026-12-01
**Deviates from specification:** **Yes** — `TECHNICAL_ARCHITECTURE.md` v0.3 §6.2 says "Parse via Mutagen and
FFprobe". This record settles on Mutagen alone for release 0.2.

**Decision:** Mutagen alone for release 0.2. FFmpeg arrives in the release that first needs it — 0.3 for
decoded-audio comparison, or 0.6 for audio analysis — together with the licence review known issue K4
requires.

**Forced-by:** Release 0.2 must record duration, codec, sample rate, channels and bitrate mode, with bitrate
"measured from audio, not trusted from a tag" (CAT-04), and the architecture names Mutagen and FFprobe
together as the parsing path. FFprobe is not in `python:3.13-slim-trixie` and would have to be installed,
which carries two real costs: Debian's `ffmpeg` package pulls in roughly 100 MB of codecs and libraries onto
an image of 234 MB, which is not nothing for a NAS deployment pulled over a home connection; and FFmpeg's
licence depends on its build configuration, so the Debian build's exact terms need review before
distribution, which `PRD.md` §7 and §11 both require and which is a blocking question rather than a
formality. Both costs would be worth paying for something 0.2 needs. It does not: `mutagen.mp3.MPEGInfo`
populates length, bitrate, sample rate, channels and bitrate mode **from the MPEG frame headers**, which are
part of the audio stream rather than metadata attached to it, so CAT-04's "measured from audio" is satisfied.
What Mutagen cannot do — spectral analysis, clipping detection, transcode heuristics and decoded-audio
comparison — is not in 0.2; the earliest is 0.3.

**Rejected:**

- Install FFmpeg in the backend image for 0.2 — faithful to the architecture's wording and the dependency
  would be there when 0.6 needs it, but it pays the size and licensing costs a release early, and commits to
  reviewing a dependency the project had not committed to using.

**Consequences:** The backend image stays around 234 MB rather than approaching 340 MB, and the FFmpeg
licence review happens when FFmpeg is actually shipped, which is also when its build configuration is known.
Release 0.2 cannot report spectral or transcode indicators; it is not asked to. Where a technical property
proves unobtainable from Mutagen — a malformed file whose frame-header parsing fails but which FFprobe would
read — 0.2 records the parse failure visibly as CAT-03 requires, which is the correct behaviour either way
and will be visible in the 0.2 NAS results. The parsing layer is written so the technical-properties source
is a seam rather than an assumption, recording an analyser version and the source of each value, so adding
FFprobe later supplements the record rather than rewriting it. **Reversible:** if the full-library scan at
V13 shows Mutagen failing on a material share of real files, adding FFmpeg is a Dockerfile change plus a
parser branch, not a redesign.

**Verification:** Executed on 2026-12-01 on Python 3.13.1:

```
mutagen 1.48.1   installs and imports
pillow  13.0.0   installs and imports
ffprobe          absent from python:3.13-slim-trixie
```

`MPEGInfo`'s source was read directly to confirm that length, bitrate, sample rate, channels, bitrate mode,
layer, version and mode are each set from the parsed frame header rather than from a tag. **This also closes
known issue K3**, which asked whether the audio dependencies for 0.2–0.6 work on Python 3.13: for 0.2 they
do, verified. Essentia remains unverified and is tracked under K4.

**Not verified:** how often Mutagen fails to parse frame headers on a real 20,000-file collection where
FFprobe would have succeeded. Measured at V13 against the owner's library, and the result decides whether
this record is superseded.
