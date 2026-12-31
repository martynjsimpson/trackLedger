# 0110. The newest decision made by hand about a copy counts in every identical-audio group, and a bulk accept never replaces one

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — carries out DUP-04, and refines
[0031](0031-removal-is-settled-over-identical-audio-and-otherwise-held.md)

**Decision:** A decision made by hand about a copy ends every earlier decision about that copy in its other byte,
payload and decoded groups, wider or smaller, in the same transaction. The ended ones stay in the history. A bulk
accept ends only decisions a bulk accept made, and skips a group where it would contradict one made by hand. No answer
is written into the other groups: whether a wider group settles a smaller one is worked out when read.

**Forced-by:** Decisions are stored for each group, and a Keep in any group stops a removal. An earlier Keep in a
smaller group therefore held a copy that the owner had since marked Not wanted in the wider one.

**Rejected:**

- Working out which decision wins each time they are read: every reader needs the rule, and one that forgets it proposes
  a wrong removal.
- Copying the wider answers into each smaller group: records answers nobody gave, misses groups found later, and
  leaves them behind when the wider answer is withdrawn.
- Letting only the wider group win: a later choice made by hand in the smaller group would be ignored or held.
- Letting a bulk accept replace anything: discards a considered choice without showing it.

**Consequences:** "A file the owner chose to keep in any group is never proposed for removal" in 0031 now holds for
decisions still in force, and mostly concerns confirmed pairs, which this never touches. Contradictions stored before
this release stay held until one is decided again. Withdrawing the wider answers does not bring the earlier ones back:
the smaller group waits for a decision again, as it does if the wider group goes. Every stored decision already says
whether a bulk accept made it; any that did not say so would be treated as made by hand.

**Verification:** Read in the code and its history on 2026-12-30: both bulk routes have marked their decisions since they
were first written, and everything else is marked as the owner's. Prototyped on a disposable PostgreSQL 16 with the
real simulation rules: after a smaller Keep and then the wider group, both unwanted copies were proposed for removal
and nothing was held; a bulk accept replaced a bulk Keep and was refused over one made by hand; a later Keep by hand
in the smaller group was respected. Finding 6,000 settled groups among 16,000 took 0.07 to 0.18 s. **Not verified:** the
finished code, or the owner's stored decisions.
