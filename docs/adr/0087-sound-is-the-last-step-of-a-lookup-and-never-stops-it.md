# 0087. Identifying by sound is the last step of a lookup, and its failure never stops the lookup

**Status:** Accepted
**Date:** 2026-12-29
**Deviates from specification:** No. Extends [0083](0083-a-search-by-hand-waits-in-the-same-queue.md)

**Decision:** Within an ordinary lookup, a track is asked about by sound only when identifiers and text did not leave
exactly one match. The owner can also ask for one track, as a kind of search by hand. If AcoustID cannot answer, the
lookup carries on without it and each track affected records that.

**Forced-by:** AcoustID is optional and needs keys. Every lookup is tied to a person's account, so it should be used as
little as possible, and a fault there must not cost the owner the MusicBrainz answers.

**Rejected:**

- A separate kind of lookup for sound: the owner would have to know which tracks need it and run two passes.
- Asking by sound first: tells AcoustID about every track, most of which text settles.
- Failing the job as a MusicBrainz outage does: an optional service would then block a required one.
- Leaving affected tracks queued: the lookup could never finish while a key is wrong.

**Consequences:** Results from before this release are not asked about again by themselves; looking up the unmatched
or ambiguous tracks again does it, mostly from kept answers. After an outage the same action is the retry. Where
several recordings already fit, sound only marks which of them it also names, and MusicBrainz is asked nothing more.
AcoustID is of use only while MusicBrainz is on.

**Verification:** Read from the lookup code on 2026-12-29. **Not verified:** how many tracks reach this step in a real
library, or how much longer a lookup takes.
