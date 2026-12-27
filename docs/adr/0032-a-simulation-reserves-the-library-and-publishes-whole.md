# 0032. A simulation reserves the library, and its proposals become current all at once

**Status:** Accepted
**Date:** 2026-12-27
**Deviates from specification:** No — extends [ADR-0019](0019-one-library-operation-at-a-time.md) to a third
kind of operation

**Decision:** Simulation is a worker job that takes the library reservation, writes unpublished drafts in
bounded transactions, and makes them current in one short transaction at the end. Until then, and if it never
gets there, the current proposals are those of the last completed run.

**Forced-by:** Bounded transactions and a consistent result pull against each other. Proposals written as they
are found would leave a cancelled run showing a mixture of two policies, and the step that retires proposals
not seen in this run is only correct if the run saw everything.

**Rejected:**

- One transaction for the whole run — consistent, but it holds a snapshot and row locks for as long as a large
  library takes, and shows no resumable progress.
- Publishing each batch as it commits — "current" would mean nothing while a run is active or after one fails.
- Running without the reservation, as recording review does — an analysis rebuilding groups halfway through
  would split one simulation across two evidence sets.
- Publishing a partial result when the proposal limit is reached — proposals for the part not reached would
  either be wrongly retired or wrongly kept.
- Reading the library to check sources first — makes planning depend on the mount and brings file access into
  the job; source identity is revalidated before execution instead.

**Consequences:** Scans, analyses and simulations exclude each other. A run that is cancelled, crashes or
exceeds its limit changes nothing the owner can see; the next run discards the leftover drafts and closes the
abandoned run record. Hitting the limit is therefore a failure with a message naming the setting, not a
shorter answer. The owner can still record decisions during a run, since those do not take the reservation, so
a published result may already be behind them; readers must report that, and approval must recheck it.
Simulation opens no file and starts no subprocess, so no transaction can span either.

**Verification:** Draft rows and the publishing statements were run on 2026-12-27 against a disposable
PostgreSQL 16: a run stopped before publishing left the previous proposals current and its own rows as drafts,
and the next run removed them and published normally. **Not verified:** duration, lock time and the default
limit at library scale, nor the reservation's behaviour with the new kind.
