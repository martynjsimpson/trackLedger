# 0057. A match is judged by comparing four facts, never by the provider's score

**Status:** Accepted — extended by [0088](0088-sound-alone-never-settles-a-match.md)
**Date:** 2026-12-28
**Deviates from specification:** No

**Decision:** Each candidate is compared with the file on artist, title, version and duration, and each comparison
is agrees, partly agrees, differs or unknown. A file is matched only when exactly one candidate holds up on all
four. Any wording that marks a version and is on one side only counts as a difference.

**Forced-by:** MusicBrainz scores how well text fits the search. It gave a Spanish and a bachata version 100, and
the ordinary recordings 99.

**Rejected:**

- The provider's score, alone or as a tie-breaker — it ranks the wrong recordings first.
- One weighted score of our own — a number nobody has calibrated, which lets a good title outweigh a wrong
  version.
- A fixed list of version words — misses languages, remixer names and anything not yet thought of.
- Trusting an identifier in the file without comparing — tags are copied between files, and one ISRC was found on
  two recordings.

**Consequences:** Many well-tagged tracks come out ambiguous, because MusicBrainz often holds several entries for
one recording. That is intended until the owner can choose. An unusual bracketed subtitle on one side only
prevents a match rather than risking a wrong one. A rule change makes earlier results out of date.

**Verification:** Prototyped on 2026-12-28 over 25 written cases and six real MusicBrainz recordings of one
song: the Spanish and bachata versions were refused, as was one marked live only by its releases. The other three
all held up, which makes the file ambiguous. A live search in the released form, for another well-known song, gave
four that held up: one on 100 releases and three on one each. **Not verified:** any real library, so how often each outcome occurs
is unknown.
