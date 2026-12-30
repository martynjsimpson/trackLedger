# 0108. Signs of poor audio are shown, and never scored or used to choose a copy

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — AUD-02. Extends
[ADR-0104](0104-every-measurement-of-the-audio-is-one-kind-of-record-kept-for-the-audio.md)

**Decision:** Bandwidth, clipping and where the high sound stops are three separate readings, each shown with its
measurement, method and version. Nothing combines them, and no rule, keeper recommendation, proposal or bulk action
reads them.
A person can still filter the catalogue by a sign and act on the files they see; that is their choice, not ours.

**Forced-by:** AUD-02 says these are not quality scores. A keeper recommendation leads to a copy being removed, and
the readings are not strong enough evidence for that.

**Rejected:**

- One quality score: it would hide which reading caused it and invite comparing files the readings cannot rank.
- Using a sign to break a tie between copies: a missed sign on the other copy would decide what is kept.
- Letting the owner's rules use them: the same risk with an extra step. It can be reconsidered after use on real music.
- Counting them among "Issues found": a sign to check is not a fault found.

**Consequences:** The owner compares copies by eye and chooses. Coverage is always shown beside a count, since a low
number may only mean that little has been checked.

**Verification:** Not verified. No code for the pages or the duplicate review was written, and keeping the readings
out of the recommendation is a test the release must add.
