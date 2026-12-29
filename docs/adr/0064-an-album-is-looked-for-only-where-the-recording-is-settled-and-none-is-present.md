# 0064. An album is looked for only where the recording is settled and no album is present

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Narrows "demonstrably wrong" in META-09

**Decision:** TrackLedger looks for an album only for a track whose recording the owner has accepted, whose
album is blank or a placeholder such as "Unknown Album", and to which no copy offers one. Any other album value
is valid and is left alone, symbols such as "+" and "!!!" included. Only empty brackets, dashes, dots and
underscores count as blank. The owner can still ask for one particular track.

**Forced-by:** A question costs at least a second and MusicBrainz refuses many, so thousands take hours. An album
chosen for the wrong recording is wrong in five fields at once.

**Rejected:**

- Every matched track, accepted or not: spends requests on matches the owner may reject. Bulk acceptance is
  one step.
- Every accepted track, to check the albums already there: requests whose result the policy may not use.
- Calling an album wrong because MusicBrainz does not list it: MusicBrainz is incomplete, and DJ pools and
  promotional compilations are often missing.

**Consequences:** A compilation is never questioned, and neither is a real but mistaken album: only the owner
can call that wrong. Misspelt album names are left for the field review workspace. A track matched but not yet
accepted shows no album state.

**Verification:** Selecting tracks by these rules was prototyped on 2026-12-28 at 50,000 files on development
hardware: counts and pages took 0.17 to 0.23 s at the 95th percentile. **Not verified:** how many of the owner's
tracks lack an album.
