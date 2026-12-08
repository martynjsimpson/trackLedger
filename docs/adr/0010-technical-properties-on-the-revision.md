# 0010. Technical audio properties on the revision, not a separate analysis table

**Status:** Accepted
**Date:** 2026-12-01
**Deviates from specification:** **Minor.** `TECHNICAL_ARCHITECTURE.md` §4 lists an `audio_analysis` entity
holding "algorithm/version, duration, bitrate, codec, sample rate, channels, fingerprint, key/BPM, quality
flags, status". This splits that entity by cost rather than implementing it whole.

**Decision:** The cheap technical properties — duration, bitrate, bitrate mode, sample rate, channels, codec
and the observer version — live on `file_revision`, all nullable so an unavailable value is distinguishable
from zero. `audio_analysis` is created by the release that first produces one, carrying its own algorithm
version, status and input revision reference.

**Forced-by:** §4's entity table groups two quite different kinds of measurement under one heading. Duration,
bitrate, sample rate, channels, bitrate mode and codec come free: Mutagen parses them from the frame headers
while the file is already open for hashing, so there is no extra read and no extra pass, and every revision
has them or has a recorded reason it does not. Fingerprints, BPM, musical key and quality flags are why §6
says to "stage expensive analysis separately" — CPU-bound, run in bounded pools, and possibly absent, stale,
or computed by a different algorithm version than the revision they describe. Putting both in one table means
every catalogue list query joins a table that is mostly empty in 0.2, and the join is not optional because
the list view needs duration and bitrate to display and filter.

**Rejected:**

- One `audio_analysis` table as specified — faithful to the entity list with nothing to reconcile later, but
  it joins on every catalogue query to fetch two columns that were always available, it blurs the
  distinction §6 draws between an observation and a staged analysis, and it makes "this revision has no
  analysis row" ambiguous between not yet analysed and analysed with nothing found.

**Consequences:** Catalogue list and filter queries read duration and bitrate without a join. The observer
version on the revision records which code produced the values, so a later parser improvement can identify
observations worth redoing — the traceability §4 asks for, at the right grain. "Not yet analysed" stays
unambiguous from 0.3 onward as the absence of an `audio_analysis` row, and is not conflated with "this file
has no bitrate", which is a parse failure and recorded as one. Adding `audio_analysis` later is a new table
rather than a migration; nothing moves. A reader comparing the schema to §4 will not find `audio_analysis`
in 0.2, and this record is why.

**Verification:** Nothing behavioural to verify — this is a modelling decision, recorded before the schema
was written rather than rationalised afterwards. What it rests on is verified: Mutagen populates the cheap
properties from the frame headers during the same open as the hash
([ADR-0009](0009-no-ffmpeg-in-release-0-2.md)). Had that needed a second pass, the cost argument here would
weaken and the decision would be worth revisiting.
