# 0099. What was found for a cover is kept once per release, and a failure is never "not found"

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — extends
[ADR-0056](0056-provider-answers-expire-and-a-files-result-does-not.md)

**Decision:** Each release has one stored outcome: found, not found or failed. A found cover does not expire. Not found
expires. A failure keeps its reason, is tried again by the next search, and never replaces a cover already found.

**Forced-by:** An album's tracks share one cover, and thousands of releases at one request a second is already an hour.
The provider cache holds text answers that expire, not images.

**Rejected:**

- Putting covers in the provider cache: it is pruned on expiry, and an image's row must outlast it.
- One outcome per track: repeats the request and lets two tracks of one album disagree.
- Remembering a failure for a time: an outage would then look like an answer.
- Letting a found cover expire: asks again for an image already held.

**Consequences:** A cover improved at the archive later is not noticed. Images are stored by content beside those
read from files, so the scanner and the metadata worker can store one at the same moment and must both be safe.

**Verification:** Run on 2026-12-30 with four processes storing the same generated image at once, three times: one
row, one file, no error. The present store was found by reading to share one temporary name and is changed with this.
Through the prototype, an outage and a busy answer were stored as failures, a 404 as not found, and a later 404 left a
found cover as it was. **Not verified:** the live service.
