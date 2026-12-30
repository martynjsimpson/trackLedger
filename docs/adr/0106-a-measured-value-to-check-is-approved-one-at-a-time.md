# 0106. A measured value marked "to check" is approved one at a time

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — extends [ADR-0034](0034-bulk-decisions-act-on-a-stored-preview.md) and
[ADR-0046](0046-a-workspace-count-is-the-total-of-the-list-it-opens.md)

**Decision:** Each measured value is either clear or to check, in words and never as a percentage. A bulk approval
leaves out every value to check, whatever filter chose it. Such proposals are counted at a stage of their own.

**Forced-by:** Tempos outside 95 to 135 BPM, and keys on which two methods disagree, are often half, double or a
related key. Approving thousands of those together would put wrong values in the owner's tags.

**Rejected:**

- A warning in the bulk window: easily passed, and the result looks the same as a checked value.
- Making no proposal for them: the owner would have to type values that are often right.
- A percentage: it would claim an accuracy nobody has measured on real music.
- Counting them with those ready to approve together: the count would open a list that cannot be approved together.

**Consequences:** Many good values need a click each, especially in drum and bass or slow music. If that proves
tedious, a preferred tempo range is the next step, not bulk approval. The limits belong to the method's version, so
changing them is a new version.

**Verification:** On 2026-12-30 a bulk approval of every measured proposal took the 4 clear ones and left out the 4 to
check. On generated tracks with a key, the two methods agreed on all 72 and were right. **Not verified:** the limits on real
music; they were chosen and tested on the same kind of generated sound.
