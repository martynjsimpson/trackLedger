# 0096. A cover comes only from the exact chosen release, and only its front image

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — extends
[ADR-0068](0068-a-chosen-release-is-one-answer-and-one-proposal.md); ART-02

**Decision:** TrackLedger asks for a cover only by the ID of the release the owner, or a rule, has settled for a
track, and only for the image the archive marks as that release's front. It never asks for another edition, the
release group or another image.

**Forced-by:** A cover from another edition must never be called the confirmed cover, and only a settled release's ID
may be sent. The archive also offers a cover per release group, which finds more but may show a different edition.

**Rejected:**

- Falling back to the release group: the image may be another edition's, and it sends an ID nobody settled.
- Listing every image for the owner to choose from: a second request per release, for images not marked as the front.
- Searching by artist and album: guesses the release that the owner is asked to settle.
- Using a release ID found in the file's tags: nobody has confirmed it.

**Consequences:** Fewer covers are found. A track with an album but no chosen release gets none until its release is
chosen. If that proves too few, a release-group suggestion needs its own record and its own label.

**Verification:** The archive's API page, read 2026-12-30, says the front address returns the image its community
chose to represent that release, and 404 when there is none. **Not verified:** how many of a real library's releases
have one; no request was sent from code.
