# 0016. FFmpeg and Chromaprint arrive in 0.3 as separate programs, and are optional at runtime

**Status:** Accepted — extended by [0101](0101-key-comes-from-libkeyfinder-built-by-us-and-run-as-a-separate-program.md)
**Date:** 2026-12-01
**Deviates from specification:** No — this is the decision [ADR-0009](0009-no-ffmpeg-in-release-0-2.md)
deferred to "the release that first needs it", and the licence review `PRD.md` §7 and
`TECHNICAL_ARCHITECTURE.md` §11 require before distribution. It closes the FFmpeg and Chromaprint half of
known issue **K4**.

**Decision:** Install Debian's `ffmpeg` and `libchromaprint-tools` in the backend image and invoke `ffmpeg`
and `fpcalc` as separate programs through argument arrays. Both are detected at runtime and their presence
and version reported; when one is absent the mechanisms depending on it record `unavailable` with the reason
and the rest of the release continues to work.

**Forced-by:** 0.3 needs two external programs. Decoded-audio equality requires decoding FLAC and ALAC to
PCM, and nothing in the existing dependency set decodes audio — Mutagen reads headers and never touches
samples, and a pure-Python FLAC or ALAC decoder is both a large amount of code and far too slow for 45,000
files. Acoustic fingerprints require Chromaprint, which `TECHNICAL_ARCHITECTURE.md` §6.5 names directly.
Three things had to be settled before either could ship: what those programs are licensed under as Debian
actually builds them, whether distributing them in an Apache-2.0 project's image is acceptable, and what
happens on a deployment where they are missing.

**What they are licensed under, as Debian builds them** — measured by installing the packages in
`python:3.13-slim-trixie` on `linux/amd64` and reading the package metadata, not assumed:

| Package | Version | Licence as Debian ships it |
|---|---|---|
| `ffmpeg` | `7:7.1.5-0+deb13u1` | Predominantly LGPL-2.1+, **built with `--enable-gpl`**, and its copyright file states the package is "effectively licensed under GPL-3+". GPL-2+ and GPL-3+ components are both present. `--enable-nonfree` and `--enable-version3` are **not** set |
| `libchromaprint-tools`, `libchromaprint1` | `1.5.1-7` | **Expat (MIT)**, with BSD-3-clause third-party components |
| `libavcodec61`, `libavformat61`, `libavutil59`, `libswresample5` | `7:7.1.5-0+deb13u1` | Same source package as `ffmpeg`, so the same terms. `fpcalc` links these |

Chromaprint itself is permissively licensed. The GPL comes entirely from the FFmpeg build, and `fpcalc`
inherits it by linking Debian's `libav*`.

**Rejected:**

- Link against the libraries from Python (`pyav`, `pyacoustid` with `libchromaprint` in-process) — faster per
  call, and it puts GPL-affected library code inside the application process, raising a derived-work question
  worth never having to answer and needing an answer before distribution rather than after. It also makes a
  missing dependency an import error at startup instead of a reported capability, turning "this deployment
  cannot do decoded comparison" into "this deployment does not start".
- Build a minimal LGPL-only FFmpeg — avoids the GPL question entirely, and means maintaining a custom FFmpeg
  build for two architectures while `fpcalc` would still need Debian's `libav*` or its own build. A build
  nobody audits is worse than a packaged build whose terms are written down.

**Consequences:** TrackLedger's own source stays Apache-2.0, because it calls both programs as separate
processes passing file paths as arguments and reading their output, so no GPL code is compiled into, linked
with, or loaded by the application process. The published image is an aggregate of independent programs,
which is how every Debian-derived image containing a GPL tool works, and distributing it does not relicense
our code. It does make the project a **distributor of GPL-licensed binaries**, carrying an obligation to make
the corresponding source available; the binaries are unmodified Debian packages, so that is discharged by
naming the exact versions and pointing at Debian's source archive, which both image SBOMs make specific
rather than vague. `NOTICE` and the README's third-party section name both programs, their licences, their
versions and where their source is obtained. Stated rather than taken quietly: **the published 0.3 images
contain GPL-licensed programs alongside Apache-2.0 code.**

