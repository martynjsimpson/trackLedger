# 0059. The owner's metadata answers are a log about the file, and an accepted match keeps its own copy of the values

**Status:** Accepted — extended by [0080](0080-a-rules-answers-are-kept-apart-and-give-way-to-the-owners.md), [0100](0100-an-answer-about-a-cover-settles-the-artwork-and-ends-with-its-release.md)
**Date:** 2026-12-28
**Deviates from specification:** Yes — replaces §4's per-field decision table with one log of answers

**Decision:** Accepting a match, rejecting one, saying none is right, typing a value and locking a field are
rows in one log, each about a file and the revision it was made against, revoked rather than deleted. An
accepted match stores the values chosen from it. A match or a typed value counts only while the file is at
that revision; a lock or a rejection keeps counting.

**Forced-by:** A new lookup replaces a file's candidates and the cache expires, while an answer has to outlive
both. An answer about a file that has changed must not be applied silently.

**Rejected:**

- Pointing at the candidate row — the next lookup deletes it.
- One current-state row per file — loses what was withdrawn and when, against
  [ADR-0033](0033-owner-decisions-are-a-log-beside-the-proposal.md).
- Attaching the answer to the recording, for every copy — says that copies are the same recording without
  anyone having judged it.
- Ending every kind of answer when the file changes — unlocks a field the owner protected; a lock and a
  rejection can only prevent something, so keeping them is the safe side.

**Consequences:** A field is either typed or locked, never both. A file with an answer is shown by that
answer, before anything the last lookup says. Copies are answered separately. The executor in 0.7 will itself
change revisions, and must carry answers over to what it wrote, or every answer would ask for another look.

**Verification:** Prototyped on 2026-12-28 on a disposable PostgreSQL 16 on development hardware, with 50,000
files, 250,000 candidates, 30,000 accepted matches and 5,000 rejections: counts had a 95th percentile of 0.27
s and a deep page 0.34 s. **Not verified:** the finished tables, or the NAS.
