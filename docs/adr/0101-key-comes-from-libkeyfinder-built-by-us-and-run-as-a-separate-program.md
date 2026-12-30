# 0101. Musical key comes from libKeyFinder, built by us from pinned source and run as a separate program

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — AUD-01; settles the rest of known issue K4. Extends
[ADR-0016](0016-ffmpeg-and-chromaprint-as-separate-programs.md)

**Decision:** Key is worked out by libKeyFinder through the small program `keyfinder-cli`. Both are compiled in the
image build from archives fixed by commit and checksum. The image carries their source and licences. It is optional
at runtime, and is only ever given sound that FFmpeg has already decoded, never a music file.

**Forced-by:** AUD-01 asks for a local key, and the library for it was the open part of K4. On generated music our own
method was right 62 times in 124 against libKeyFinder's 86. Neither program is a Debian package, so nobody else
supplies the source that the GPL requires us to offer.

**Rejected:**

- Essentia: its AGPL licence would be permitted as a separate program, so that is not the reason. Its package holds a
  2015 FFmpeg, has no Linux ARM64 build and one old build for our Python, and names no complete source.
- madmom: its models forbid commercial use, a limit our own licence does not have.
- qm-dsp: wrong on every track tuned slightly sharp.
- Our own method alone: clearly less accurate. It is kept as a second opinion.
- Linking the library into our code: it would put the GPL on TrackLedger itself.
- Giving the program the music file: it loads the whole track, and a one-hour file passed 3 GB.
- Only linking to the source on GitHub: the offer would end when the page does.

**Consequences:** We own the build and must watch both projects for fixes. A build stops if the archive's checksum
changes. A tool that reads Debian packages does not see these programs, so the release adds them to its list of
contents itself. Expect about half the keys on real music to be exactly right, so uncertainty is always shown.

**Verification:** On 2026-12-30 both archives were downloaded and built in Debian trixie on ARM64 and, emulated, on
amd64. Both programs named a generated track's key correctly. With clear chords and scales in all 24 keys, 72 files of
72 were right once four spellings were translated. **Not verified:** a finished image, the NAS, or real music.
