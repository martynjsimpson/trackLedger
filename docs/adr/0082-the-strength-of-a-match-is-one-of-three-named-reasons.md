# 0082. The strength of a match is one of three named reasons, not a score

**Status:** Accepted — extended by [0088](0088-sound-alone-never-settles-a-match.md)
**Date:** 2026-12-28
**Deviates from specification:** No. Applies [ADR-0057](0057-a-match-is-judged-by-comparison-never-by-the-provider-score.md) to review

**Decision:** Matched tracks are divided into three: found by a code in the file; artist, title, version and
duration all agree; and artist agrees only in part. Lists, bulk acceptance and rules use these three.

**Forced-by:** The owner has to separate the matches that can be accepted together from those worth a look, and to
know why a track is in one group or the other.

**Rejected:**

- MusicBrainz's search score: it measures the text search, not whether this is the recording.
- A percentage of our own: it looks measured and is not, and nobody could say why a track has 87.
- More grades: title, version and duration must already agree before a track counts as matched, so there is nothing
  else to grade.

**Consequences:** No answer has to be asked for or judged again, because the facts are already stored. "In part" is
mostly guests credited in one place and not the other.

**Verification:** Read from the matching code on 2026-12-28. **Not verified:** how the owner's tracks divide.
