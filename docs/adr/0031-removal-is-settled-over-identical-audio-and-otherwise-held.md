# 0031. Removal is settled once over identical audio, and anything uncertain is held or shown as a conflict

**Status:** Accepted — extended by [0036](0036-release-details-merge-only-with-a-shared-album.md), [0061](0061-a-typed-value-or-a-lock-settles-a-field.md),
[0109](0109-a-smaller-group-may-rely-on-a-kept-copy-with-the-same-audio.md), refined by [0110](0110-the-newest-decision-by-hand-about-a-copy-counts-in-every-group.md)
**Date:** 2026-12-27
**Deviates from specification:** No — implements DUP-05 to DUP-08 and PLAN-02

**Decision:** Overlapping byte, payload and decoded groups are settled together as one set of identical audio
with one kept copy, while a confirmed pair is always settled on its own. The owner's recorded decisions
outrank the rules, what cannot be decided yields no proposal and is reported as held, and proposals that
contradict each other are all kept and named as a conflict.

**Forced-by:** Every byte-identical group is also inside a payload group. Settled one group at a time, those
nested groups pick different keepers for the same files, so an ordinary library would produce conflicts that
are artefacts of the evidence model rather than questions for the owner.

**Rejected:**

- One settlement per group — manufactures those conflicts, and counts one removable file several times, which
  DUP-07 forbids.
- Extending the union through confirmed pairs — asserts that B matches X because A was judged to match X,
  which is the transitivity [ADR-0018](0018-equality-groups-and-fuzzy-pairs.md) exists to refuse.
- Falling back to tags or path when quality is incomparable — ruled out by
  [ADR-0020](0020-cross-codec-quality-is-held-for-review.md).
- Choosing a winner between competing proposals by evidence class or age — resolves by ordering, silently.
- Storing conflicts as rows — a conflict is a property of which proposals are current, so a stored one is
  wrong as soon as either side is rejected or goes stale.

**Consequences:** The union is sound only because all three relations mean identical audio; a future relation
that means anything weaker must not join it. Where the owner has confirmed a pair and one side also has exact
copies, removal of a copy can conflict with removal of the copy it relies on, and the owner has to settle it;
this will be visible in real libraries and is intended. A file the owner chose to keep in any group is never
proposed for removal, even if they marked it unwanted in another, and the contradiction is held. Conflicts are
computed from current proposals wherever they are needed, so batch assembly must use the same computation
rather than a second definition. Sets that share a file through
a confirmed pair are evaluated together, so one conclusion reached twice is one proposal, but that is
bookkeeping and never widens what counts as a copy. Release-specific tags are filled as one unit from agreeing copies, so an
album from one edition cannot be paired with a track number from another.

**Verification:** Read in the code on 2026-12-27, not run: groups are built independently per relation, and
keeper ranking already treats all three relations as identical audio. The retained-copy conflict query was run
against a disposable PostgreSQL 16 and named both proposals. **Not verified:** how many conflicts and holds the
owner's library produces, which should be read off the first real run.
