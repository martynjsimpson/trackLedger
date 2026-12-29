# 0072. Spelling differences are reported across the library and never merged

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Leaves artist identity to META-08

**Decision:** Two artists, album artists, genres, or albums by one artist are reported as spelled differently when
they differ only in capitals, accents, punctuation, spaces, or "and" against "&". The less common spelling is
reported and the other is named. Nothing is proposed.

**Forced-by:** META-08 forbids merging artists because their names look alike, and the report still has to show
"DAVID GUETTA" beside "David Guetta".

**Rejected:**

- Similar but different words, by a distance score: joins different artists.
- Ignoring a leading "The": "The Used" and "Used" can be two artists.
- Proposing the common spelling: common is not correct, and identity needs provider evidence.
- Folding accents in every script: in Japanese and Cyrillic the marks make different letters.

**Consequences:** If two spellings are equally common, both are listed. Two different artists whose names differ
only in this way are listed as well, so the wording says "also spelled", not "wrong". Accents are ignored only in
Latin text. Titles are not compared.

**Verification:** Prototyped on 2026-12-28: reading and grouping the artists of 50,000 files, several thousand
names, took 0.25 s. **Not verified:** on real names, or the other fields.
