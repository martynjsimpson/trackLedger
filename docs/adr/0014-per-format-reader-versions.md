# 0014. Reader versions are per format, and re-reading refreshes the observation

**Status:** Accepted
**Date:** 2026-12-01
**Release:** 0.2.5
**Deviates from specification:** **Minor** — a revision is refreshed in place when the content hash is
unchanged but the reader version is not, which bounds the immutable-revision design recorded in
[ADR-0010](0010-technical-properties-on-the-revision.md). It also refines the `observer_version` field
introduced in 0.2.0.

**Decision:** A reader version is declared per format rather than globally, and an incremental scan skips a
file only when size, mtime **and** the stored reader version all match what the file's format currently
requires. Where the bytes match an existing revision but the reader version does not, that revision is
refreshed in place rather than duplicated, and the re-read is counted as a promotion rather than as an
addition or an update.

**Forced-by:** Release 0.2.5 adds FLAC and M4A to a catalogue that previously read MP3 alone, which creates a
problem with no equivalent in 0.2 and is the one requirement in the release that could have failed silently
and stayed failed. The owner's library holds 495 FLAC and 1,207 M4A files, every one inventoried by 0.2 as
unsupported with no revision — correctly, since nothing was parsed. **Their size and modification time will
never change**, and an incremental scan decides whether to re-read by comparing size and mtime against the
current revision, so those 1,702 files would be skipped on every scan for ever, the dashboard would keep
reporting them as unsupported, and nothing would look broken.

Two questions had to be answered to use the version field that already existed for this purpose. *Which
version does a file need?* A single global version bumped each release is unusable here: bumping it would
mark all 43,502 existing MP3 observations stale and force a full rehash of a 50,000-file library over a NAS
to re-derive values that are already recorded and have not changed meaning. *What happens when the bytes have
not changed?* A re-read of an unchanged file produces the same hash and size, and the revision table's unique
observation constraint means there is literally no second revision to insert. That was not hypothetical: the
first implementation re-read the file, found the existing revision, reused it and left its stale version in
place, so the condition that triggered the re-read never cleared and the file would have been re-read on
every subsequent scan indefinitely without converging. The defect was found by a test asserting the second
scan was quiet, not by reading the code.

**Rejected:**

- A single global observer version — simpler, and it would force a full rehash of the owner's library on
  every release that touched any parser, with the cost falling entirely on the person with the largest
  collection.
- Add the reader version to the unique observation constraint, so a re-parse inserts a new revision — more
  faithful to immutability, but it contradicts what the constraint is for, namely that the same bytes at the
  same path are one observation; it would grow the history by a row per file per parser improvement, for rows
  describing identical bytes, and leave the UI to explain why a file that never changed has four revisions.
- Promote by extension rather than by version — works once, for this release, and answers nothing for the
  next parser improvement; it would also need a hard-coded list of which formats became supported when,
  living in the scanner where it would rot.
- A one-off migration marking the affected rows for re-reading — would have worked for these 1,702 files and
  left the general problem unsolved, so the next release writes another one, and it cannot help files that
  have no revision to mark.

**Consequences:** The upgrade needs no rescan to be correct and no rehash to be complete: the owner runs one
incremental scan and the only files read are the ones never read before. MP3 is held at its existing version
deliberately, and that rests on a specific fact — the migration backfills the new container, codec, lossless
and bitrate-source columns for existing MP3 revisions in SQL, from the value they already carry, with exactly
what the MP3 reader now produces, so a migrated revision and a freshly read one are indistinguishable and the
scanner has no reason to prefer either. A test asserts the MP3 version is unchanged precisely so that
altering the behaviour forces the decision to be made deliberately.

Two independent promotion mechanisms now exist, covering different cases: files with no revision at all
cannot trigger the skip and are read as a matter of course, while the version comparison covers a revision
produced by an older reader. The second is what every later parser improvement will use, so it is tested on
its own rather than only as a side effect of the first. A supported-format file inventoried before it could
be read is now a meaningful state, and the Overview reports the count with a prompt to scan, so the owner can
watch 1,702 reach zero instead of wondering whether anything happened.

Refreshing a revision means its parse status, technical properties and reader version are rewritten and its
derived tag and artwork rows are **replaced rather than merged**, so a field the previous reader misread
cannot survive beside its replacement. The observation timestamp becomes the time of the re-read, because it
describes when the row's current contents were observed; the file's own first sighting is a separate column
and is untouched. Counting a re-read as a promotion matters because the alternatives both describe the file
changing, and here it did not — only what this application can read about it did.

Bumping a reader version is a decision with a cost measured in hours of NAS IO. It is recorded in one table,
beside a comment saying so.

**Verification:** Observed on a real upgrade from the actual released v0.2.4, not simulated. A v0.2.4
worktree was built and run as a full stack against the 0.2.5 fixture library — 19 files including 6 FLAC, 2
M4A, a WAV and ancillary files — where 0.2.4 catalogued the 8 FLAC/M4A files as unsupported with no revision
and reported `seen=19 added=7`. Its PostgreSQL data directory was then carried over to the 0.2.5 stack, as
the owner's bind-mounted volume will be.

After migration and before any rescan: 8 files reported as awaiting analysis; all 6 successfully parsed MP3
revisions backfilled to `mp3 / mp3 / lossless=false / frame_header` and still at the MP3 reader version; the
one malformed MP3 left NULL throughout, because nothing was ever parsed from it. Then:

```
first scan   mode=incremental seen=19 added=0 updated=0 unchanged=7  promoted=8 unsupported=4 failed=0
second scan  mode=incremental seen=19 added=0 updated=0 unchanged=15 promoted=0 unsupported=4 failed=0
```

Checked by comparing the file table before and after: no file-id drift, with every one of the 19 ids
preserved; no first-seen drift, with every history preserved; no MP3 re-read, all 7 keeping the same revision
row, timestamp and version; 8 files promoted, each with a new revision at the new version; and installation
identity unchanged, still recording the creating version as 0.2.4. The convergence defect was reproduced
before it was fixed — `test_a_refreshed_revision_converges` asserts the second scan promotes nothing, and
fails against the implementation that reused the revision without refreshing it.

**Not verified:** behaviour at the owner's scale. These figures come from a 19-file fixture library and a
19-file upgrade. The time an incremental scan of 50,140 files takes, and the time to parse 1,702 FLAC and M4A
files, are unmeasured — tracked as known issue K9.
