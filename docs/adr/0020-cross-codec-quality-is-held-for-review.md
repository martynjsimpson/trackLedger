# 0020. Cross-codec quality is incomparable by default, with one configurable exception

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — implements DUP-05 and extends
[ADR-0015](0015-bitrate-is-not-comparable-across-codecs.md) from reporting into ranking.

## Context

DUP-05 requires a keeper suggestion only "after recording equivalence is established", using an
explicit ranking whose second criterion is "best audio quality". It then spends most of its length
saying what that must **not** mean: "quality ranking is not a numeric bitrate contest", "compare
bitrate only within comparable encodings", "a lossless container is not evidence of lossless
provenance", "an upconverted or re-encoded file can be lossless and poor", "keep uncertain cross-codec
cases for review".

ADR-0015 established the reporting half in 0.2.5: a bitrate belongs to its codec, and an ALAC file's
container-declared rate is the *decoded* PCM rate — 1,411,200 bps for a file storing about 139 kbps.
Ranking is where that becomes a decision rather than a display.

## Decision

`compare_quality` has **four** answers, not three. The fourth is `INCOMPARABLE`, and it means
*unknown* rather than *about the same*.

| Case | Verdict |
|---|---|
| Same codec, both bitrates measured the same way | Higher bitrate wins; then sample rate; else equal |
| Same codec, bitrates from different sources | **Incomparable** — not the same measurement |
| Same codec, both bitrates container-declared | **Incomparable** — does not reliably describe the stored stream |
| Different lossy codecs | **Incomparable** — 256 kbps AAC and 320 kbps MP3 do not describe the same thing |
| Both lossless, same rate, depth and channels | Equal, whatever the containers |
| Both lossless, different parameters | **Incomparable** — a higher sample rate is not evidence of better provenance |
| Lossless against lossy **below** the floor | Lossless wins |
| Lossless against lossy **at or above** the floor | **Incomparable** |

A group whose best candidates cannot be separated reports `unresolved` with its reasoning and is held
for review. Crucially, it does **not** fall through to metadata — choosing on tags there would be
exactly the "lower-quality copy wins because it is better tagged" DUP-05 forbids.

### The one exception, and why it exists

A lossy file whose measured bitrate is below `TRACKLEDGER_KEEPER_LOSSY_FLOOR_BPS` (default 192,000)
loses to a lossless copy of the same recording.

Without it, the most common real duplicate in a large old collection — a 96 kbps rip from 2003 beside
a later lossless one — would be permanently unresolved, and a review that refuses to decide anything
is not a review. A 96 kbps MP3 against a FLAC is not a judgement call in practice.

It is configurable because it *is* a judgement, and the owner's threshold may differ from the default.
It is applied with its reasoning visible: the explanation names the floor and the measured bitrate.

### Equality groups skip the quality step entirely

Within a byte, payload or decoded group the audio is identical **by construction** — that is the
group's claim — so comparing bitrates inside one is not merely unnecessary, it produces a wrong
answer. Two AAC files with the same payload hash hold the same encoded audio, and an AAC bitrate is a
container claim that cannot be compared, so the group came back `unresolved` over a question already
settled by stronger evidence than a bitrate. Those groups go straight to metadata, artwork, location
and the tie-breaker.

Quality comparison is for pairs the **owner** has confirmed equivalent, where the encodings genuinely
differ and the question is genuinely open.

## Consequences

- There is no composite cross-codec quality score, and no transcode detection. Both were considered
  and both are forbidden: a composite score would invent a comparison that does not exist, and
  transcode detection is 0.6 — "warn about suspected transcodes rather than treating them as proven".
- More groups are `unresolved` than a naive ranking would produce. That is the intended outcome: an
  honest "I cannot tell, here are both" is more useful than a confident wrong answer, and the review
  shows the differing properties side by side so the owner can settle it in seconds.
- The ranking's later criteria are reachable and ordered: metadata completeness, then artwork, then
  **location preference** (configured prefix, then depth, then name length), then a deterministic
  tie-breaker (path, hash, id). Separating the last two mattered: an earlier version put the full path
  in the location rank, and because a library's paths are unique that always decided — making the
  tie-breaker unreachable.
- Every recommendation stores the values it was computed from, so "why did it say that?" is still
  answerable after a threshold change.

## Verification

Measured on 2026-12-02, 43 tests in `backend/tests/test_keeper.py` run the comparison as a matrix:

- A 320 kbps file with **no tags** beats a 128 kbps file with a full tag set and artwork. This is
  DUP-05's explicit requirement and the most important test in the file.
- 256 kbps AAC against 320 kbps MP3 is incomparable. So is a lossless file against a 320 kbps MP3;
  against a 96 kbps MP3 the lossless wins, and moving the floor changes the answer.
- A 24-bit/96 kHz FLAC against a 16-bit/44.1 kHz one is incomparable, not ranked.
- A group that is unresolved on quality is **not** settled by the lossy file's better tags.
- The comparison is antisymmetric across the whole matrix, and the recommendation does not depend on
  the order members arrive in — a ranking built on an inconsistent comparison would otherwise produce
  different keepers on different runs.
