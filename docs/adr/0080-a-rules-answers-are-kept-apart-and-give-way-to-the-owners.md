# 0080. A rule's answers are kept apart from the owner's, and give way to them

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Extends [ADR-0059](0059-the-owners-metadata-answers-are-a-log-about-the-file.md)

**Decision:** What a saved rule accepts is stored in its own table, written by the worker and worked out again
from the stored matches each time rules are applied. Any answer the owner gave about that track comes first.

**Forced-by:** A rule has to accept tracks found later, when only the worker is running, and the worker may not
write the owner's answers.

**Rejected:**

- Letting the worker add rows to the owner's log: nobody could then tell for certain what the owner said, and
  revoking a rule would mean ending thousands of rows.
- Working rules out on every read: every list, count, album search and simulation would repeat the same logic.
- Applying a rule only when the owner presses a button: that is bulk acceptance, which exists already.

**Consequences:** Revoking a rule stops all its answers at once. A track it had accepted is waiting again, and its
proposals go at the next simulation. If a new lookup makes a match uncertain, the rule no longer accepts it. A rule
and the owner choosing the same match give the same proposal, so moving from one to the other ends no approval.

**Verification:** Prototyped on 2026-12-28 on development hardware: 10,452 rule answers, each with a copy of its
match, were written in 0.6 s among 50,000 tracks. **Not verified:** a simulation over rule answers, or the NAS.
