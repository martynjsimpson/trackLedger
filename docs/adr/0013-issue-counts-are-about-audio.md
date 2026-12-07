# 0013. Issue counts are about audio, and everything else gets its own place

**Status:** Accepted
**Date:** 2026-12-01
**Release:** 0.2.4
**Deviates from specification:** No — refines the CAT-08 implementation shipped in 0.2.0.

**Decision:** Every issue predicate is restricted to audio by a single wrapper applied where the predicates
are defined, so the Overview's count and the Catalogue's filter stay the same expression. Files that are not
audio get a destination of their own — a filter, a tile that opens it, and a format distribution — rather
than an absence, and the Overview shows the denominator alongside the counts.

**Forced-by:** CAT-02 requires the scan to inventory everything it finds, not only what it can analyse, and
a real library is full of such files: the owner's 50,140-file collection held 6,676 — artwork, playlists,
Cubase projects, `.bak` files, `.wav` masters, `.m4a` and `.mp4`. Those are recorded as `unsupported` with no
revision and no tags row, which is correct, because nothing was parsed and inventing an empty parse result
would be a lie. But the issue predicates were written against the joined catalogue rows, where an absent tags
row outer-joins to NULL, so `artist IS NULL` was true for every one of them. The first full scan reported
14,198 missing album against an audio-only truth of 7,522, and 6,665 with no bitrate recorded against
approximately none. The owner's words were the right diagnosis: "of course a `.bmp` is missing artist."

Three predicates were unaffected by accident rather than design, because they test a boolean or compare
against a NULL column and so exclude NULL already. That inconsistency is itself the argument for making the
rule explicit rather than leaving it to the shape of each expression.

**Rejected:**

- Exclude unsupported files from the catalogue entirely — simplest, and wrong: CAT-02 requires them
  inventoried, and this library is exactly the case where "what else is in here?" is worth answering.
- Give unsupported files an empty tags row — would make the boolean uniform, but it fabricates an observation
  that was never made, and CAT-03 requires original observations preserved as observed. "Parsed, found
  nothing" is not the same fact as "never parsed".
- Count them and explain on the page — a number that needs a footnote to be read correctly is a number people
  will read incorrectly.

**Consequences:** Issue counts drop, in some cases by half. That is the correction rather than a regression,
and the release notes say so plainly, because anyone who recorded the old figures needs to know they were
wrong. Every new issue predicate must go through the wrapper, and a smoke-gate assertion enforces it rather
than relying on the next person reading this file: no issue filter may return a file whose state is
unsupported, checked across all seven filters on every release. The unsupported destination sits in the issue
filter registry although it is not an issue, because keeping it beside the issues is what gives the tile a
drill-down for free; the comment at its definition says so, since the name invites the opposite assumption.
As later releases add formats, unsupported shrinks on its own — nothing here hard-codes MP3, and the
distinction is whether the scanner could parse the file, not what extension it has.

**Verification:** Observed, not assumed. The defect reproduces: a seeded catalogue of four audio and two
non-audio files reports one missing artist with the fix and three without it, and the fix was reverted and
the suite re-run to confirm the tests fail for the right reason rather than passing for one. The counts
reconcile — audio plus unsupported equals total — asserted in the test suite and in the release gate, which
reported 6 audio and 4 unsupported against the real fixture library. The gate queries all seven issue filters
against the running stack and fails if any returns an unsupported file. The extension expression is
PostgreSQL's own behaviour rather than a guess, run against PostgreSQL 16: `Track.MP3` yields `mp3`,
`b.tar.gz` yields `gz`, a name with no extension yields NULL, and `dir.with.dots/file` yields NULL, so a dot
in a directory name is not mistaken for an extension.
