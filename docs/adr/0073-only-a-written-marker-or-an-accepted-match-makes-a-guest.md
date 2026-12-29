# 0073. Only a written marker or an accepted match makes someone a guest

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Applies META-10

**Decision:** A name is moved to the title as a guest only if the tags say "feat", "ft" or "featuring", or if a
match the owner accepted credits that name as featured. "&", commas, "x", "vs", "with" and "presents" prove
nothing. If the evidence is contradictory or the text cannot be divided safely, the track is listed for review.

**Forced-by:** "Simon & Garfunkel" and "Earth, Wind & Fire" cannot be told from two joined artists by their
punctuation. A contributor must never be lost.

**Rejected:**

- Splitting on punctuation unless the name is on a list of bands: the list is never complete.
- Letting a match overrule a written "feat.": MusicBrainz itself credits one song both ways.
- Adding a guest the tags do not mention because the match has one: this step tidies what is there; it adds
  nothing.
- Listing every "&" for review: most are ordinary joint credits, and the list would be useless.

**Consequences:** "David Guetta & Sia" stays as it is until a match is accepted. A guest list is moved whole and
never divided. The words before and after must be the same apart from the marker, and a repeated name; if not, the
track goes to review.

**Verification:** 94 cases were run through a prototype on 2026-12-28 with the intended results, and applying the
rule to its own output changed nothing. The two different credits for one song were observed in
[the provider spike](../spikes/WORK-018.md). **Not verified:** the owner's library.
