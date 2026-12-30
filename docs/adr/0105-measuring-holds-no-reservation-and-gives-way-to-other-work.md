# 0105. Measuring holds no library reservation, and gives way to all other work

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — limits [ADR-0019](0019-one-library-operation-at-a-time.md) to operations that
read or change the library as a whole

**Decision:** Measuring does not reserve the library. After each track it checks for other work waiting for the same
worker; if there is any, it returns to the queue at the lowest priority, uses up no attempt, and carries on afterwards.

**Forced-by:** A first run lasts days. Holding the reservation, or only the one analysis worker, would stop every scan,
duplicate check, simulation and planned move for that time.

**Rejected:**

- Taking the reservation, as the investigation proposed: the library would be unusable for days.
- Taking it but letting others ignore it: a reservation nobody respects protects nothing.
- A worker of its own: it would compete for the disk and processor with whatever the owner is waiting for.
- Many short jobs: thousands of entries on the Jobs page, with nothing to cancel as one.

**Consequences:** The danger ADR-0019 guards against, results credited to audio that has gone, is met for each track
instead: the file is checked before and after measuring, and nothing is saved if its revision has changed. This is how
waveforms already work. A scan waits for one track, at most. Whatever moves or writes files from release 0.7 must
expect a file to be open for reading.

**Verification:** On 2026-12-30, through the real worker and queue: a job queued first, and a simulation queued in the
middle of a run, each ran before measuring went on, no attempt was used, and no finished track was measured twice.
Cancelling part way kept what was done. **Not verified:** two analysis workers at once, or the NAS.
