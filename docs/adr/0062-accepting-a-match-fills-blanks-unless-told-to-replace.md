# 0062. Accepting a match fills blanks, and replacing a value is chosen field by field when accepting

**Status:** Accepted — extended by [0074](0074-tidying-comes-last-and-proposes-artist-and-title-together.md)
**Date:** 2026-12-28
**Deviates from specification:** No

**Decision:** Accepting a match records which recording the file is. Artist and title are filled only where
the file has none; replacing either is a separate choice made at that moment and stored with the answer. The
provider's title and artist credit are used as given, joined as credited.

**Forced-by:** A useful value must not be replaced without an explicit choice, and an acceptance has to mean
the same thing each time the simulator reads it.

**Rejected:**

- A library-wide "prefer MusicBrainz" setting — one switch that rewrites thousands of good values.
- Choosing when approving the proposal — every accepted match would then propose a replacement nobody asked
  for.
- Moving "feat." guests into the title now — the owner has not chosen a format, and it needs its own rules.
- Leaving out a guest credit until that release — loses information the provider gave.
- Album, year and track number from a listed release — no release has been chosen.

**Consequences:** A track whose artist and title are filled in, which is every track found by searching, gets
no proposal from acceptance alone. The screen has to say so. A credit with guests may be proposed one way now
and another way after the formatting release, which costs a second approval and nothing else, because no tag
can be written before 0.7. The whole credit is stored, so formatting it later needs no new lookup.

**Verification:** Read in the code on 2026-12-28: a candidate holds up only if the file has both an artist and
a title, so a matched track has neither blank, unless a change the owner approved supplied it. **Not
verified:** how often the owner's spelling differs from MusicBrainz's.
