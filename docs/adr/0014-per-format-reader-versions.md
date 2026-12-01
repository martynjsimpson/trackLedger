# ADR-0014: Reader versions are per format, and re-reading refreshes the observation

**Status:** Accepted
**Date:** 2026-12-01
**Release:** 0.2.5
**Supersedes:** nothing. Refines the `observer_version` field introduced in 0.2.0 and the immutable-revision
design in [ADR-0010](0010-technical-properties-on-the-revision.md).

## Context

Release 0.2.5 adds FLAC and M4A to a catalogue that previously read MP3 alone. That creates a problem with no
equivalent in 0.2, and it is the one requirement in the release that could have failed silently and stayed
failed.

The owner's library holds 495 FLAC and 1,207 M4A files. Release 0.2 inventoried every one of them as
`file.state = 'unsupported'` with no revision, which was correct: nothing was parsed, so inventing a parse
result would have been a lie. **Their size and modification time will never change.** An incremental scan
decides whether to re-read a file by comparing size and mtime against its current revision, so on the face of
it those 1,702 files would be skipped on every scan for ever, the dashboard would keep reporting them as
unsupported, and nothing would look broken.

`file_revision.observer_version` already existed for exactly this purpose — 0.2's own comment says it is there
"so a later improvement can identify observations worth redoing". It had never been used to decide anything.

Two questions had to be answered to use it.

### Which version does a file need?

The obvious design is a single global `OBSERVER_VERSION`, bumped each release. It is also unusable here.
Bumping it to `0.2.5` would mark all 43,502 of the owner's existing MP3 observations stale and force a full
rehash of a 50,000-file library over a NAS — to re-derive values that are already recorded and have not
changed meaning. The 0.2.5 brief is explicit that this is not required.

### What happens when the bytes have not changed?

A re-read of an unchanged file produces the same SHA-256 and the same size. `file_revision` carries
`UNIQUE (file_id, sha256, size_bytes)`, named `unique_observation`, whose documented meaning is "the same
content hash at the same path is the same observation". So there is literally no second revision to insert.

This was not hypothetical: the first implementation re-read the file, found the existing revision, reused it,
and left its stale `observer_version` in place. The condition that triggered the re-read therefore never
cleared, and the file would have been re-read on **every subsequent scan, indefinitely**, without ever
converging. The defect was found by a test asserting the second scan was quiet, not by reading the code.

## Decision

**Reader versions are per format**, declared in `catalogue/formats.py`:

| Suffix | Reader version | Why |
|---|---|---|
| `.mp3` | `0.2.0` | Unchanged in 0.2.5. Existing observations stay valid; no MP3 is re-read |
| `.flac` | `0.2.5` | New |
| `.m4a` | `0.2.5` | New |

An incremental scan skips a file only when size, mtime **and** the stored reader version all match what the
file's format currently requires. Size and mtime say the bytes are probably the same; they say nothing about
whether this release would read them the same way, which is the question when a reader has improved or a
format has become supported.

Holding `.mp3` at `0.2.0` is honest rather than merely convenient, and it rests on a specific fact: migration
`0003` backfills the new `container`, `audio_codec`, `lossless` and `bitrate_source` columns for existing MP3
revisions **in SQL**, from the `codec` value they already carry, with exactly the values the MP3 reader now
produces. A migrated revision and a freshly read one are therefore indistinguishable, so the scanner has no
reason to prefer either. The MP3 reading code moved module in this release and did not otherwise change; a
test asserts the version is still `0.2.0` precisely so that changing the behaviour forces the decision to be
made deliberately.

**A revision is immutable with respect to the file's content, not with respect to how well this application
could read it.** When the bytes match an existing revision but the reader version does not, that revision is
refreshed in place: its parse status, technical properties and reader version are rewritten, and its derived
`file_tags` and `file_artwork` rows are **replaced rather than merged**, so a field the previous reader
misread cannot survive beside its replacement. `observed_at` becomes the time of the re-read, because it
describes when the row's current contents were observed; the file's own first sighting is `file.first_seen_at`,
which is untouched.

**A re-read is counted as `files_promoted`, not `files_added` or `files_updated`.** Both of those describe the
file changing. Here the file did not change — only what this application can read about it did. Reporting a
support-status change as a file appearing would misdescribe it to the one person who knows it did not happen.

