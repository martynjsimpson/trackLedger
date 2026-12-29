# 0065. A release list counts only when it is known to be complete

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Applies recommendation R8 of [the provider spike](../spikes/WORK-018.md)

**Decision:** The releases stored with the accepted match are used first, and nothing is asked if they settle the
album. They do so when the list was not cut short and every release that could win has a date. Otherwise the
list is asked for again, whole. If it cannot be completed, no album is chosen.

**Forced-by:** MusicBrainz refuses most requests as busy, so every request saved matters. But a lookup stops at 25
releases, in no order of date, and a search answer leaves out some dates, so either can hide the earliest release.

**Rejected:**

- Asking for every track again: thousands of requests for lists already held.
- Trusting any search answer: in the one checked against MusicBrainz's own page, 7 of 100 releases had lost their
  date, one of them an ordinary official album by the artist.
- Asking for the pages with their track lists: a page then stops at 500 tracks, so a popular recording on many
  compilations takes many requests.
- Choosing from a cut list and saying so: the choice can be wrong and look certain.

**Consequences:** Most tracks should cost no request. A popular recording costs a page or two, and a track list only
if the chosen release is new in those pages. A search answer can lag behind MusicBrainz, so a new release may be
missed. A match accepted long ago is judged on the releases listed then.

**Verification:** Real answers for one popular recording were compared on 2026-12-28. The search answer and the
paged list held the same 100 releases, with the same status, type and title. The lookup held exactly 25 of them,
and its 25 track positions equalled those in the search answer. All three led to the same album. Of ten recordings
in that search, nine needed nothing more. **Not verified:** a recording with more than 100 releases, where the
search answer is treated as cut, or how many of the owner's tracks need no request.
