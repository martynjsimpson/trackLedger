# 0016. FFmpeg and Chromaprint arrive in 0.3 as separate programs, and are optional at runtime

**Status:** Accepted
**Date:** 2026-12-01
**Deviates from specification:** No — this is the decision [ADR-0009](0009-no-ffmpeg-in-release-0-2.md)
deferred to "the release that first needs it", and the licence review `PRD.md` §7 and
`TECHNICAL_ARCHITECTURE.md` §11 require before distribution. It closes the FFmpeg and Chromaprint half of
known issue **K4**.

## Context

ADR-0009 kept FFmpeg out of release 0.2 because nothing in 0.2 needed it, and because its licence depends on
its build configuration — a question not worth answering for a dependency the project had not committed to.
It named 0.3 as the release that would need it, for decoded-audio comparison.

0.3 needs two external programs:

- **Decoded-audio equality** (DUP-07) requires decoding FLAC and ALAC to PCM. Nothing in the existing
  dependency set decodes audio: Mutagen reads headers and metadata and never touches samples. A pure-Python
  FLAC or ALAC decoder is both a large amount of code and far too slow for 45,000 files.
- **Acoustic fingerprints** (DUP-03) require Chromaprint, which `TECHNICAL_ARCHITECTURE.md` §6.5 names
  directly, through its `fpcalc` tool or a binding.

Three things had to be settled: what those programs are licensed under as Debian actually builds them,
whether distributing them in an Apache-2.0 project's image is acceptable, and what happens on a deployment
where they are missing.

## Options considered

### Option A — link against the libraries from Python

`pyav`, `ffmpeg-python` bindings or `pyacoustid` with `libchromaprint` loaded in-process. Faster per call,
since there is no process to start.

It also puts GPL-affected library code inside the application process. Whether that creates a derivative
work of TrackLedger is a question worth never having to answer, and it would need answering before
distribution rather than after. It also makes a missing dependency an import error at startup instead of a
reported capability, which turns "this deployment cannot do decoded comparison" into "this deployment does
not start".

### Option B — invoke them as separate programs, and make them optional

Subprocesses with argument arrays, no shell, bounded timeouts and bounded output, exactly as
`TECHNICAL_ARCHITECTURE.md` §6.2 already requires of FFprobe. TrackLedger's code and the programs' code
never share an address space, so there is no linking and no derived-work question for our own source.
Starting a process costs a few milliseconds against decode work measured in hundreds.

A missing program becomes a *capability*, not a crash: the mechanisms that need it report `unavailable` with
the reason, and everything else in 0.3 works.

### Option C — build a minimal LGPL-only FFmpeg

Avoids the GPL question entirely. It also means maintaining a custom FFmpeg build for two architectures, and
`fpcalc` would still need the Debian `libav*` libraries or its own build. A build nobody audits is worse than
a packaged build whose terms are written down.

## Decision

**Option B.** Install Debian's `ffmpeg` and `libchromaprint-tools` in the backend image. Invoke `ffmpeg` and
`fpcalc` as separate programs through argument arrays. Detect both at runtime and report their presence and
version; when one is absent, the mechanisms depending on it record `unavailable` with its reason and the
release continues to work without them.

### What they are licensed under, as Debian builds them

Measured by installing the packages in `python:3.13-slim-trixie` on `linux/amd64` and reading the package
metadata, not assumed:

| Package | Version | Licence as Debian ships it |
|---|---|---|
| `ffmpeg` | `7:7.1.5-0+deb13u1` | Predominantly LGPL-2.1+, **built with `--enable-gpl`**, and its copyright file states the package is "effectively licensed under GPL-3+". GPL-2+ and GPL-3+ components are both present. `--enable-nonfree` and `--enable-version3` are **not** set |
| `libchromaprint-tools`, `libchromaprint1` | `1.5.1-7` | **Expat (MIT)**, with BSD-3-clause third-party components (`googletest`, `kissfft`) |
| `libavcodec61`, `libavformat61`, `libavutil59`, `libswresample5` | `7:7.1.5-0+deb13u1` | Same source package as `ffmpeg`, so the same terms. `fpcalc` links these |

Chromaprint itself is permissively licensed. The GPL comes entirely from the FFmpeg build, and `fpcalc`
inherits it by linking Debian's `libav*`.

### Why that is acceptable for an Apache-2.0 project

- TrackLedger's own source stays Apache-2.0. It calls `ffmpeg` and `fpcalc` as separate programs, passing
  file paths as arguments and reading their output. No GPL code is compiled into, linked with, or loaded by
  the application process.
- The published image is an aggregate of independent programs, which is how every Debian-derived image that
  contains a GPL tool works. Distributing it does not relicense our code.
- It does make the project a **distributor of GPL-licensed binaries**, which carries an obligation to make
  the corresponding source available. The binaries are unmodified Debian packages, so the obligation is
  discharged by naming the exact versions and pointing at Debian's source archive. Both image SBOMs already
  record every installed package and version, which is what makes the pointer specific rather than vague.
- `NOTICE` and the README's third-party section name both programs, their licences, their versions and where
  their source is obtained.

