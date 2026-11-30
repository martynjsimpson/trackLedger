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

Generated and documented in work item W7. Real audio parsing fixtures arrive in
release 0.2, when there is a parser to exercise them.
