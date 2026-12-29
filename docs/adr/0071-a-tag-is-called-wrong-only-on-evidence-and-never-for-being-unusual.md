# 0071. A tag is called wrong only on evidence, and never for being unusual

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Applies META-07

**Decision:** A value is reported only if it exactly matches a known stand-in, cannot be what the field holds, or
is contradicted by the file name or an identical copy. A value that might be real needs a second fact before it
is reported. Each field has at most one problem, the most basic one.

**Forced-by:** "Track 10", "Untitled", "1999" and "Unknown Mortal Orchestra" are real names that look like
mistakes. A list with many false entries stops being read.

**Rejected:**

- Matching words such as "unknown" or "various" anywhere in a value: reports real artists.
- Reporting capitals, short names, symbols or numbers: these are style, or names such as "MGMT" and "!!!".
- Reporting every disagreement with a file name: names carry folders, sides, sources and other orders.
- A confidence score for each problem: needs a threshold nobody can check.

**Consequences:** Some mistakes are missed on purpose. A lone "Track 10" by a named artist on a named album is not
reported. Two genres in one field, vinyl track numbers such as "A1" and a genre of "Other" are accepted.
Every problem can say which fact proves it.

**Verification:** 104 cases were run through a prototype on 2026-12-28 with the intended results, including the
real names above and broken against correct accents. The copy check was not prototyped. **Not verified:** the rate
of false reports in the owner's library.
