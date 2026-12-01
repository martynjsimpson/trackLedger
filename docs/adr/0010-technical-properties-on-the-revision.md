# 0010. Technical audio properties on the revision, not a separate analysis table

**Status:** Accepted
**Date:** 2026-12-01
**Deviates from specification:** **Minor.** `TECHNICAL_ARCHITECTURE.md` §4 lists an `audio_analysis` entity
holding "algorithm/version, duration, bitrate, codec, sample rate, channels, fingerprint, key/BPM, quality
flags, status". This splits that entity by cost rather than implementing it whole.

## Context

The §4 entity table groups two quite different kinds of measurement under one heading:

| Cheap, from the same read as the hash | Expensive, separately staged |
|---|---|
| duration, bitrate, sample rate, channels, bitrate mode, codec | fingerprint, BPM, musical key, quality flags |

The first group comes free. Mutagen parses the MPEG frame headers while the file is already open for
hashing, so there is no extra read and no extra pass. Every revision has them, or has a recorded reason it
does not.

The second group is why §6 says "stage expensive analysis separately": fingerprinting and key detection are
CPU-bound, run in bounded worker pools, and may be absent, stale, or computed by a different algorithm
version than the revision they describe.

Putting both in one table means every catalogue list query joins a table that is mostly empty in 0.2 — and
the list view needs duration and bitrate for display and filtering, so the join is not optional.

## Options considered

### Option A — one `audio_analysis` table as specified

Faithful to the entity list, and nothing to reconcile later. But it joins on every catalogue query to fetch
two columns that were always available, and it blurs the distinction §6 draws between an observation and a
staged analysis. It also makes "this revision has no analysis row" ambiguous: not yet analysed, or analysed
and found to have nothing?

### Option B — cheap properties on `file_revision`; `audio_analysis` added when there is analysis

The revision already represents "what was observed when the file was read". Duration and bitrate *are* that.
They are one-to-one with the observation, always present or explicitly null, and never recomputed
independently of it.

`audio_analysis` arrives in 0.3 for fingerprints and in 0.6 for BPM and key, carrying its own algorithm
version and status — which is exactly the shape §6 describes for staged work, and which a row per expensive
analysis models better than nullable columns on an observation.

## Decision

**Option B.** The release 0.2 `file_revision` carries `duration_seconds`, `bitrate_bps`, `bitrate_mode`,
`sample_rate_hz`, `channels`, `codec` and `observer_version`. All are nullable, because CAT-04 requires
distinguishing an unavailable value from zero.

`audio_analysis` is created in the release that first produces one, with its own algorithm version, status
and input revision reference.

## Consequences

- Catalogue list and filter queries read duration and bitrate without a join.
- `observer_version` on the revision records which code produced the values, so a later parser improvement
  can identify observations worth redoing — the same traceability §4 asks for, at the right grain.
- "Not yet analysed" stays unambiguous: in 0.3+, it is the absence of an `audio_analysis` row. It is not
  conflated with "this file has no bitrate", which is a parse failure and recorded as one.
- Adding `audio_analysis` later is a new table, not a migration of existing data. Nothing moves.
- A reader comparing the schema to §4 will not find `audio_analysis` in 0.2. This ADR is why.

## Verification

Nothing behavioural to verify — this is a modelling decision, recorded before the schema was written rather
than rationalised afterwards.

What it rests on, and which is verified: Mutagen populates `length`, `bitrate`, `sample_rate`, `channels`
and `bitrate_mode` from the MPEG frame headers during the same open as the hash
([ADR-0009](0009-no-ffmpeg-in-release-0-2.md)). If that turned out to need a second pass, the cost argument
here would weaken and the decision would be worth revisiting.
