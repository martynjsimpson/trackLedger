# 0068. A chosen release is one answer and one proposal, applied whole or not at all

**Status:** Accepted — extended by [0096](0096-a-cover-comes-only-from-the-exact-chosen-release.md)
**Date:** 2026-12-28
**Deviates from specification:** No. Extends
[ADR-0060](0060-an-answer-makes-its-own-proposal-and-disturbs-no-other.md)

**Decision:** Choosing a release is an answer about the file, kept in the same log as the others, with its own
copy of the values. It becomes one release proposal for album, album artist, year, track and disc number. If a
locked field would change, or a typed value disagrees, the whole proposal is held back.

**Forced-by:** The five values must be approved together, and nothing already decided may be lost.

**Rejected:**

- One proposal per field, as artist and title have: lets the owner approve an album and refuse its track number,
  which mixes releases.
- Leaving out only the locked field: the result describes no release.
- Letting a chosen release overrule what a copy offers: hides a disagreement. It is a conflict, as in
  [ADR-0061](0061-a-typed-value-or-a-lock-settles-a-field.md).
- Adding the choice to the evidence of the set of copies: ends approvals that have nothing to do with it.

**Consequences:** Release details from copies are proposed exactly as before, under
[ADR-0036](0036-release-details-merge-only-with-a-shared-album.md). A chosen release counts only while the match
it was made for does, so accepting another recording ends it. A typed value that agrees keeps its own proposal
and is left out of this one.

**Verification:** Read in the code on 2026-12-28: conflicts are already found between release proposals for one
file, and proposals from answers are outside the evidence of a set. **Not verified:** the two together, which
needs a test that no existing approval ends.
