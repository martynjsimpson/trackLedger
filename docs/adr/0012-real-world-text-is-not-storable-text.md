# 0012. Real-world tag text is not storable text

**Status:** Accepted
**Date:** 2026-12-01
**Deviates from specification:** No. CAT-02 requires explicit errors rather than silent omissions, and
CAT-03 requires the raw frames be preserved. This records how both survive contact with a real library.

**Decision:** Tag values are cleaned and fitted at the point of writing — NUL characters removed, lone
surrogates repaired, values truncated to the column width read from the models by introspection rather than
restated as constants — and each file is written inside its own savepoint, so an unforeseen error costs that
one file, which is recorded as failed with its reason while the scan continues.

**Forced-by:** The owner's first scan of a real 20,000-file library stopped at 50 catalogued files with
`UntranslatableCharacter: \u0000 cannot be converted to text`. Mutagen's `PRIV.HashKey` is
`PRIV:<owner>:<data decoded as latin-1>`, so a `PRIV` frame carrying a UTF-16 payload — exactly what Windows
Media Player and Amazon write — produces a frame *key* with a NUL between every character, and PostgreSQL
rejects NUL in `text` and `jsonb` outright.

Two things then made one awkward file catastrophic. `DataError` is not `OSError`, and the scanner's per-file
handler caught only `OSError` and a changed-during-read error, so anything else propagated out of the loop,
failed the whole scan and discarded the uncommitted batch — up to 50 files of completed work, leaving the
library at the last commit boundary. And the reason was unreachable: the job and scan-run errors were both
recorded and neither was returned by any endpoint, so the interface showed a red FAILED badge and nothing
else, and the only way to learn what happened was to read the container logs. The same file also carried a
sixty-value genre tag, joined for display into 588 characters against a 256-character column — a second,
independent failure in the same file.

None of this was caught before release because the fixture library's tags were written by this project.
Nothing in it resembled a collection assembled over twenty years by a dozen different programs. That is the
same failure as the missing library row in
[ADR-0011](0011-library-provisioned-from-configuration.md): the test data was too well-behaved to find the
bug.

**Rejected:**

- Widen the columns — there is no width at which `varchar` accepts a NUL, so it does not address the actual
  failure, and it treats the symptom while the next unforeseen value fails the same way.
- Reject files whose tags are not clean — discards the owner's own data because another program wrote it
  badly, and CAT-02 is explicit that a file which cannot be fully read still belongs in the catalogue with
  its reason.

**Consequences:** A single unstorable file costs that file, which appears in the catalogue as failed with
why. Cleaning loses nothing that was not already lossy, because the raw frames are the preserved copy under
CAT-03 and the typed columns hold a searchable, display-sized rendering that the schema already documented as
lossy — though the frames are cleaned too, since that is where the NUL arrived. A truncated value keeps no
truncation flag, so a consumer needing the exact value reads the frames. The savepoint costs a round trip per
file; scans are dominated by hashing I/O so this is not expected to be material, but it is **not measured**
and known issue K9 still stands.

Two further consequences came out of the same incident and are part of this decision. A failed scan no longer
claims complete coverage: the flag previously described how far traversal reached before the exception, so a
scan that died partway still recorded true, and because marking files missing is gated on that flag a false
claim there is a data-safety problem rather than a cosmetic one. And failures are now returned by the API and
rendered in the interface beneath the failed row, with a failed scan badged red rather than grey.

Filenames whose bytes are not valid UTF-8 are stored with U+FFFD substitutions, so the stored path does not
round-trip to the file and the file on disk remains the authority for its name. **This path is untested**:
macOS enforces valid UTF-8 filenames, so the case could not be constructed on the development machine. It is
handled defensively and recorded in `TEST_DEBT.md`.

**Verification:** Executed, not assumed. The failure was reproduced from the owner's log: a `PRIV` frame with
a UTF-16 payload produces the frame key `PRIV:WM/Provider:A\x00m\x00a\x00z\x00o\x00n\x00`, and recording it
raises the identical error with the same context. With the fix reverted, `tests/test_scanner_resilience.py`
fails — 11 of 12 files catalogued and the hostile file lost — and with it all 12 are catalogued and the scan
completes; the test was confirmed to fail without the fix before being accepted. A separate reproduction with
a sixty-value genre tag failed the entire scan on 0.2.2, adding no files from ten otherwise perfect ones, and
completes on 0.2.3. `fixtures/music/Various/windows-media-player-tags.mp3` carries both hazards and the
release smoke gate asserts it is catalogued with no recorded failure. The failure reporting was checked in a
browser against an injected failed job and scan run.
