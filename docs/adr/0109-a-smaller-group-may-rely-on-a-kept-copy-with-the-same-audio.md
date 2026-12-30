# 0109. A smaller group may be left with no copy of its own while a copy with identical audio is kept

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — carries out DUP-06, and extends
[0031](0031-removal-is-settled-over-identical-audio-and-otherwise-held.md)

**Decision:** Whether a decision leaves a copy is judged over everything proven to have the same audio by byte,
payload and decoded groups. A group may lose every copy of its own only if a playable copy elsewhere in that set is
marked Keep or Also keep and is not marked Not wanted in any group. A confirmed pair is judged on its own two files
and never supplies that copy. Making and withdrawing a decision use the same rule.

**Forced-by:** A byte-identical group is always inside a wider group. Checked one group at a time, the ordinary choice
of a keeper outside the smaller group was refused, although the simulation already settles both as one set.

**Rejected:**

- Checking each group alone: the fault being corrected.
- Checking only the wider group: the wider one can change or go, and nothing would then protect the smaller one.
- Counting an undecided copy outside the group: the last copy would rest on something nobody chose to keep.
- Reaching through a confirmed pair: treats a judgement about two files as proof of identical audio, which
  [0018](0018-equality-groups-and-fuzzy-pairs.md) refuses.

**Consequences:** Withdrawing a Keep can now be refused, where another group relies on it; the owner withdraws the Not
wanted answers first. A copy marked Not wanted in a confirmed pair cannot be the one kept for its identical copies,
whichever was decided first. A pair whose two files would both go is still refused, even if one of them has an
identical copy that is kept. A missing or changed file does not count as a kept copy. If the kept copy later changes or
goes, nothing is removed: the simulation finds no survivor and holds the set.

**Verification:** Prototyped on 2026-12-30 on a disposable PostgreSQL 16 with the schema at 0024. The present code
refused the nested case; the rule accepted it. It refused marking the kept copy Not wanted, withdrawing its Keep, and
either order of a pair that marks it Not wanted. Of two contradicting requests made at once, the second waited and was
refused. **Not verified:** the finished code, or the owner's 287 groups.
