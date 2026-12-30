# 0060. A metadata answer makes its own proposal and leaves the identity of every other proposal alone

**Status:** Accepted — extended by [0068](0068-a-chosen-release-is-one-answer-and-one-proposal.md),
[0092](0092-a-decline-removes-proposals-and-changes-no-other.md), [0100](0100-an-answer-about-a-cover-settles-the-artwork-and-ends-with-its-release.md), [0103](0103-a-measured-value-only-fills-a-blank-and-gives-way-to-every-other-source.md)
**Date:** 2026-12-28
**Deviates from specification:** No — extends [ADR-0029](0029-proposal-identity-is-derived.md)

**Decision:** A proposal from an accepted match or a typed value takes its identity from the file, the field,
its present value and the answer. Answers are not part of the evidence fingerprint of a set of copies, and the
evaluator version does not change.

**Forced-by:** The fingerprint of a set covers everything known about every copy, so adding answers to it
would replace all that set's proposals. Accepting matches would then end approvals of removals that have
nothing to do with tags.

**Rejected:**

- Adding answers to the set's fingerprint — ends unrelated approvals, by the thousand after a bulk acceptance.
- Bumping the evaluator version — ends every approval in the library at the upgrade, for conclusions that have
  not changed.
- Treating every file with an answer as a set of one copy — brings keeper ranking and duplicate rules to a
  file that has no duplicates.
- Letting the owner's answer become an approval directly — skips the step where the old and new values are
  seen together.

**Consequences:** An answer can suppress a proposal drawn from copies, but one that remains is the same
proposal with the same approval. Where a copy already proposes exactly the accepted or typed change, no second
proposal is made. Undoing an answer and giving it again returns the same proposal, undecided. These proposals
name no second file, so anything that shows "the two files" has to allow for one. Any later code that changes
what a set concludes still needs the version bump.

**Verification:** Prototyped on 2026-12-28 inside the real simulation, on 50,000 files with 19,998 duplicate
proposals: 30,000 accepted matches added 10 to 11 s to a run of 11 s, a second run created nothing, and none
of 49,998 approvals ended. **Not verified:** the finished evaluator, or the NAS.
