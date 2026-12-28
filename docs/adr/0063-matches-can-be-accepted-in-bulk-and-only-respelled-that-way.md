# 0063. Matched tracks can be accepted in bulk from a stored preview, and only spelling can be replaced that way

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No — applies [ADR-0034](0034-bulk-decisions-act-on-a-stored-preview.md) to matches

**Decision:** The owner can accept every matched track in a list from a stored preview with an exact count. In
bulk, an artist or title can be replaced only where the two differ in capitals, accents or punctuation alone,
and only if the owner ticks that field.

**Forced-by:** A lookup can match 20,000 tracks, and accepting them one at a time is not practical. Replacing
them unseen could drop wording the owner wants, such as "Original Mix".

**Rejected:**

- No bulk acceptance until the full review workspace — leaves the matches unusable until then.
- Bulk acceptance that only fills blanks — changes nothing, because a matched track has no blank artist or
  title.
- Bulk replacement of any difference — removes version wording and guests that comparison deliberately
  ignores.
- Accepting automatically when a lookup matches — the owner has then never answered.

**Consequences:** Ambiguous tracks are never included. Confirming accepts matches; the changes still need
approving as proposals. Tracks that changed after the preview are skipped and counted. Tracks answered already
are not touched.

**Verification:** Prototyped on 2026-12-28 on development hardware: selecting 10,000 matched tracks and
comparing their spelling took 0.3 s. Previewing and confirming on stored rows is measured in
[ADR-0034](0034-bulk-decisions-act-on-a-stored-preview.md). **Not verified:** the finished preview at 50,000
files, or the NAS.
