# 0041. A conflict that touches an approved proposal blocks the batch

**Status:** Accepted
**Date:** 2026-12-27
**Deviates from specification:** No — reads PLAN-04; extends [ADR-0035](0035-contradictory-proposals-cannot-both-be-approved.md)

**Decision:** A batch cannot be put together while any approved proposal is in an unresolved conflict; the
refusal names every proposal involved. A conflict among proposals nobody has approved does not block. An
approval that has lapsed, or that waits on another decision, is left out and reported.

**Forced-by:** PLAN-04 says conflicting proposals must be resolved "before a plan can run" and does not say
whether that means every conflict in the library or those in the plan. ADR-0035 expected a contested approval
to be left out; the acceptance criterion says it blocks.

**Rejected:**

- Any conflict in the library blocks — one undecided question about one track would hold up thousands of
  settled changes, and none of its proposals could enter the batch anyway.
- Leaving a contested approval out and carrying on — the owner approved it, so dropping it answers a question
  they have to answer.
- Blocking on lapsed or waiting approvals too — neither is a contradiction, and approving removals first is an
  ordinary order of work.

**Consequences:** This is a product reading, and the owner may prefer the stricter one; changing it is one
condition. Neither reading can put a contradicted change into a batch. The owner clears a block by rejecting
the other side or withdrawing the approval. The approved view and the batch can differ, so the number left out
has to be shown.

**Verification:** Prototyped on 2026-12-27 on a disposable PostgreSQL 16 with the real conflict and validity
code: a conflict between undecided proposals did not block, and one with an approved proposal did, naming both
sides. Approved removals waiting on an undecided transfer were left out. **Not verified:** the finished
implementation.
