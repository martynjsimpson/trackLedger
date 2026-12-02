# 0017. What an encoded-payload hash covers, per container, and why decoded comparison is lossless-only

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — resolves "precise payload hashing semantics", which `PRD.md`
§9 lists among the decisions to validate during implementation.

## Context

DUP-01 requires grouping "matching encoded audio payloads despite differing tags/artwork", with "a
defined framing and metadata-exclusion rule plus an algorithm version". DUP-07 separately requires
decoded-audio equality "where supported", distinguished from encoded-payload and acoustic similarity.

Neither is a single rule. `TECHNICAL_ARCHITECTURE.md` §6.3 is explicit that "MP3 frame sequence, FLAC
audio frames and MP4 audio samples have different semantics", that a payload hash "is comparable only
with another produced by the same algorithm version for the same codec", and that extraction must
"fail closed if payload boundaries uncertain".

So three things had to be decided and written down: exactly what each container's digest covers, what
makes two digests comparable, and whether decoded comparison runs for every codec or some.

## Decision

### The hash domain, per container

| Rule | Covers | Excludes |
|---|---|---|
| `mp3-frames` v1 | Every MPEG audio frame, in file order | Leading ID3v2; trailing ID3v1, APEv2 and Lyrics3v2; **a leading Xing, Info or VBRI header frame** |
| `flac-frames` v1 | Every FLAC audio frame, from the end of the metadata block chain | The `fLaC` marker, all metadata blocks, a (non-conforming) leading ID3v2, trailing tags |
| `mp4-samples` v1 | The codec configuration, then every audio sample in decode order | Everything else in the box tree, including the declared bitrates and buffer sizes in `esds` |

Two digests are comparable only when their **algorithm, version and codec** all match. That triple is
carried as the evidence row's comparison domain and forms part of the group key, so two incomparable
digests cannot share a group by construction rather than by a check somebody has to remember.

### Why the MP3 VBR header frame is excluded

A Xing, Info or VBRI frame is structurally a real MPEG frame and carries **no audio**: its data area
holds a frame count, a byte count and a seek table so a player can seek in a variable-bitrate stream.
It is metadata that happens to live inside the audio.

Several tools rewrite it. The LAME tag records encoder delay and padding; anything that alters the
file's length updates the seek table. Including it would mean a digest that changes when nothing about
the audio has — which is precisely the failure the mechanism exists to avoid.

The consequence is recorded in the evidence (`vbr_header_excluded`), so a reader can see the exclusion
rather than infer it.

### Why MP4 hashes the configuration but not the whole `esds`

AAC samples are meaningless without the AudioSpecificConfig that says how to decode them, so it is
hashed with them. The rest of the `esds` descriptor is not: it carries `bufferSizeDB`, `maxBitrate` and
`avgBitrate`, which differ between muxers for byte-identical audio. Including them would make two
identical files look different.

### Why decoded comparison runs for lossless codecs only

Computed for FLAC and ALAC. For MP3 and AAC it is recorded `unsupported`, with that reason stored on
the evidence row.

The reasoning is that for lossy audio the mechanism can only confirm what is already known or find
nothing:

- Two lossy files with **identical encoded payloads** already group by payload equality. Decoding them
  adds a second row saying the same thing.
- Two lossy files with **different encoded payloads** never decode identically. Different encoders,
  different bitrates, even the same encoder at a different version produce different samples.

So the cost — decoding every lossy file in a 45,000-file library, which is nearly all of it — buys
nothing. Lossless codecs are the opposite case: FLAC and ALAC of the same master share no bytes and no
payload, and decoded equality is the **only** mechanism that can relate them. That is the case the
requirement exists for.

### Sample representation

Fixed at signed 32-bit little-endian, at the file's own sample rate and channel count. No resampling,
no downmix, no volume normalisation — the architecture forbids doing any of those and then calling the
result exact equality.

32-bit is what lets a 16-bit FLAC and a 16-bit ALAC of one master produce the same digest: FFmpeg's
16→32 conversion is a left shift, lossless and deterministic for both. A 16-bit and a 24-bit master of
the same performance hold genuinely different samples and correctly do not match.

The representation, rate and channel count are all part of the comparison domain.

## Consequences

- **Coverage gaps are reported, not hidden.** An encrypted MP4, a track with two audio streams, a
  codec that is neither AAC nor ALAC, a desynchronised frame walk, an inconsistent sample table: each
  records `unsupported` or `failed` with a reason, and the file's other evidence still applies.
- **A rule can improve without invalidating the others.** Versions are per container, so a better MP4
  sample walk recomputes MP4 evidence and leaves the owner's MP3 digests alone — the same discipline
  [ADR-0014](0014-per-format-reader-versions.md) applies to readers.
- **Re-encoding at a different FLAC compression level changes the payload digest** and not the decoded
  one. Both answers are correct and they answer different questions, which is why both exist.
- **A payload digest is not permission to remove a file.** Identical audio can sit in two deliberately
  different album contexts. The review says so wherever a group is shown.

## Verification

Measured on 2026-12-02 against committed fixtures, with 90 tests in
`backend/tests/test_payload.py`:

- **The same audio with different tags and artwork produces the same digest in all three
  containers**, and the two files in each pair are not byte-identical — so the test proves something.
- Growing an MP3's ID3v2 tag by 20 KB of artwork, which moves every audio byte in the file, leaves the
  digest unchanged. So does appending an ID3v1 tag, adding a FLAC `PICTURE` block, and adding an MP4
  `covr` atom.
- Different audio produces a different digest. A re-encode of the same recording produces a different
  digest, which is correct: payload equality is about stored bytes.
- A WAV named `.flac`, a truncated FLAC and an MP3 with no frames are each refused with a reason.
- A sweep over every committed audio fixture asserts each one either hashes or refuses cleanly, because
  an unhandled exception type is what takes a 45,000-file analysis down.
- Extraction does not modify a file: digest and mtime unchanged, and a test asserts the package's
  source contains no write call at all.

For decoded comparison, measured in `python:3.13-slim-trixie` on `linux/amd64`:

- **A FLAC and an ALAC holding the same PCM produce the same decoded digest**
  (`781324bd…`). This was the open question — ALAC's encoder delay and edit lists could have made
  cross-container lossless equality impossible — and the answer is that it works.
- Lossy codecs raise before any decoder is started, with the reason recorded.

**Not verified:** behaviour against DRM-protected or multi-track MP4 files, which cannot be
synthesised without the thing being refused — the refusal path is covered by unit tests of the box
parser rather than by a real file. This is known issue **K10**, carried forward from 0.2.5.
