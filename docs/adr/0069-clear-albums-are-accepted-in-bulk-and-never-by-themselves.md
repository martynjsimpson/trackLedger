# 0069. Clear albums are accepted in bulk and never by themselves

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Applies [ADR-0034](0034-bulk-decisions-act-on-a-stored-preview.md) to albums

**Decision:** The policy only suggests an album. The owner accepts the clear ones together from a stored preview
with an exact count, and settles the rest one at a time. In bulk only blanks and placeholder albums are filled.

**Forced-by:** A run can suggest thousands of albums, and each has to be explained and refusable.

**Rejected:**

- Turning clear albums into proposals without an answer: every later change to MusicBrainz or to the policy would
  change or end proposals, and approvals with them.
- One at a time only: not practical for thousands.
- Including the unclear ones in bulk: accepts a choice the policy declined to make.

**Consequences:** Two steps remain, accepting the album and approving the proposal, as for matches. A later change
to the policy marks suggestions out of date and leaves accepted albums alone. Tracks that change after the
preview are skipped and counted.

**Verification:** Storing and confirming a preview was measured in
[ADR-0034](0034-bulk-decisions-act-on-a-stored-preview.md). **Not verified:** on album rows, or on the NAS.
