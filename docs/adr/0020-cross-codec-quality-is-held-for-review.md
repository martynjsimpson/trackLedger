# 0020. Cross-codec quality is incomparable by default, with one configurable exception

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — implements DUP-05 and extends
[ADR-0015](0015-bitrate-is-not-comparable-across-codecs.md) from reporting into ranking.

**Decision:** Quality comparison has **four** answers, not three. The fourth is incomparable, and it means
*unknown* rather than *about the same*. A group whose best candidates cannot be separated reports as
unresolved with its reasoning and is held for review, and it does **not** fall through to metadata.

| Case | Verdict |
|---|---|
| Same codec, both bitrates measured the same way | Higher bitrate wins; then sample rate; else equal |
| Same codec, bitrates from different sources | **Incomparable** — not the same measurement |
| Same codec, both bitrates container-declared | **Incomparable** — does not reliably describe the stored stream |
| Different lossy codecs | **Incomparable** — 256 kbps AAC and 320 kbps MP3 do not describe the same thing |
| Both lossless, same rate, depth and channels | Equal, whatever the containers |
| Both lossless, different parameters | **Incomparable** — a higher sample rate is not evidence of better provenance |
| Lossless against lossy **below** the configured floor | Lossless wins |
| Lossless against lossy **at or above** the floor | **Incomparable** |

**Forced-by:** DUP-05 requires a keeper suggestion only after recording equivalence is established, using an
explicit ranking whose second criterion is "best audio quality" — then spends most of its length saying what
that must not mean: not a numeric bitrate contest, compare bitrate only within comparable encodings, a
lossless container is not evidence of lossless provenance, an upconverted or re-encoded file can be lossless
and poor, keep uncertain cross-codec cases for review.
[ADR-0015](0015-bitrate-is-not-comparable-across-codecs.md) established the reporting half, including that an
ALAC file's container-declared rate is the decoded PCM rate — 1,411,200 bps for a file storing about 139 kbps.
Ranking is where that becomes a decision rather than a display.

Two cases needed deciding beyond the matrix. **Equality groups skip the quality step entirely**, because
within a byte, payload or decoded group the audio is identical by construction — that is the group's claim —
so comparing bitrates inside one is not merely unnecessary, it produces a wrong answer: two AAC files with
the same payload hash hold the same encoded audio, and an AAC bitrate is a container claim that cannot be
compared, so the group came back unresolved over a question already settled by stronger evidence than a
bitrate. Those groups go straight to metadata, artwork, location and the tie-breaker. Quality comparison is
for pairs the **owner** has confirmed equivalent, where the encodings genuinely differ and the question is
genuinely open. And **one exception is configurable**: a lossy file whose measured bitrate is below a floor,
defaulting to 192 kbps, loses to a lossless copy of the same recording. Without it the most common real
duplicate in a large old collection — a 96 kbps rip from 2003 beside a later lossless one — would be
permanently unresolved, and a review that refuses to decide anything is not a review. It is configurable
because it *is* a judgement and the owner's threshold may differ, and it is applied with its reasoning
visible, naming the floor and the measured bitrate.

**Rejected:**

- A composite cross-codec quality score — invents a comparison that does not exist.
- Transcode detection as a ranking input — that is 0.6's work, and the requirement there is to warn about
  suspected transcodes rather than treat them as proven.
- Falling through to metadata when quality is unresolved — choosing on tags there would be exactly the
  "lower-quality copy wins because it is better tagged" outcome DUP-05 forbids.

**Consequences:** More groups are unresolved than a naive ranking would produce, which is the intended
outcome: an honest "I cannot tell, here are both" is more useful than a confident wrong answer, and the
review shows the differing properties side by side so the owner can settle it in seconds. The ranking's later
criteria are reachable and ordered — metadata completeness, then artwork, then location preference, then a
deterministic tie-breaker. Separating the last two mattered: an earlier version put the full path in the
location rank, and because a library's paths are unique that always decided, making the tie-breaker
unreachable. Every recommendation stores the values it was computed from, so "why did it say that?" is still
answerable after a threshold change.

**Verification:** Measured on 2026-12-02, with 43 tests in `backend/tests/test_keeper.py` running the
comparison as a matrix. A 320 kbps file with **no tags** beats a 128 kbps file with a full tag set and
artwork — DUP-05's explicit requirement and the most important test in the file. 256 kbps AAC against
320 kbps MP3 is incomparable, as is a lossless file against a 320 kbps MP3; against a 96 kbps MP3 the
lossless wins, and moving the floor changes the answer. A 24-bit/96 kHz FLAC against a 16-bit/44.1 kHz one is
incomparable rather than ranked. A group unresolved on quality is not settled by the lossy file's better
tags. The comparison is antisymmetric across the whole matrix, and the recommendation does not depend on the
order members arrive in — a ranking built on an inconsistent comparison would otherwise produce different
keepers on different runs.
