# 0017. What an encoded-payload hash covers, per container, and why decoded comparison is lossless-only

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — resolves "precise payload hashing semantics", which `PRD.md` §9 lists
among the decisions to validate during implementation.

**Decision:** A payload digest covers the audio and nothing else, per container, and two digests are
comparable only when their algorithm, version and codec all match — a triple carried as the evidence row's
comparison domain and forming part of the group key, so incomparable digests cannot share a group by
construction. Decoded comparison is computed for lossless codecs only; for MP3 and AAC it is recorded
`unsupported` with that reason on the evidence row.

| Rule | Covers | Excludes |
|---|---|---|
| `mp3-frames` v1 | Every MPEG audio frame, in file order | Leading ID3v2; trailing ID3v1, APEv2 and Lyrics3v2; **a leading Xing, Info or VBRI header frame** |
| `flac-frames` v1 | Every FLAC audio frame, from the end of the metadata block chain | The `fLaC` marker, all metadata blocks, a (non-conforming) leading ID3v2, trailing tags |
| `mp4-samples` v1 | The codec configuration, then every audio sample in decode order | Everything else in the box tree, including the declared bitrates and buffer sizes in `esds` |

Decoded samples are compared as signed 32-bit little-endian at the file's own sample rate and channel count,
with no resampling, no downmix and no normalisation, and the representation, rate and channel count are all
part of the comparison domain.

**Forced-by:** DUP-01 requires grouping matching encoded payloads despite differing tags and artwork, with a
defined framing and metadata-exclusion rule plus an algorithm version, and DUP-07 separately requires decoded
equality where supported. Neither is a single rule: §6.3 is explicit that MP3 frame sequences, FLAC audio
frames and MP4 audio samples have different semantics, that a payload hash is comparable only with another
produced by the same algorithm version for the same codec, and that extraction must fail closed where payload
boundaries are uncertain. So three things had to be decided and written down — what each container's digest
covers, what makes two digests comparable, and whether decoded comparison runs for every codec or some.

Four of those boundaries are not obvious and each has a specific reason:

- **The MP3 VBR header frame is excluded** because a Xing, Info or VBRI frame is structurally a real MPEG
  frame carrying no audio — its data area holds a frame count, a byte count and a seek table so a player can
  seek a variable-bitrate stream. It is metadata that happens to live inside the audio, and several tools
  rewrite it: the LAME tag records encoder delay and padding, and anything altering the file's length updates
  the seek table. Including it would mean a digest that changes when nothing about the audio has, which is
  precisely the failure the mechanism exists to avoid. The exclusion is recorded in the evidence so a reader
  can see it rather than infer it.
- **MP4 hashes the codec configuration but not the whole `esds`**, because AAC samples are meaningless
  without the AudioSpecificConfig that says how to decode them, while the rest of the descriptor carries
  buffer and bitrate values that differ between muxers for byte-identical audio.
- **Decoded comparison is lossless-only** because for lossy audio the mechanism can only confirm what is
  already known or find nothing: two lossy files with identical encoded payloads already group by payload
  equality, so decoding adds a second row saying the same thing, and two lossy files with different payloads
  never decode identically, since different encoders, bitrates, or even the same encoder at a different
  version produce different samples. The cost of decoding nearly every file in a 45,000-file library buys
  nothing there. Lossless is the opposite case: a FLAC and an ALAC of the same master share no bytes and no
  payload, and decoded equality is the only mechanism that can relate them, which is the case the requirement
  exists for.
- **32-bit samples** are what let a 16-bit FLAC and a 16-bit ALAC of one master produce the same digest,
  because FFmpeg's 16→32 conversion is a left shift, lossless and deterministic for both. A 16-bit and a
  24-bit master of the same performance hold genuinely different samples and correctly do not match.

**Rejected:**

- Resample, downmix or normalise before comparing — the architecture forbids doing any of those and then
  calling the result exact equality.
- One global payload rule across containers — §6.3 rules it out, and it would make an MP3 digest and an MP4
  digest comparable when they are not.

**Consequences:** Coverage gaps are reported rather than hidden — an encrypted MP4, a track with two audio
streams, a codec that is neither AAC nor ALAC, a desynchronised frame walk, an inconsistent sample table each
record `unsupported` or `failed` with a reason, and the file's other evidence still applies. A rule can
improve without invalidating the others, because versions are per container, so a better MP4 sample walk
recomputes MP4 evidence and leaves the owner's MP3 digests alone — the same discipline
[ADR-0014](0014-per-format-reader-versions.md) applies to readers. Re-encoding at a different FLAC
compression level changes the payload digest and not the decoded one; both answers are correct and they
answer different questions, which is why both exist. And a payload digest is not permission to remove a
file, since identical audio can sit in two deliberately different album contexts — the review says so
wherever a group is shown.

**Verification:** Measured on 2026-12-02 against committed fixtures, with 90 tests in
`backend/tests/test_payload.py`. The same audio with different tags and artwork produces the same digest in
all three containers, and the two files in each pair are not byte-identical, so the test proves something.
Growing an MP3's ID3v2 tag by 20 KB of artwork, which moves every audio byte in the file, leaves the digest
unchanged; so does appending an ID3v1 tag, adding a FLAC `PICTURE` block, and adding an MP4 `covr` atom.
Different audio produces a different digest, and a re-encode of the same recording produces a different
digest, which is correct, because payload equality is about stored bytes. A WAV named `.flac`, a truncated
FLAC and an MP3 with no frames are each refused with a reason. A sweep over every committed audio fixture
asserts each one either hashes or refuses cleanly, because an unhandled exception type is what takes a
45,000-file analysis down. Extraction does not modify a file — digest and mtime unchanged, and a test asserts
the package's source contains no write call at all.

For decoded comparison, measured in `python:3.13-slim-trixie` on `linux/amd64`: a FLAC and an ALAC holding
the same PCM produce the same decoded digest (`781324bd…`), which was the open question, since ALAC's encoder
delay and edit lists could have made cross-container lossless equality impossible. Lossy codecs raise before
any decoder is started, with the reason recorded.

**Not verified:** behaviour against DRM-protected or multi-track MP4 files, which cannot be synthesised
without the thing being refused — the refusal path is covered by unit tests of the box parser rather than by
a real file. This is known issue **K10**, carried forward from 0.2.5.
