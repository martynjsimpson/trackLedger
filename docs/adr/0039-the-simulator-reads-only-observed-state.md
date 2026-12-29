# 0039. The simulator and duplicate analysis read observed state, and only later work reads the projection

**Status:** Accepted — refined by [0052](0052-moves-are-planned-from-a-preview-and-give-way-to-removals.md), [0074](0074-tidying-comes-last-and-proposes-artist-and-title-together.md)
**Date:** 2026-12-27
**Deviates from specification:** No — settles what "subsequent metadata analysis" means in PLAN-06

**Decision:** Whatever produces proposals from the evidence reads observed values only: duplicate analysis,
inheritance suggestions and the simulator. Whatever acts on the outcome reads the approved state: enrichment
selection, path previews and the catalogue's issue counts when shown for that state.

**Forced-by:** PLAN-06 wants approved tag changes used by later analysis, and the simulator is itself an
analysis of tags.

**Rejected:**

- Feeding approved values into the simulator — a proposal's identity includes the facts it rests on, so
  approving a tag would change those facts, replace the proposal at the next run and end the approval.
- Leaving approved values out of the fingerprint but in the rules — two runs with one identity could reach
  different conclusions.
- Recomputing inheritance suggestions from approved values — the filled field would vanish from the suggestions
  and with it the owner's recorded answer.

**Consequences:** Approving a change never alters another proposal. A proposal that would follow only once
another is carried out appears after execution and a rescan, not before. Enrichment (0.5 and 0.6) and the path
template engine must take their files and tags from the projection, never straight from the catalogue. Until
they exist, that is met by one selection function and a small pure path renderer that no screen uses.

**Verification:** Read from the code on 2026-12-27: the evidence fingerprint covers every tag of every copy and
is part of the proposal's identity. **Not verified** by running it.
