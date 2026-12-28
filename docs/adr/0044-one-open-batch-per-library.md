# 0044. A library has at most one open batch, and the owner can always close it

**Status:** Accepted
**Date:** 2026-12-27
**Deviates from specification:** No

**Decision:** At most one batch per library is open, whether it is a draft or confirmed. It holds everything
approved that is ready at that moment. A draft can be discarded and a confirmed batch withdrawn at any time,
and closing either changes no approval.

**Forced-by:** Nothing carries a batch out until release 0.7, so a confirmed one may wait for months while the
owner goes on deciding. Something has to say whether one proposal can be in two batches.

**Rejected:**

- Several open batches — needs rules for overlap and for dependencies between batches, and could carry one
  change out twice.
- One draft beside one confirmed batch — the draft would repeat everything in the confirmed one.
- Letting a new batch replace the old one automatically — ends a confirmation without the owner asking.
- Expiring drafts, as previews do — the check at confirmation already catches what an expiry would, and a
  large review can take days.

**Consequences:** Adding a later approval means closing the open batch and assembling again, which takes
seconds and needs a new confirmation. Choosing only part of what is approved is not offered; the owner narrows
a batch by withdrawing approvals. Release 0.7 will probably want smaller first batches, and must also decide
when a batch being carried out stops being open.

**Verification:** On 2026-12-27 the database refused a second open batch in the prototype. The remainder is
reasoned, not run.
