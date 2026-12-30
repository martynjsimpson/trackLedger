# 0061. A typed value or a lock settles a field, and a match that disagrees with a copy is a conflict

**Status:** Accepted — extended by [0100](0100-an-answer-about-a-cover-settles-the-artwork-and-ends-with-its-release.md), [0103](0103-a-measured-value-only-fills-a-blank-and-gives-way-to-every-other-source.md)
**Date:** 2026-12-28
**Deviates from specification:** No — extends
[ADR-0031](0031-removal-is-settled-over-identical-audio-and-otherwise-held.md); META-03, META-04

**Decision:** Where the owner has typed a value, only that value is proposed for the field. Where the owner
has locked a field, nothing is. Otherwise an accepted match and a duplicate copy that offer different values
are both proposed and shown as a conflict.

**Forced-by:** The same field can now be offered a value by three sources, and contradictions must never be
settled silently.

**Rejected:**

- Preferring an accepted match to a copy — accepting a match says which recording a file is, not that
  MusicBrainz spells it better than the owner's other copy.
- Showing typed values as conflicts too — asks the owner to choose again straight after typing.
- Letting a typed value through a lock — a lock that sometimes does nothing cannot be trusted; typing replaces
  the lock instead, and is recorded.
- Filling the rest of a release when one of its fields is locked — can mix details of two releases.

**Consequences:** An answer the owner gave earlier about a copy's value can be overruled by a typed value or a
lock, and is counted as overruled rather than dropped. A set of release details that would change a locked
field is held whole. Artwork has no lock. A match accepted on a copy that is itself to be set aside proposes
nothing, so accepting in bulk does not block removals; a typed value there does, as a named conflict.

**Verification:** Read in the code on 2026-12-28: two proposals for one field of one file already form a
"competing values" conflict, which blocks approval until one is chosen. **Not verified** by running it.
