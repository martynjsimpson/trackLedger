# 0107. TrackLedger never says a lossless file came from a lossy source

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** Yes — AUD-02 asks for a suspected transcode indicator. Only the measurement is shown.

**Decision:** For a lossless file, TrackLedger reports where the high sound stops and whether there are gaps below that point. It answers "nothing found" or "could not tell", and never that the file shows signs of a lossy source. Lossy files are not given this check.

**Forced-by:** AUD-02 allows a heuristic, not a verdict. Missing a converted file costs little; accusing a genuine one could lead the owner to throw it away.

**Rejected:**

- The point where the sound stops, alone: radio, older recordings, resampled files and many masters stop the same way.
- A sharp stop with gaps below it: the first choice here. A few seconds from a narrower source, or a break with only high percussion, leaves the same gaps.
- Counting only short, separate gaps whose edge moves: it still accused 2 genuine sounds and found about 1 in 8 MP3 files.
- Finding the encoder's own frame pattern: probably the only route to a safe sign, but a separate method for each format, and not tried.
- A percentage of likelihood, or a trained model: nobody has a lawful, representative set to measure or train one on.

**Consequences:** The owner is shown a measurement and must judge it. "Nothing found" does not mean "genuine". A sign can be added later only by a new record and a new version of the method.

**Verification:** On 2026-12-30, on generated sound. The first rule accused 73 of 250 genuine sounds made to test it, and none of 143 ordinary ones. The best replacement accused 2 of the 250 and found 21 of 171 files made from MP3 at 128 to 192 kbps.
**Not verified:** any real music, and any encoder other than LAME and FFmpeg's and Apple's AAC.
