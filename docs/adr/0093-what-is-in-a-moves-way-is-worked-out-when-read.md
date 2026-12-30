# 0093. What is in a move's way is worked out when read, against the whole library

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — carries out EXEC-05; extends
[0038](0038-invalid-approvals-are-found-when-read.md) and
[0040](0040-whole-library-planning-queries-constrain-the-planner.md)

**Decision:** Whenever a move's validity is read, its destination is compared with every file in the catalogue
and every other current move that has not been rejected. The move does not count while anything else holds that
name, or a file or folder name too close to it, unless a current change the move waits for will clear it.

A move into a folder name that some present file still uses in another spelling is valid but waits until every
such file's own move or removal is approved, valid and itself ready. Readiness is the largest set of approved,
valid proposals in which every member's needs are met within the set, so the files of one folder never
deadlock each other. This is worked out when read and is not stored as dependencies.

**Forced-by:** A scan, a rejection or a withdrawn rejection can put something in the way of a move after it was
planned, and none of them touches the move.

**Rejected:**

- Checking only when moves are planned — a collision that appears later could be approved.
- Marking the affected moves when something changes — each present and future writer would have to remember to,
  and a missed one would allow the approval.
- Reporting it as a conflict between proposals — one late collision would stop every other approved change from
  going into a batch, and a file in the way is not a proposal the owner can reject.
- Storing the files of a respelled folder as dependencies of each other — a batch's order allows no loops.
- A unique constraint on destinations — it cannot see files, folders, or names that differ in capitals.

**Consequences:** Judging one move costs about as much as judging all of them, so nothing may check moves one by
one. Every query built on proposal validity, however few it asks about, turns off nested loops for its
transaction; this replaces the exception 0040 made for short lists. Something on the disk that the catalogue
does not list is not seen: the executor in 0.7 must look for itself and never overwrite.

**Verification:** Prototyped on 2026-12-30 on PostgreSQL 16, on busy development hardware, with 53,750 files,
44,000 other proposals and 45,000 moves. A new file at the destination, one differing only in capitals, a
folder differing only in capitals, a file named as a needed folder and a folder named as the file were each
found, and an unrelated new file affected nothing. An approval was refused after a late collision. Checking one
move or fifty took about 0.9 s; with nested loops on and no statistics it was stopped at 60 s. **Not
verified:** the NAS, or the finished implementation.
