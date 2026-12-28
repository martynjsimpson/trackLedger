# 0051. A path preview is computed once and stored, and only the newest is kept

**Status:** Accepted
**Date:** 2026-12-27
**Deviates from specification:** No

**Decision:** Previewing a template over the library stores one row per track with its present path, its
projected path and its outcome, and every page, filter and clash list reads those rows. A preview states the
approvals it used and says when something has changed since. Only the newest is kept for each library.

**Forced-by:** Whether one path clashes depends on every other file, so no single page can be computed alone,
and the later planning step needs an exact set to act on.

**Rejected:**

- Computing the whole library for every page — about five seconds a page on development hardware.
- A cache in the API process — lost on restart, and wrong as soon as an approval changes unless every input is
  checked.
- Storing projected paths on the file — a second copy of approved state, against
  [0037](0037-projected-state-is-computed-when-read.md).
- A background job — not needed at the measured time; it is the next step if the NAS is too slow.

**Consequences:** A preview can be out of date, and must be made again rather than refreshed. It is a report:
it is not a proposal, and nothing may be carried out from it.

**Verification:** Prototyped on 2026-12-27 on a disposable PostgreSQL 16 on development hardware: 50,001 tracks,
5,000 other files and 100,000 proposals took 4.6 to 5.0 s and 22 MB; pages took under 0.1 s. **Not verified:** the
NAS, or the finished route.
