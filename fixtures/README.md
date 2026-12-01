# Test fixtures

Synthetic and redistributable test data only.

## Rules

1. **Never commit audio from a real music library.** Not a sample, not "just one
   track to test with". The owner's collection is private data and third-party
   copyrighted content; neither belongs in a public repository.
2. Audio fixtures must be **synthetically generated** (tones, silence, crafted
   byte patterns) or carry an explicit redistributable licence recorded here.
3. Fixtures are **read-only inputs**. Tests that need to mutate files copy them
   into a temporary directory first.
4. Keep fixtures small. They are checked out by every contributor and every CI run.

## Contents

### `music/`

The synthetic read-only music mount used by the local development stack, by the
automated test suite and by the release smoke gate.

Release 0.1 does **not** read the contents of this directory. It is used only to
verify that a music mount exists, is readable, and is genuinely mounted
read-only. Tests additionally assert that writes to it fail with `EROFS` and
that fixture bytes are unchanged after a full stack run.

Generated and documented in work item W7. Audio parsing fixtures arrived in
release 0.2.

#### `Various/windows-media-player-tags.mp3`

Deliberately awkward, and the most important fixture here. It carries:

- **`PRIV` frames with binary payloads.** Mutagen's `PRIV.HashKey` is
  `PRIV:<owner>:<data decoded as latin-1>`, so a UTF-16 payload — exactly what
  Windows Media Player and Amazon write — produces a frame *key* with a NUL
  between every character. PostgreSQL refuses NUL in `text` and `jsonb`.
- **A genre of sixty values**, longer than `file_tags.genre` (`varchar(256)`).

Both reached the database unaltered before 0.2.3 and raised `DataError`, which
is not an `OSError`, so it escaped the scanner's per-file handler, failed the
whole scan and discarded the uncommitted batch. On the owner's library that
stopped a 20,000-file scan at 50 catalogued files.

The fixture exists because the rest of this directory is too well-behaved: its
tags were written by this project, so nothing here resembled what a collection
assembled over twenty years by a dozen different programs actually contains.
**When adding fixtures, prefer data that is realistic over data that is tidy.**
