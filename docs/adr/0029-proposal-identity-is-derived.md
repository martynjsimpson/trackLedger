# 0029. A proposal's identity is derived from what it proposes and what it rests on, and its content never changes

**Status:** Accepted — extended by [0060](0060-an-answer-makes-its-own-proposal-and-disturbs-no-other.md),
[0092](0092-a-decline-removes-proposals-and-changes-no-other.md), [0094](0094-a-planned-move-is-identified-by-its-file-and-its-two-paths.md)
**Date:** 2026-12-27
**Deviates from specification:** No — implements `TECHNICAL_ARCHITECTURE.md` §8's "use stable keys from
canonical parameters and revision to avoid duplicates" and `PRD.md` PLAN-03

**Decision:** A proposal is a row in the baseline's `action` table whose identity is derived from its type,
target revision, canonical parameters, governing rule-set versions and a fingerprint of every fact the rules
consulted; its content is immutable, and a simulation only ever changes its status.

**Forced-by:** PLAN-03 requires a rerun over unchanged evidence to add nothing, while PLAN-04 requires any
change to revision, policy or evidence to invalidate what was approved. Those are one requirement if identity
includes the inputs and two mechanisms if it does not. A revision id alone is not enough of an input, because
[ADR-0014](0014-per-format-reader-versions.md) refreshes tags and technical properties in place under an
unchanged revision.

**Rejected:**

- A generated id with a "does one like this exist" check — a race, and every later approval would hang off an
  identity that a rebuild could replace.
- Identity from target and type alone, updating the row when evidence moves — an approval would then silently
  come to cover parameters nobody approved.
- Deleting and rewriting proposals each run — loses the ids that approvals and a frozen batch must reference.
- Fingerprinting run ids, row ids or timestamps — a rerun of analysis that concluded the same thing would
  invalidate everything.
- A separate `proposal` table beside `action` — two rows for one intention, to be kept in agreement for ever.

**Consequences:** A rerun finds its own rows and is a no-op. Changed evidence or a new rule-set version
yields a new proposal and leaves the old one `stale`, recorded as superseded where a current proposal answers
the same question and as no longer proposed where none does. A stale proposal whose exact inputs return
becomes current again under its original id, and when approvals exist it must come back unapproved. The
fingerprint covers the whole set of copies the rules looked at, so adding one more copy of a track re-issues
that track's proposals and no others: deliberately conservative. Behaviour changed in code without a new rule
set must bump the evaluator version that is part of the identity, or old conclusions keep their ids. Stale
rows accumulate, and nothing prunes them. Approval, projection and batch assembly can all be added beside
this table, because what they reference cannot change underneath them.

**Verification:** The insert-or-touch and status-reconciliation statements were run on 2026-12-27 against a
disposable PostgreSQL 16 with a cut-down schema. A second identical run left the same rows and ids; changed
evidence left the old row superseded; a vanished condition left its rows no longer proposed; restoring the
original inputs made the original row current again. **Not verified:** the real schema, the fingerprint
composition, and volume on a 45,000-file library. Those belong to WORK-007's tests.