This is the material consequence of the decision and it is recorded rather than taken quietly: **the
published 0.3 images contain GPL-licensed programs alongside Apache-2.0 code.** If the owner would rather
not distribute them, the capability design below makes that a Dockerfile change and nothing else.

## Consequences

- **The backend image grows from 230 MB to 679 MB.** Both figures measured by building, not estimated:
  v0.2.6's backend image is 230 MB, and 0.3's is 679 MB. That is a far larger increase than ADR-0009's
  "roughly 100 MB" guess, and it is worth being exact about where it goes.

  | Contribution | Size |
  |---|---|
  | `libchromaprint-tools` and the `libav*` libraries it links | ~154 MB |
  | The `ffmpeg` command-line tool and its remaining dependencies | ~257 MB |
  | of which LLVM, Mesa and Z3 | **~190 MB** |

  The last row is the uncomfortable one. `ffmpeg` depends on `libavfilter`, which depends on
  `libplacebo`, which depends on Mesa and LLVM — a GPU filtering stack this project never touches.
  `libflite1`, a speech synthesiser, adds another 27 MB.

  Purging them was tried and rejected. Mesa and LLVM are not direct `NEEDED` libraries of the `ffmpeg`
  binary and removing them does leave audio decoding working, but `libflite1` *is* one, and a
  hand-broken package state is a trap for a later release: 0.6's audio analysis may well need a filter
  that reaches libplacebo, and it would fail at runtime in a way nobody would diagnose quickly. A
  saving of 190 MB is not worth a Dockerfile that quietly removes distribution files.

  Two things make this less bad than the headline. The apt layer is content-addressed and changes only
  when the Dockerfile does, so **subsequent releases re-pull about 124 MB**, not 679. And it is the
  owner's call: see "reversible" below.
- **Reversible, and reversible without a code change.** Delete the `apt-get install` block from
  `backend/Dockerfile` and the deployment still runs: exact, payload and text evidence all work, byte
  and payload grouping are unaffected, and decoded and fingerprint evidence report `unavailable` with
  the reason shown on the Duplicates page. That is the property that makes both the licensing position
  and the image size an owner's choice rather than an architectural commitment — and it is exercised by
  a test, not merely asserted.
- Every call is a bounded subprocess: argument array, no shell, explicit timeout, output read without
  buffering audio in memory. Filenames reach them as arguments and are never interpolated into a string.
- A deployment can point at different binaries through `TRACKLEDGER_FFMPEG_PATH` and
  `TRACKLEDGER_FPCALC_PATH`, so an operator who has built their own LGPL-only FFmpeg can use it.
- **ADR-0009 is not superseded.** Its reasoning held for 0.2 and its stated trigger — "introduce FFmpeg in
  the release that first needs it, together with the licence review K4 requires" — is what this ADR
  discharges.
- Essentia is **not** introduced. It is AGPL-3.0, it would be linked rather than invoked, and 0.3 needs
  nothing from it. The remainder of K4 stays open for 0.6.

## Verification

Executed on 2026-12-01 in `python:3.13-slim-trixie` on `linux/amd64`, the backend image's own base:

```
ffmpeg               7.1.5-0+deb13u1, built with gcc 14, --enable-gpl set,
                     --enable-version3 and --enable-nonfree absent
fpcalc               1.5.1 (FFmpeg Lavc61.19.100 Lavf61.7.100 SwR5.3.100)
libchromaprint1      1.5.1-7, Expat
```

Confirmed present in the built image, and reported by the running stack's own capability probe during
the release gate: `[{'name': 'ffmpeg', 'status': 'available', 'version': '7.1.5-0+deb13u1'},
{'name': 'fpcalc', 'status': 'available', 'version': '1.5.1'}]`.

Behaviour that the implementation depends on, observed rather than assumed:

- `fpcalc -raw -json -length N FILE` prints `{"duration": <float>, "fingerprint": [<uint32>, ...]}`. The
  flags `-raw`, `-json`, `-length`, `-algorithm` and `-signed` all exist in 1.5.1 and are documented in its
  own `-help` output.
- `ffmpeg -nostdin -v error -i FILE -map 0:a:0 -f s32le -c:a pcm_s32le -` streams raw PCM to stdout at the
  input's native sample rate and channel count, with no resampling and no downmix.
- **A FLAC and an ALAC holding the same PCM produce the same decoded hash.** Generated one tone, encoded it
  to FLAC and then to ALAC, decoded both as above and hashed: both
  `781324bd68de677794991995f801c0203770ffbf223be5a42e09f66234231f2c`. This was the open question in the 0.3
  plan's risk list — ALAC's encoder delay and edit lists could have made cross-container lossless equality
  impossible — and the answer is that it works. The fixture pair in W12 asserts it continues to.

**Not verified here:** behaviour on `linux/arm64`, which the project does not publish (debt D4); and whether
Debian's FFmpeg decodes any file in the owner's collection that Mutagen already parses but FFmpeg refuses.
The second is measured at NAS acceptance and reported as capability coverage rather than hidden.