## Consequences

- The upgrade needs no rescan to be correct and no rehash to be complete. The owner runs one incremental scan,
  and the only files read are the ones that were never read before.
- There are two independent mechanisms for promotion, covering different cases. The 1,702 files have no
  revision at all, so the skip cannot fire and they are read as a matter of course; the version comparison
  covers a revision produced by an older reader. The second is what every later parser improvement will use,
  and it is tested on its own rather than only as a side effect of the first.
- `kind = 'audio_supported' AND state = 'unsupported'` is now a meaningful pair: a file whose format this
  release reads, inventoried before it could. The Overview reports the count with a prompt to scan, so the
  owner can watch 1,702 reach zero instead of wondering whether anything happened.
- Bumping a reader version is a decision with a cost measured in hours of NAS IO. It is recorded in one table,
  beside a comment saying so.
- Refreshing a revision is a deviation from strict immutability, bounded to the case where the content hash is
  unchanged. The alternative — widening `unique_observation` to include the reader version — was rejected
  below.

## Alternatives rejected

**A single global observer version.** Simpler, and it would have forced a full rehash of the owner's library
on every release that touched any parser. The cost falls entirely on the person with the largest collection.

**Add `observer_version` to `unique_observation`, so a re-parse inserts a new revision.** More faithful to
immutability, and it contradicts what the constraint is for: `unique_observation` exists to say that the same
bytes at the same path are one observation. It would also grow the revision history by one row per file per
parser improvement, for rows describing identical bytes, and leave the UI to explain why a file that never
changed has four revisions.

**Promote by extension instead of by version** — "re-read anything whose extension is newly supported".
Works once, for this release, and answers nothing for the next parser improvement. It would also need a
hard-coded list of which formats became supported when, in the scanner, where it would rot.

**A one-off migration that marks the affected rows for re-reading.** Would have worked for the 1,702 files,
and leaves the general problem unsolved, so the next release writes another one. It also cannot help the
files that have no revision to mark.

## Verification

Observed on a real upgrade from the actual released v0.2.4, not simulated:

A v0.2.4 worktree was built and run as a full stack against the 0.2.5 fixture library — 19 files including 6
FLAC, 2 M4A, a WAV and ancillary files. Release 0.2.4 catalogued the 8 FLAC/M4A files as `unsupported` with no
revision, and reported `seen=19 added=7`. Its PostgreSQL data directory was then carried over to the 0.2.5
stack, as the owner's bind-mounted volume will be.

```
migration_starting  current_revision=0002 expected_revision=0003
migration_complete  revision=0003 installation_id=305ad8bc… installation_first_seen=2026-12-01T14:47:31Z
```

After migration and before any rescan: 8 files reported as awaiting analysis; all 6 successfully parsed MP3
revisions backfilled to `mp3 / mp3 / lossless=false / frame_header`, still at reader version `0.2.0`; the one
malformed MP3 left NULL throughout, because nothing was ever parsed from it.

The first incremental scan after upgrading:

```
mode=incremental  seen=19  added=0  updated=0  unchanged=7  promoted=8  unsupported=4  failed=0
```

The second:

```
mode=incremental  seen=19  added=0  updated=0  unchanged=15  promoted=0  unsupported=4  failed=0
```

Checked by comparing the `file` table before and after:

- **File-id drift: none.** Every one of the 19 ids preserved.
- **`first_seen_at` drift: none.** Every history preserved.
- **MP3 files re-read: none.** All 7 kept the same revision row, the same `observed_at` and version `0.2.0`.
- **8 files promoted**, each with a new revision at version `0.2.5`.
- **Installation identity unchanged**, still recording `created_by_version = 0.2.4`.

The convergence defect was reproduced before it was fixed: `test_a_refreshed_revision_converges` asserts the
second scan promotes nothing, and fails against the implementation that reused the revision without
refreshing it.

**Not verified:** behaviour at the owner's scale. These figures come from a 19-file fixture library and a
19-file upgrade. The time an incremental scan of 50,140 files takes, and the time to parse 1,702 FLAC and M4A
files, are unmeasured — tracked as known issue K9.
