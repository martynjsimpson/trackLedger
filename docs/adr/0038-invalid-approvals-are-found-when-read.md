# 0038. An approval's validity is judged when read, and simulating again is the revalidation

**Status:** Accepted — extended by [0093](0093-what-is-in-a-moves-way-is-worked-out-when-read.md)
**Date:** 2026-12-27
**Deviates from specification:** No — extends [ADR-0033](0033-owner-decisions-are-a-log-beside-the-proposal.md);
PLAN-06

**Decision:** Whether an approval still holds is worked out from current facts each time it is read. One that
does not hold is shown as needing revalidation and stops counting immediately, but its record is not altered.
Simulating again settles it: the approval holds again if the same proposal is reached, and is otherwise ended
and recorded.

**Forced-by:** A scan, an analysis, a review decision or a rule change can each undermine an approval, and
each is a different writer. PLAN-06 asks for affected approvals to be invalidated and marked.

**Rejected:**

- Each writer ending the approvals it affects — four places to keep right, and an unreachable share would
  permanently end approvals that are sound once it returns.
- A stored "needs revalidation" mark — a second record of a derived fact, which can disagree with it.
- A separate revalidation action — only the rules can say whether a proposal still follows, and running them
  is a simulation.
- Moving an approval to the replacement proposal — approves what nobody has seen.

**Consequences:** The evidence now includes the whole set of copies a proposal was drawn from, so a copy
joining, leaving or changing invalidates it even when it is neither the file changed nor the file kept. After a
simulation, replacements for ended approvals are undecided and must be findable as a group, or a rule change
would leave the owner to find thousands of them again. One case is missed until the next simulation: a third
copy replaced by another in one analysis, leaving the count the same. The check can also pass an approval
that the next simulation ends, because the simulator compares more than these facts.

**Verification:** Prototyped on 2026-12-27 as for
[ADR-0037](0037-projected-state-is-computed-when-read.md). A copy joining a known group, a copy joining through
a new group, a group disappearing, a copy going missing and a copy being re-read were each detected, for that
set alone; an equal-count replacement was confirmed missed. Checking about 102,000 proposals took 0.8 s.
**Not verified:** the finished implementation.
