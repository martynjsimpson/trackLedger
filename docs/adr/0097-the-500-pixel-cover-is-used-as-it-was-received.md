# 0097. The 500-pixel cover is fetched, and used exactly as received

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — ART-02, ART-03

**Decision:** The 500-pixel version of a cover is fetched. The bytes the archive sent are what the owner sees,
approves and would have embedded. They are not resized, converted or stripped.

**Forced-by:** The archive offers 250, 500 and 1200 pixels and the original. The image is copied into every track of
an album, and the owner's files are mostly MP3 for portable use.

**Rejected:**

- 1200 pixels or the original: larger in every track, for little gain on a portable player.
- 250 pixels: visibly soft on a phone or a car display.
- Converting it ourselves: what is approved would no longer be what was received, and it would change with the image
  library's version.
- A setting for the size: nobody has asked for one, and it would split what is stored for a release.

**Consequences:** A cover already in a file may be larger than the one offered, so the page shows both sizes and
nothing proposes a replacement by itself. A larger size later means fetching again.

**Verification:** The sizes are on the archive's API page, read 2026-12-30. A generated picture passed through the
prototype client was byte-for-byte unchanged. **Not verified:** real file sizes, and how players show the images.
