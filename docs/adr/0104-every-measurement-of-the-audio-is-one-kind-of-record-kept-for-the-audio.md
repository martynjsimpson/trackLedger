# 0104. Every measurement of the audio is one kind of record, and is reused for the same audio

**Status:** Accepted — extended by [0108](0108-signs-of-poor-audio-are-shown-and-never-scored-or-used-to-choose-a-copy.md)
**Date:** 2026-12-30
**Deviates from specification:** No — carries out `TECHNICAL_ARCHITECTURE.md` §4's `audio_analysis`

**Decision:** Tempo, key and later the signs of poor audio share one job, one table and one page. Each reading is its
own row, with its own outcome, method and version. A reading is reused wherever the encoded audio is the same, so
changed tags or another copy cost no second measurement.

**Forced-by:** Measuring 50,000 tracks on the NAS is estimated at four to seven days. Release 0.6.2 decodes the same
files, and AUD-02 must not start a second framework beside this one. A new revision is recorded whenever a tag changes.

**Rejected:**

- Columns on the file's revision: a new measurement would alter the catalogue's busiest table, and one status could
  not say that tempo worked and key did not.
- One row holding everything: a change to one method would discard the others.
- The table of duplicate evidence: its rows are for comparing files, and grouping reads them.
- Tying a reading to the file alone: every corrected tag would mean measuring again.
- A table and job for each kind: the same track would be decoded twice, days apart.

**Consequences:** All kinds measure the same part of a track, the middle six minutes, so one decode can serve them.
A reading of a long track says which part it covers. When the encoded audio cannot be identified, the reading belongs
to that revision alone.

**Verification:** On 2026-12-30, through the real job on generated files, a copy with a different title and the same
file after a tag change both took the earlier readings without measuring. One decode of six minutes peaked at 57 MB for
FFmpeg, 75 MB for our code and 99 MB for the key program, one after another. **Not verified:** the NAS.
