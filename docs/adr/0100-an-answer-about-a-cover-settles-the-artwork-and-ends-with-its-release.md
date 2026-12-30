# 0100. An answer about a cover settles the file's artwork, and ends with the release it came from

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — extends
[ADR-0059](0059-the-owners-metadata-answers-are-a-log-about-the-file.md),
[ADR-0060](0060-an-answer-makes-its-own-proposal-and-disturbs-no-other.md) and
[ADR-0061](0061-a-typed-value-or-a-lock-settles-a-field.md), which had no lock for artwork

**Decision:** Using a found cover, keeping what the file has, and removing its front cover are one answer in the
owner's log. While it counts, copies offer that file no other image. A found cover counts only while its release is
still the one settled for the track. Use and Remove also end when the file changes; Keep does not.

**Forced-by:** Changing or withdrawing a release must end the proposals that rested on it, and artwork can now be
offered by both copies and a provider.

**Rejected:**

- Proposing found covers without an answer: replaces the owner's choice with the archive's.
- Showing a chosen cover and a copy's as a conflict: the owner has just chosen, so it would ask twice.
- Ending the answer in the log when the release changes: a rule can change a release with no action by the owner, and
  every place that does so would have to remember.
- A new evaluator version: ends every approval in the library, when only files with such an answer conclude otherwise.

**Consequences:** Only the front cover is ever changed; other pictures stay. A file with several possible front covers
offers only Keep. Choosing the same release again brings the answer back. A proposal can now take artwork away, which
every count of missing artwork must allow for. Declining an image on the Duplicates page limits what copies offer, not
what the owner picks here.

**Verification:** Run on 2026-12-30 through a prototype of the evaluator: changing and withdrawing the release each
blocked the cover's proposal at once and removed it at the next simulation; a removal of another copy kept its
identity and stayed approvable throughout; the copy's own image proposal returned with its old identity when the
answer was undone. **Not verified:** the finished evaluator.