**The backend image grows from 230 MB to 679 MB**, both figures measured by building rather than estimated —
a far larger increase than ADR-0009's "roughly 100 MB" guess, so it is worth being exact about where it goes.
`libchromaprint-tools` and the `libav*` libraries it links account for about 154 MB; the `ffmpeg`
command-line tool and its remaining dependencies for about 257 MB, of which roughly 190 MB is LLVM, Mesa and
Z3. That last part is the uncomfortable one: `ffmpeg` depends on `libavfilter`, which depends on `libplacebo`,
which depends on Mesa and LLVM — a GPU filtering stack this project never touches — and `libflite1`, a speech
synthesiser, adds another 27 MB. Purging them was tried and rejected: Mesa and LLVM are not direct `NEEDED`
libraries of the `ffmpeg` binary and removing them does leave audio decoding working, but `libflite1` is one,
and a hand-broken package state is a trap for a later release, since 0.6's audio analysis may well need a
filter that reaches libplacebo and would fail at runtime in a way nobody would diagnose quickly. A saving of
190 MB is not worth a Dockerfile that quietly removes distribution files. Two things soften the headline: the
apt layer is content-addressed and changes only when the Dockerfile does, so subsequent releases re-pull
about 124 MB rather than 679.

**Reversible without a code change**, which is the property that makes both the licensing position and the
image size the owner's choice rather than an architectural commitment. Deleting the install block from the
backend Dockerfile leaves the deployment running: exact, payload and text evidence all work, byte and payload
grouping are unaffected, and decoded and fingerprint evidence report `unavailable` with the reason shown on
the Duplicates page. That is exercised by a test rather than merely asserted.

Every call is a bounded subprocess — argument array, no shell, explicit timeout, output read without
buffering audio in memory — and filenames reach them as arguments, never interpolated into a string. A
deployment can point at different binaries through configuration, so an operator who has built their own
LGPL-only FFmpeg can use it. [ADR-0009](0009-no-ffmpeg-in-release-0-2.md) is **not** superseded: its
reasoning held for 0.2, and its stated trigger is what this record discharges. Essentia is **not** introduced
— it is AGPL-3.0, it would be linked rather than invoked, and 0.3 needs nothing from it, so the remainder of
K4 stays open for 0.6.

**Verification:** Executed on 2026-12-01 in `python:3.13-slim-trixie` on `linux/amd64`, the backend image's
own base:

```
ffmpeg               7.1.5-0+deb13u1, built with gcc 14, --enable-gpl set,
                     --enable-version3 and --enable-nonfree absent
fpcalc               1.5.1 (FFmpeg Lavc61.19.100 Lavf61.7.100 SwR5.3.100)
libchromaprint1      1.5.1-7, Expat
```

Both were confirmed present in the built image and reported as available by the running stack's own
capability probe during the release gate. Behaviour the implementation depends on, observed rather than
assumed: `fpcalc -raw -json -length N FILE` prints a duration and a `uint32` fingerprint array, and the flags
used all exist in 1.5.1 per its own help output; and `ffmpeg -nostdin -v error -i FILE -map 0:a:0 -f s32le
-c:a pcm_s32le -` streams raw PCM to stdout at the input's native sample rate and channel count, with no
resampling and no downmix.

**A FLAC and an ALAC holding the same PCM produce the same decoded hash.** One tone was generated, encoded to
FLAC and then to ALAC, decoded as above and hashed: both
`781324bd68de677794991995f801c0203770ffbf223be5a42e09f66234231f2c`. This was the open question in the 0.3
plan's risk list — ALAC's encoder delay and edit lists could have made cross-container lossless equality
impossible — and the answer is that it works. The fixture pair in W12 asserts it continues to.

**Not verified:** behaviour on `linux/arm64`, which the project does not publish (debt D4); and whether
Debian's FFmpeg refuses any file in the owner's collection that Mutagen already parses. The second is
measured at NAS acceptance and reported as capability coverage rather than hidden.
