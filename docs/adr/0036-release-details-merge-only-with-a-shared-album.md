# 0036. Release details from several copies are merged only when those copies name the same album

**Status:** Accepted
**Date:** 2026-12-27
**Deviates from specification:** No — refines
[ADR-0031](0031-removal-is-settled-over-identical-audio-and-otherwise-held.md); META-09

**Decision:** Copies that carry the same album value and disagree on no release field are treated as one
release, and what they fill becomes one proposal. Copies that fill different fields without naming the same
album stay separate proposals and remain a conflict, under a kind of its own that says nothing shows they are
the same release.

**Forced-by:** One copy supplying a year and another a track number were reported as competing values. They do
not compete, but equal audio does not mean the same release: a recording appears on an album, a single and a
compilation.

**Rejected:**

- Merging whenever nothing contradicts — absence of disagreement between two sparse copies is not evidence, and
  the result could describe a release that never existed.
- Keeping them separate but no longer a conflict — approving both produces the same mixture, without warning.
- Leaving them as competing values — tells the owner that two values disagree when none do.

**Consequences:** One proposal can now have several sources, so each field must record which copies supplied
it, and removing any of those copies waits for the proposal. Two different releases with the same title and no
other shared field can still be merged; the sources are shown so that the owner can see it. Album values are
compared exactly, so spelling variants stay separate.

**Verification:** Read in the code on 2026-12-27, not run. How often either case arises in the owner's library
is unknown and should be read from the conflict counts after the first simulation.
