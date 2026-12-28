# 0035. Two proposals that contradict each other can never both be approved

**Status:** Accepted — extended by [0041](0041-a-conflict-touching-an-approval-blocks-the-batch.md)
**Date:** 2026-12-27
**Deviates from specification:** No — stricter than PLAN-04, which requires resolution only before a plan runs

**Decision:** A proposal cannot be approved while one it contradicts is undecided or approved. The owner
resolves a conflict by rejecting the other side, or in one step by approving one and naming the proposals
rejected with it. Rejected proposals take no part in conflicts.

**Forced-by:** [ADR-0031](0031-removal-is-settled-over-identical-audio-and-otherwise-held.md) keeps every
contradictory proposal and leaves the choice to the owner, so something has to say what counts as choosing.

**Rejected:**

- Allowing both and refusing at batch assembly — every projection of the approved state would first have to
  decide what two contradictory approvals mean.
- Rejecting the other side automatically — a decision the owner did not make, recorded as theirs.
- Bulk approval choosing a side — resolves by ordering, silently.

**Consequences:** The approved set is always free of contradiction, so projection and batch assembly can rely
on it. Only opposite sides count: two removals that rely on the same kept copy do not contradict each other
merely because a third would remove that copy. Withdrawing a rejection, or a new simulation, can put an
undecided proposal in conflict with an approved one; the approval stands and is shown as contested, and batch
assembly must leave it out until settled. An approved removal whose tag transfer is still undecided is
allowed and flagged, since the owner may work in any order; batch assembly must check that too.

**Verification:** Reasoned from the code on 2026-12-27, not run. The existing conflict query reports everyone
involved in a conflict but not which side each is on, so it has to be extended. The rule holds only if every
decision is made under the same lock that publication takes.
