# 0066. The earliest official artist album wins, and an unclear date goes to review

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Defines the terms of META-09

**Decision:** An artist album is an official release of type Album with no secondary type, credited to an artist
of the recording. The earliest one is chosen, even if a single came out before it. With no artist album, the
earliest official Single or EP so credited is chosen, remix singles included. A date covers the whole period it
names, and a release group is earliest only if its period ends before every other begins.

**Forced-by:** META-09 asks for the earliest verified album without defining any of those words. Dates arrive as
a year, a month, a day or nothing.

**Rejected:**

- Treating 2011 as 1 January 2011: puts a vaguely dated release ahead of one dated that August.
- Taking the earliest release of any kind: many recordings appear first on a compilation or a DJ mix.
- Falling back to a compilation, live album or soundtrack: META-09 names only singles and EPs. These are shown
  as alternatives.
- Ignoring bootlegs and promotional releases altogether: they are shown, but never chosen.

**Consequences:** An extended mix is a recording of its own, so it normally lands on its single. A track that
exists only on compilations, which is common in a DJ library, always goes to review. So does any tie. A release
that disagrees with a year, track number or album artist already in the file goes to review too.

**Verification:** Sixteen made-up cases were run through a prototype on 2026-12-28, covering partial and missing
dates, types, status and credit, and gave these results. **Not verified:** the share of the owner's tracks that
would be clear, because no real library data may be sent.
