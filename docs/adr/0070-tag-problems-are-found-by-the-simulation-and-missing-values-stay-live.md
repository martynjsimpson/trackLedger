# 0070. Tag problems are found by the simulation, and missing values stay a live count

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No

**Decision:** Each simulation checks every track's tags and stores the problems it finds, replacing those of the
run before. "Once approved" is worked out when read: a problem is gone when an approved change sets that field.
Missing artist, title and album are not stored; the existing counts and lists for them are reused.

**Forced-by:** The rules read whole folders, copies and the library's spellings, which a query cannot do in a
second. A page must show the figure now and once approved, and one thing must not have two counts.

**Rejected:**

- Working everything out at query time: needs text rules and library-wide grouping that SQL cannot express.
- Storing problems at scan time: a scan sees one file, and an upgrade would need every file read again.
- A separate job: one more thing to run, able to disagree with the simulation about the same tags.
- Checking the whole approved library again for the second figure: takes seconds on every page.

**Consequences:** Nothing is known until a simulation has run, and the page says how old the figures are. A
problem disappears at once when its file changes. An approved value that is itself wrong is still counted,
because proposals are checked too. A new spelling clash that approved values would create appears only after they
are carried out. The second figure counts recorded approvals, including any that is held up.

**Verification:** Prototyped on 2026-12-28 in the real simulation, 50,000 files, PostgreSQL 16, development
hardware: checking took 2 s of the run and 10,465 problems were stored in under 0.5 s. Both counts together had
a 95th percentile of 0.38 s, and a deep page 0.90 s. **Not verified:** the NAS, or the finished tables.
