# 0058. A lookup result is out of date when the facts it recorded no longer hold, judged when read

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No — carries out PLAN-06

**Decision:** Each result records the file revision, the artist and title in the file, the approvals of those two
fields, and the version of the matching rules it used. Lists compare those records with the present ones; they do
not work out the approved values again.

**Forced-by:** A scan, an approval, a revocation or a simulation can each change what a lookup should have asked,
and lists must answer within a second at 50,000 files.

**Rejected:**

- Comparing with the approved values themselves — working those out for the whole library took 3 to 4.5 s.
- Marking results when something changes — several writers to keep right, the reason
  [ADR-0038](0038-invalid-approvals-are-found-when-read.md) rejected it for approvals.
- Storing approved values on the file — a second copy, against
  [ADR-0037](0037-projected-state-is-computed-when-read.md).

**Consequences:** An approval that has stopped holding, but has not yet been settled by a simulation, still counts
in the lists. Until then a result based on it is not marked, and a file it would remove is not listed. A lookup
always uses the exact approved state. Approving a value equal to the one in the file marks the result although
nothing changed; looking it up again is then usually answered from the cache.

**Verification:** Prototyped on 2026-12-28 on a disposable PostgreSQL 16 on development hardware, with 50,000 files,
25,000 approved removals and 25,000 approved artist changes: counts, totals, pages and a search had a 95th
percentile of 0.15 to 0.30 s. The exact approved state took 2.3 to 3.5 s, plus 0.5 to 1.0 s to select the files.
**Not verified:** the finished queries, or the NAS.
