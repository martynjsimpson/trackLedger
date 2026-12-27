# 0048. Verified progress is unavailable, not zero, until changes can be carried out

**Status:** Accepted
**Date:** 2026-12-27
**Deviates from specification:** No — carries out PLAN-08 and CAT-08

**Decision:** Verified progress means changes carried out and then checked against the files. Until an executor
exists it is reported as unavailable, with no count. Approvals, confirmed batches and projected results never
count towards it, and it is never combined with a projected figure.

**Forced-by:** PLAN-08 requires verified progress beside projected remaining issues, and nothing can be carried
out before release 0.7.

**Rejected:**

- Zero — reads as work that failed to happen, when none could.
- Counting approvals or decisions as progress — the owner would see progress while no file has changed.
- Comparing issue counts between scans — edits made outside TrackLedger would appear as its work, and no
  history of those counts is kept.
- Leaving it out — PLAN-08 asks for it, and its absence would leave the projection looking like the result.

**Consequences:** Release 0.7 must supply the count from operations it has verified, not from ones it has
started, and may only then show zero. The issue counts as they are now remain the observed state beside the
projection.

**Verification:** Read, not run: no code path in this release writes to a music file, and no stored record says
that a change was carried out.
