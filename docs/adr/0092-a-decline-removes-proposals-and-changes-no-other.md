# 0092. A decline takes proposals away and leaves the identity of every other proposal alone

**Status:** Accepted
**Date:** 2026-12-29
**Deviates from specification:** No — extends [ADR-0029](0029-proposal-identity-is-derived.md) and
[ADR-0060](0060-an-answer-makes-its-own-proposal-and-disturbs-no-other.md)

**Decision:** Declines are a revocable log of their own, and are not part of the evidence fingerprint of a set of
copies. A decline only withholds a value that copies offer: it never limits a match or a typed value. It is made on
the Duplicates page and nowhere else, and rejecting a proposal is not a decline.

**Forced-by:** The answer used to sit on the suggestion and in the fingerprint, so one decline replaced every
proposal of that set and ended approvals of removals unrelated to the value. With a wider reach, it would do so more
often.

**Rejected:**

- Keeping it on the suggestion: suggestions belong to one pair of revisions, and one answer would have to be copied
  to each.
- Treating a rejected proposal as a decline: a proposal can hold five release fields, and rejecting it does not say
  which was wrong. It already refuses that exact change ([0033](0033-owner-decisions-are-a-log-beside-the-proposal.md)).
- Taking the old declines out of the fingerprint at the upgrade: ends approvals in every set that has one.
- Bumping the evaluator version: ends every approval in the library, when a set with no decline concludes the same.

**Consequences:** Declining or taking back asks for a new simulation before anything in that set can be approved. That
simulation withdraws a proposal resting on the declined value and ends its approval; other approvals stay. Declining a
value that had been accepted also withdraws the acceptance, which is part of the fingerprint, so approvals in that set
end as they always have when an accepted value is changed. A value
taken back is proposed again undecided, or still rejected if it had been rejected. Old declined suggestions remain as
part of the fingerprint only and must never be read as answers. What must be simulated
again is found by audio, as the decline is, so it includes a confirmed pair that shares audio with a declined copy.

**Verification:** Run on 2026-12-29 through the present evaluator: for three copies, adding one declined suggestion
removed the genre proposal and also changed the identity of both removals, so no proposal kept its approval.
**Not verified:** the finished evaluator.
