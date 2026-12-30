# 0046. A workspace count is the total of the list it opens, and a proposal is at exactly one stage

**Status:** Accepted — refined by [0095](0095-moves-are-counted-and-listed-apart.md), [0106](0106-a-measured-value-to-check-is-approved-one-at-a-time.md)
**Date:** 2026-12-27
**Deviates from specification:** No — carries out PLAN-08 and CAT-08

**Decision:** Every figure in the six workspace states is the total of a filter that the page it opens applies
too, from one definition. Each figure names its own unit, and figures are never added together. Each current
proposal that is not rejected is at exactly one stage, worked out when read: ready to approve, needing a
choice, approved and ready, or held up.

**Forced-by:** PLAN-08 names six states without saying what is counted in each. The work in them is files,
jobs, pairs, groups and proposals, which share no unit.

**Rejected:**

- One number per state, counted in files — a file in three candidate pairs is one file and three decisions, and
  no review page lists files.
- One number per state, adding unlike things — nothing the owner can open has that total.
- Overlapping proposal states — the same change would be counted as approved and as a problem.
- Storing the stage — a scan or a rule change alters it without touching the proposal, as
  [ADR-0038](0038-invalid-approvals-are-found-when-read.md) found for approvals.

**Consequences:** A state can carry more than one figure; "needs your judgement" has three. One track can
appear behind several figures, in different units. "Approved and ready" is the same set a batch would take, so
an approval that waits on another decision counts as held up although the approved projection includes it. A
new stage or figure needs its filter first. The figures cost as much as the projection and are loaded after the
page.

**Verification:** Prototyped on 2026-12-27 over the real validity, conflict and projection code, on PostgreSQL
16, development hardware, 50,000 files and 100,000 proposals. The four stages and the rejected ones added up to
every proposal, with a conflict among undecided proposals and one touching an approval present. The approved
and ready count equalled what batch assembly takes (58,592). All figures together took 3.2 to 3.9 s, against 3.0
to 3.2 s for the projection alone. **Not verified:** the finished implementation, or the NAS.
