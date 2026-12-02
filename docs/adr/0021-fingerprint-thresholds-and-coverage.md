# 0021. Acoustic classification needs similarity, coverage **and** duration — and coverage is measured against the longer track

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — resolves "acoustic matching quality thresholds", which `PRD.md`
§9 lists among the decisions to validate during implementation.

## Context

DUP-03 requires acoustic fingerprints compared "with duration and alignment evidence", states that
"similarity is not a calibrated probability", requires detecting "conflicts such as alternate edits,
live versions or remix markers", and forbids auto-quarantining acoustic-only matches.
`TECHNICAL_ARCHITECTURE.md` §6.5 adds that a comparison must "verify aligned similarity and duration
before classification" and must not use ordinary string distance on fingerprints.

The brief is blunter: "A short prefix match alone must not establish equivalence of full tracks;
alternate mixes and edits often share introductions."

For a DJ's library this is the mechanism most likely to do damage. A radio edit and an extended mix
are both wanted; so are a dub, a live take and the original. All of them sound alike to a fingerprint.

## Decision

A pair is classified **probably the same recording** only when three conditions hold **together**:

| Condition | Default | Setting |
|---|---|---|
| Aligned similarity | ≥ 0.85 | `TRACKLEDGER_FINGERPRINT_MATCH_THRESHOLD` |
| Coverage of the **longer** fingerprint | ≥ 0.80 | `TRACKLEDGER_FINGERPRINT_MIN_COVERAGE` |
| Duration difference | ≤ max(2 s, 5% of the longer) | `TRACKLEDGER_FINGERPRINT_DURATION_TOLERANCE` |

Similarity alone, at or above 0.70 (`TRACKLEDGER_FINGERPRINT_CANDIDATE_THRESHOLD`), makes a pair a
**related candidate** — worth a look, nothing more. Below that, nothing is recorded, because a table
of every near-chance pair in a 45,000-file library is a table nobody can review.

### Coverage is measured against the longer fingerprint

This is the decision that matters most, and the obvious implementation gets it backwards.

A 5-second radio edit matches the opening of a 14-second extended mix almost perfectly. Divide the
aligned overlap by the **shorter** fingerprint and that pair scores 1.0 similarity at 1.0 coverage,
and is reported as the same recording. Divide by the **longer** one and it scores 0.53, which is what
it is: a strong partial match.

Measured on the fixtures: the radio edit scores **1.000 similarity at 0.53 coverage**, with durations
differing by 5.3 s. It is classified *related*, and the evidence says why — "the aligned region covers
too little of the longer fingerprint; the durations do not corroborate".

### The comparison itself

Alignment-aware: offsets are searched within ±60 sub-fingerprints — about ±7 seconds, enough for an
encoder's priming, a sloppy rip and a missing count-in — and the best is reported with the offset it
found. The score is the fraction of bits agreeing over the aligned region, by population count of the
XOR. No string distance is applied to a fingerprint anywhere in the codebase.

"I cannot tell" and "these are unrelated" are different answers: a comparison with too little overlap
returns nothing rather than a score of zero.

### A score is not a probability

It is reported with its coverage, its alignment offset and the duration difference, and the interface
labels it by mechanism — "audio similarity" for a fingerprint, "tags match" for text — because a text
score of 100% says nothing about the audio and describing it with the fingerprint's explanation
conflates the two.

### Version markers are a separate signal

Remix, extended, radio, live, instrumental, acapella, dub, acoustic, demo, bootleg, remaster, club,
karaoke and mashup are extracted from the title *and the filename* before any fuzzy comparison, and a
disagreement is recorded as a contradiction against the pair rather than being normalised away. The
naive normalisation turns "Blue Monday (Extended Mix)" and "Blue Monday (Radio Edit)" into strings
differing by one word in four, which a fuzzy ratio happily calls a match.

## Consequences

- The thresholds are configurable and are hashed into the evidence's configuration hash, so changing
  one invalidates the classifications it produced rather than leaving stale verdicts behind.
- They are tuned on synthetic fixtures. **No accuracy is claimed beyond them**, and the fixtures are a
  harder case than real music: every source is the same kind of signal, so unrelated pairs there
  measure 0.571 to 0.688 where real unrelated recordings score around 0.5.
- An acoustic match is never acted on automatically. It becomes a group only when the owner confirms
  it, and it can never be settled in bulk.
- Chromaprint analyses a bounded number of seconds (120 by default). Where that truncates a track the
  fingerprint describes its opening, which is recorded on the evidence — two tracks sharing an
  introduction look identical to a truncated fingerprint, which is precisely the case coverage exists
  to catch.

## Verification

Measured on 2026-12-02 against the committed fixtures, with 31 tests in
`backend/tests/test_fingerprint.py` and the classifications asserted end to end in
`test_analysis_integration.py`:

| Pair | Similarity | Coverage | Classified |
|---|---|---|---|
| Source FLAC vs its 32 kbps MP3 re-encode | 0.93+ | 1.00 | probably the same recording |
| MP3 vs AAC re-encodes of one recording | ≥ 0.85 | 1.00 | probably the same recording |
| Extended mix vs radio edit | 1.000 | **0.53** | related |
| Two different recordings sharing a title and artist | < 0.70 | — | nothing recorded |
| Chain A vs C (no shared material) | < 0.70 | — | nothing recorded |

The chain fixture is the one that proves the non-transitivity holds: B relates to A and to C, A and C
relate to nothing, and **no group contains two of the three**.

Across all 55 unrelated fixture pairs the worst case is **0.655**, against a 0.70 candidate floor.
Getting there took three attempts at the source material, each failing measurably: a plain sine tone
produces one sub-fingerprint repeated; swept tones put unrelated pairs at 0.75; adding noise made it
0.79, because flat chroma produces low-entropy fingerprints that agree between unrelated files. A
repeating arpeggio then made *alignment* ambiguous — a 32 kbps re-encode reported its best match 3.2
seconds out when the answer was zero. Glided arpeggios over distinct pitch sets, with alternating
glide directions, give both separation and unambiguous alignment.

**Not verified:** behaviour on the owner's real collection. Thresholds tuned on synthetic audio may
need adjusting against real recordings, which is why they are configuration and not constants, and
why uncertain pairs are surfaced rather than decided.
