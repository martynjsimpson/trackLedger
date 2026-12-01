# 0012. Real-world tag text is not storable text

**Status:** Accepted
**Date:** 2026-12-01
**Deviates from specification:** No. CAT-02 requires explicit errors rather than silent omissions, and
CAT-03 requires the raw frames be preserved. This records how both survive contact with a real library.

## Context

The owner's first scan of a real 20,000-file library stopped at 50 catalogued files. The worker log said:

```
psycopg.errors.UntranslatableCharacter: unsupported Unicode escape sequence
DETAIL:  \u0000 cannot be converted to text.
CONTEXT:  JSON data, line 1: ..., {"id": "PRIV", "key": "PRIV:WM/Provider:A\u0000...
```

Mutagen's `PRIV.HashKey` is `PRIV:<owner>:<data decoded as latin-1>`. A `PRIV` frame carrying a UTF-16
payload — which is exactly what Windows Media Player and Amazon write — therefore produces a frame **key**
with a NUL between every character. That key went into `file_tags.raw_frames`, and PostgreSQL rejects NUL
in `text` and `jsonb` outright.

Two things then made one awkward file catastrophic:

1. **`DataError` is not `OSError`.** The scanner's per-file handler caught `OSError` and
   `FileChangedDuringReadError`. Anything else propagated out of the loop, failed the whole scan, and
   **discarded the uncommitted batch** — up to `_COMMIT_EVERY` (50) files of completed work. The library
   stopped at the last commit boundary.
2. **The reason was unreachable.** `job.error` and `scan_run.error` were both recorded and neither was
   returned by any endpoint. The interface showed a red `FAILED` badge and nothing else, so the only way to
   learn what happened was to read the container logs.

The same file also carried a sixty-value genre tag, joined for display into 588 characters against a
`varchar(256)` column. That is a second, independent `DataError` in the same file.

None of this was caught before release because the fixture library's tags were **written by this project**.
Nothing in it resembled a collection assembled over twenty years by a dozen different programs. This is the
same failure as the missing library row in [ADR-0011](0011-library-provisioned-from-configuration.md): the
test data was too well-behaved to find the bug.

## Options considered

### Option A — widen the columns and hope

Rejected. There is no width at which `varchar` accepts a NUL, so it does not address the actual failure.
It also treats the symptom: the next unforeseen value fails the same way.

### Option B — reject files whose tags are not clean

Rejected. It discards the owner's own data on the grounds that another program wrote it badly, and CAT-02 is
explicit that a file which cannot be fully read still belongs in the catalogue with its reason.

### Option C — make the values storable, and isolate each file

**Chosen**, as two independent layers.

## Decision

**Values are cleaned and fitted at the point of writing.** `trackledger/catalogue/text.py` removes NUL
characters, repairs lone surrogates, and truncates to the column width. Column widths are read from the
models with SQLAlchemy introspection rather than repeated as constants, so widening a column cannot leave a
stale limit behind.

Cleaning loses nothing that was not already lossy: `raw_frames` is the preserved copy under CAT-03, and it
is cleaned too, because that is where the NUL arrived. What the typed columns hold is a searchable,
display-sized rendering — which the schema already documented as lossy.

**Each file is written inside its own savepoint.** `session.begin_nested()` per file means an unforeseen
error costs that one file, which is recorded as failed with its reason, and the scan continues. This is the
layer that matters: the first fix addresses the failures we now know about, the second addresses the ones we
do not.

**A failed scan no longer claims complete coverage.** `coverage_complete` previously described how far the
traversal reached before the exception, so a scan that died partway still recorded `true`. Marking files
missing is gated on that flag, so a false claim there is a data-safety problem, not a cosmetic one.

**Failures are returned by the API and shown in the interface.** `GET /jobs` returns `job.error`;
`GET /catalogue/scans` returns `scan_run.error` and `inaccessible_paths`. The Jobs page renders both beneath
the failed row, and a failed scan is badged red rather than grey.

## Consequences

- A single unreadable or unstorable file costs that file. It appears in the catalogue as failed, with why.
- Tag values longer than their column are truncated for display and search. The full value remains in
  `raw_frames`. No truncation flag is stored, so a consumer that needs the exact value reads the frames.
- A savepoint per file costs a round trip per file. Scans are dominated by hashing I/O, so this is not
  expected to be material — but it is **not measured**, and K9 (performance unmeasured) still stands.
- Filenames whose bytes are not valid UTF-8 are stored with U+FFFD substitutions, so the stored path does
  not round-trip to the file. The file on disk remains the authority for its name. **This path is
  untested**: macOS enforces valid UTF-8 filenames, so the case could not be constructed on the development
  machine. It is handled defensively and recorded in `TEST_DEBT.md`.

## Verification

Executed, not assumed:

- The failure was reproduced from the owner's log: a `PRIV` frame with a UTF-16 payload produces the frame
  key `PRIV:WM/Provider:A\x00m\x00a\x00z\x00o\x00n\x00`, and recording it raises the identical
  `UntranslatableCharacter` error with the same `... "P` context.
- With the fix reverted, `tests/test_scanner_resilience.py` fails: 11 of 12 files are catalogued and the
  hostile file is lost. With it, all 12 are catalogued and the scan completes. The test was confirmed to
  fail without the fix before being accepted.
- A separate reproduction with a sixty-value genre tag failed the entire scan on 0.2.2 — `files_added: 0`
  from ten otherwise perfect files — and completes on 0.2.3.
- `fixtures/music/Various/windows-media-player-tags.mp3` carries both hazards, and the release smoke gate
  asserts it is catalogued and that the scan recorded no failure.
- The failure reporting was checked in a browser against an injected failed job and scan run.
