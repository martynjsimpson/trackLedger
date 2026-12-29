# 0078. Chosen names go through the one artist and title rewrite

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Extends
[ADR-0074](0074-tidying-comes-last-and-proposes-artist-and-title-together.md)

**Decision:** When a track is tidied in a simulation, chosen names are written first and the credit is tidied after.
Both come out as one proposal, which can now also cover the album artist. A proposal rests on the credit rule set
only if tidying changed something, and on a mapping only if a chosen name did.

**Forced-by:** A second proposal for the artist field would conflict with tidying, or be hidden by it.

**Rejected:**

- A proposal of its own for each name: two changes to one field, and one would block the other.
- Applying the name when a match is accepted: later tracks and later edits would be missed.
- Leaving out the album artist: one artist would still get two folders once files are renamed.
- Changing the album artist inside a release proposal: ends the approval of that release.

**Consequences:** Names work with tidying switched off. Choosing a name replaces a track's earlier tidying proposal,
so an approval of it ends; the preview counts these first. An album artist that a release proposal will set is left
until that has been carried out. Names are changed only where the credited artist is found, standing alone, in the
text; otherwise the track is listed and nothing is proposed.

**Verification:** Prototyped on 2026-12-28: finding and replacing names on 50,000 tracks took 6.3 s, and tidying
accepted the result. **Not verified:** the two together in a simulation, or the album artist.
