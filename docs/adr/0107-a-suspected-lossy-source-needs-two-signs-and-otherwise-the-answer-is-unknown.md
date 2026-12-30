# 0107. A suspected lossy source needs two signs, and otherwise the answer is "could not tell"

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — AUD-02

**Decision:** A lossless file is said to show signs of a lossy source only when its sound stops sharply below 21 kHz
**and** has short gaps, just below that point, of the kind lossy encoders leave. A sharp stop alone, a natural fade
or too little sound is "could not tell". Lossy files are never given this check.

**Forced-by:** AUD-02 allows a heuristic, not a verdict. Missing a converted file costs little; accusing a genuine one
could lead the owner to throw it away.

**Rejected:**

- The point where the sound stops, alone: radio, older recordings, resampled files and many masters stop the same way.
- Naming the source, such as "MP3 at 128 kbps": different encoders and settings overlap.
- A percentage of likelihood: nobody has measured one on real music.
- Finding the encoder's own frame pattern: more sensitive, but a separate method for each format and version.
- A trained model: no lawful, representative set to train it on, and a large dependency.

**Consequences:** Many converted files are missed, including every one made from MP3 at 256 or 320 kbps in the tests.
"Nothing found" therefore never means "genuine", and the pages say so. A change to the limits is a new version of the
method.

**Verification:** On 2026-12-30 the limits were chosen on 266 generated files, then tried on 156 new ones. Of 95
genuine files, among them quiet, mono, dull, noisy, resampled and steeply filtered ones, none was accused in either
set. The rule found 30 of 66 made from MP3 at 128 or 192 kbps in the first set, and 6 of 24 in the second.
**Not verified:** any real music or any encoder other than LAME, FFmpeg's and Apple's AAC, and Opus.
