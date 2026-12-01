# ADR-0013: Issue counts are about audio, and everything else gets its own place

**Status:** Accepted
**Date:** 2026-12-01
**Release:** 0.2.4
**Supersedes:** nothing. Refines the CAT-08 implementation shipped in 0.2.0.

## Context

CAT-02 requires the scan to inventory everything it finds, not only the files it can analyse:
"inventory non-MP3/sidecar files as unsupported or ancillary". A real library is full of them. The
owner's 50,140-file collection contained 6,676 — artwork, `.m3u` playlists, Cubase `.cpr` projects,
`.bak` files, `.wav` masters, `.m4a` and `.mp4` files.

Those files are recorded as `File.state = 'unsupported'` with **no revision and no tags row**, which is
correct: nothing was parsed, so inventing an empty parse result would be a lie.

The Overview's issue predicates were written against the joined catalogue rows, where an absent tags row
outer-joins to NULL. So `artist IS NULL` was true for every one of them. The first full scan reported:

| Metric | Reported | Audio only |
|---|---|---|
| Missing album | 14,198 | 7,522 |
| Missing artist | 10,921 | ~4,245 |
| No bitrate recorded | 6,665 | ~0 |

The owner's words were the right diagnosis: "of course a `.bmp` is missing artist".

Three predicates were unaffected by accident rather than design — `no_tags` tests `has_tags IS FALSE`,
and `unreadable` and `low_bitrate` compare against a NULL column, all of which exclude NULL already.
That inconsistency is itself an argument for making the rule explicit rather than leaving it to the
shape of each expression.

## Decision

**An issue count means "this many files need attention", so every issue predicate is restricted to
audio.** `_audio_only()` wraps each one with `File.state <> 'unsupported'`. The wrapper is applied in the
one place the predicates are defined, so the Overview's count and the Catalogue's filter remain the same
expression — which is what keeps a count and the view it opens in agreement.

**Files that are not audio get a destination of their own**, not an absence. There is an `unsupported`
filter, a tile on the Overview that opens it, and a format distribution that marks which extensions this
release analyses. Removing them from the issue counts without giving them somewhere to go would have
traded a misleading number for a missing one.

**The denominator is shown.** The Overview states `Files in the catalogue`, `Audio files` and
`Unsupported files` together, and they reconcile. "10,921 missing artist" means nothing without knowing
whether the library holds 11,000 files or 50,000.

## Consequences

- Issue counts drop, in some cases by half. That is the correction, not a regression, and the release
  notes say so plainly: anyone who recorded the old figures needs to know they were wrong.
- Every new issue predicate must go through `_audio_only()`. A smoke-gate assertion enforces it rather
  than relying on the next person reading this file: no issue filter may return a file whose state is
  `unsupported`, checked across all seven filters on every release.
- `unsupported` sits in `ISSUE_FILTERS` although it is not an issue. It is the predicate registry, and
  keeping the destination beside the issues is what gives the tile a drill-down for free. The comment at
  the definition says so, because the name invites the opposite assumption.
- When 0.3+ adds formats (FLAC, AAC), "unsupported" shrinks on its own. Nothing here hard-codes MP3; the
  distinction is whether the scanner could parse the file, not what extension it has.

## Verification

Observed, not assumed:

- **The defect reproduces.** A seeded catalogue of four audio files and two non-audio files
  (`tests/test_catalogue_api.py`) reports `missing_artist = 1` with the fix and `3` without it. The fix
  was reverted and the suite re-run to confirm the tests fail for the right reason, rather than passing
  for one.
- **The counts reconcile.** `audio_files + unsupported == total_files`, asserted in the test suite and in
  the release gate, which reported `6 audio + 4 unsupported = 10` against the real fixture library.
- **No issue filter leaks.** The gate queries all seven issue filters against the running stack and
  fails if any returns a file whose state is `unsupported`.
- **The extension expression is PostgreSQL's, not a guess.** `substring(path, '\.([^./]+)$')` was run
  against PostgreSQL 16: `Track.MP3` → `mp3`, `b.tar.gz` → `gz`, `no-extension-here` → NULL, and
  `dir.with.dots/file` → NULL, so a dot in a directory name is not mistaken for an extension.

## Alternatives rejected

**Exclude unsupported files from the catalogue entirely.** Simplest, and wrong: CAT-02 requires them to
be inventoried, and the owner's library is exactly the case where "what else is in here?" is a question
worth answering.

**Give unsupported files an empty tags row.** Would fix the counts by making `has_tags = false` uniform,
but it fabricates an observation that was never made. CAT-03 requires original observations to be
preserved as observed; a row saying "parsed, found nothing" is not the same fact as "never parsed".

**Count them, and explain on the page.** Considered and rejected. A number that needs a footnote to be
read correctly is a number people will read incorrectly.
