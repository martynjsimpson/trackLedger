# 0079. An unmatched track joins an artist only by the owner's word

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No

**Decision:** A track without an accepted match can be covered by a mapping only if the owner ticks its exact
spelling for that artist. The spelling is not offered, and stops working, if it belongs to another known artist
too.

**Forced-by:** Many tracks will never have a match, and a name alone is not evidence of who the artist is. The owner
may well know.

**Rejected:**

- Leaving them out: the library keeps both spellings, which is what this was meant to end.
- Including them when the spelling is the same: groups by name alone.
- Asking track by track: hundreds of questions with one answer.

**Consequences:** These tracks are counted apart and are never ticked beforehand. If a second artist with that
spelling turns up later, proposals for unmatched tracks stop and the page says why; tracks with a match are not
affected. Tracks added later with exactly that spelling get a proposal.

**Verification:** **Not verified** by running it. It reads the same stored tags as the rest.
