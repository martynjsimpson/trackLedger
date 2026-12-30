# 0088. Sound alone never settles a match, and tags that disagree with it send the track to review

**Status:** Accepted
**Date:** 2026-12-29
**Deviates from specification:** No. Extends [0057](0057-a-match-is-judged-by-comparison-never-by-the-provider-score.md) and [0082](0082-the-strength-of-a-match-is-one-of-three-named-reasons.md)

**Decision:** A recording named by AcoustID is looked up in MusicBrainz and compared on the same four facts. It counts
as a match only if the file's own artist, title, version and duration bear it out, with the strength those facts give.
Otherwise it is offered for review, even where the tags disagree, unless the duration differs.

**Forced-by:** The tracks this is for have missing or wrong tags. By the ordinary comparison a wrong title makes the
right recording "different", and the track would be reported as unmatched with its answer hidden underneath.

**Rejected:**

- Treating sound as strongly as a code in the file: a fingerprint covers two minutes, so edits, remasters and versions
  sharing an opening look alike, and AcoustID's links are made by its users.
- Accepting above some AcoustID score: the number is uncalibrated for this, as ADR-0057 found for MusicBrainz's.
- A fourth strength, "by sound": a match only exists when the tags agree, so the existing strengths already say why.
- Using sound to pick between recordings that fit equally well: one fingerprint is often linked to several of them.

**Consequences:** Untagged tracks always need the owner, one at a time; no bulk acceptance or rule takes them. AcoustID's
score only decides which recordings are asked about first. No release is ever taken from AcoustID.

**Verification:** The comparison and the acceptance rules were read on 2026-12-29: bulk acceptance and rules take only a
recording that holds up on all four facts. **Not verified:** how often sound is right on real, badly tagged files.
