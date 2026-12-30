# 0083. A search by hand goes through the same queue, and changes nothing until the owner accepts

**Status:** Accepted — extended by [0087](0087-sound-is-the-last-step-of-a-lookup-and-never-stops-it.md)
**Date:** 2026-12-28
**Deviates from specification:** No. Implements the manual part of META-05

**Decision:** The owner can type an artist and title, or paste a MusicBrainz recording ID or link, for one track.
The worker asks, under the same limit and the same switch, before the next track of any lookup that is running.
The results are kept beside the track's own result and do not replace it.

**Forced-by:** One request a second is shared by everything, and a lookup can run for hours. Waiting for it to
finish would make searching by hand useless.

**Rejected:**

- Asking from the web request: MusicBrainz often refuses for minutes, and the page would hang or fail.
- Its own allowance: breaks MusicBrainz's limit.
- Opening the pasted link: only the ID in it is needed, and following links typed by a user is a security risk.
- Letting a search by hand change the track's result: a try with odd words would undo a good match.

**Consequences:** The page shows that it is waiting, and says so when MusicBrainz is busy. The owner may accept a
result the comparison calls different, with the differences shown. Typed words are sent to MusicBrainz, and
PROVIDERS.md says so.

**Verification:** Lookups by ID and searches were answered for real on 2026-12-28. **Not verified:** a request
joining a running lookup.
