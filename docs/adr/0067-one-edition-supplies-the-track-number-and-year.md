# 0067. One edition supplies the track number and year

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No

**Decision:** Within the chosen release group, one edition supplies every value. It is taken from the group's
earliest year, preferring digital, then CD, then anything else; then the most common title and credit; then the
earliest date; then the lowest ID. The year written is that edition's, as four digits.

**Forced-by:** Editions of one album differ in track numbers, discs, titles and years. The five values have to
come from one of them.

**Rejected:**

- Sending every group with several editions to review: that is most albums, and the differences are small.
- The very earliest edition: is often a vinyl pressing, which splits an album over more discs.
- The most complete or deluxe edition: moves the year and the track number away from the original.
- The group's first release date with an edition's track number: mixes two sources.

**Consequences:** The same releases always give the same choice. A choice between editions is not a
reason for review, but the others are listed and can be chosen. The country of release is shown and
not used.

**Verification:** Prototyped on 2026-12-28 with made-up editions: vinyl and digital on one day, and a later deluxe
edition. **Not verified:** against real release groups.
