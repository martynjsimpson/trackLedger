# 0094. A planned move is identified by its file and its two paths; what it rests on is kept beside it

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — extends [0029](0029-proposal-identity-is-derived.md); carries out
[0052](0052-moves-are-planned-from-a-preview-and-give-way-to-removals.md)

**Decision:** A move's identity is its file, that file's revision, the present path and the new path. The
template version, the tag approvals used and the time of the preview are not part of it. They are stored beside
the move and replaced each time the same move is planned again.

**Forced-by:** 0052 keeps an approval when planning again gives the same path. 0029 puts the rule-set version in
every identity, which would make each saved template a new set of moves.

**Rejected:**

- The usual identity, with approvals copied to the new move — an approval would exist that the owner never gave
  to that proposal.
- Leaving the template version out and not recording it — a move from an old template would go on counting.
- Storing what it rests on in the move itself — the content of a proposal never changes.

**Consequences:** An approval of a move is of the path, not of the reason for it. A rejection also lasts: the same
move is not offered again until the owner withdraws the rejection. Planning again must replace the record of
what a move rests on, including what it waits for, even when nothing else changes. A later release that changes
how paths are made has to end the existing moves itself.

**Verification:** Prototyped on 2026-12-30: 45,000 approved moves planned again with the same result kept every
approval and ended none, and a rejected move stayed rejected. Saving another template stopped all 45,000
counting. **Not verified:** the finished implementation.
