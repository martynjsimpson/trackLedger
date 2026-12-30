# 0091. A declined value is remembered for the track's audio, not for the copy that offered it

**Status:** Accepted
**Date:** 2026-12-29
**Deviates from specification:** No — carries out the owner's decision of 2026-12-29 for WORK-076

**Decision:** Declining a value records the field, the value and the audio of the two copies involved. It holds for
any set of copies in which at least one has that audio, whichever copy offers the value and whichever is kept. It
ends only when the owner takes it back or later accepts the same value. Two values are the same when they are
identical once spaces at the ends and Unicode form are ignored; two images, when their content is identical.

**Forced-by:** A decline was tied to one revision of each file, so another copy, a changed tag or a new keeper asked
again. The catalogue keeps a file's identity only while its path is unchanged, and new music at that path keeps the
old identity, so the file is the wrong thing to remember.

**Rejected:**

- The file: forgotten when a file is moved outside TrackLedger, and passed on to a different recording saved at the
  same path.
- The group's key: a file can be in several groups, and the key of a confirmed pair changes with either file.
- The file and its revision, as before: the fault being corrected.
- An accepted MusicBrainz recording: most tracks have none, and a decline would come and go with the match.
- Ignoring capitals or punctuation: "house" may be the correction the owner wants after refusing "House".
- Adding each new copy's audio to the decline: it would then spread along a chain of similar tracks to a recording
  nobody compared with the first.

**Consequences:** A better copy offering the same value later stays hidden, as the owner accepted, so what was
declined must be visible with a way to take it back. A declined value also no longer keeps a copy from being removed,
whichever copy holds it. Where one copy is confirmed the same as two others, a decline made with one of them holds
with the other, and goes no further. Once every copy has different audio, the question is asked again. A new version
of the audio hashes must carry declines over; until then only files whose bytes have not changed would keep them.

**Verification:** Prototyped on 2026-12-29 on a disposable PostgreSQL 16 on development hardware, with the real schema
at 0019. A decline still held after the kept file was retagged, for a new copy with the same audio, for the same file
at a new path, and for a pair sharing one copy; it did not hold for other audio at the same path. Finding the declines
for 50,000 files took 0.8 s, and 1.7 ms for one pair, with about 100 declines stored. **Not verified:** the finished
code, thousands of declines, or the NAS.
