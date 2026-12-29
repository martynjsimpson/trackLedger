# 0084. A value is proposed only if the file's own format has a standard place for it

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Implements portability (PRD principle 11, META-10)

**Decision:** One table says which standard tag holds each field in MP3, FLAC and M4A, and in what form. A value
that does not fit is not proposed, and the reason is shown. Nothing is stored only in TrackLedger's own form.

**Forced-by:** The 0.5 release gate asks for portable proposals, and the writer arrives only in 0.7. An owner could
otherwise approve a change that can never be written.

**Rejected:**

- Leaving it to the writer in 0.7: the owner finds out long after approving.
- Rounding or rewording to fit: the file would then hold a value nobody approved.
- A private tag for what does not fit: other programs would not read it.
- Writing MusicBrainz IDs into files: useful to some programs, but nobody has asked, and the music makes sense
  without them.

**Consequences:** In M4A, a track number such as "A1" and a tempo such as 127.98 are held. Such a proposal from a
copy goes at the next simulation, with its approval if it had one. The musical key in M4A has no official tag, so
the name DJ programs share is used. The writer in 0.7 must use this same table.

**Verification:** On 2026-12-28 all eleven fields, including accented and Japanese text, were written to copies of
the fixture files with mutagen and read back unchanged by TrackLedger's readers: ID3v2.4, ID3v2.3, FLAC and M4A.
Full dates, "5/12" and "F# minor" also survived. M4A refused "A1" and 127.98. **Not verified:** a reader that does
not use mutagen, which the release tests must add.
