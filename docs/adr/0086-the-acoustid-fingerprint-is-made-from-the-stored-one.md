# 0086. The fingerprint sent to AcoustID is made from the one the analysis stored

**Status:** Accepted
**Date:** 2026-12-29
**Deviates from specification:** No. Sets aside R13 of [the provider spike](../spikes/WORK-018.md), which suggested running `fpcalc` again

**Decision:** The metadata worker re-encodes the stored fingerprint into AcoustID's compressed text form. No audio is
read for a lookup, and the worker that talks to the internet still has no access to the music.

**Forced-by:** The analysis worker has the music and `fpcalc`; the metadata worker has neither the music mount nor a
reason to need it. AcoustID wants Chromaprint's compressed form, and the analysis stores the raw numbers.

**Rejected:**

- Mounting the music in the metadata worker: gives the one process that talks to the internet the whole library.
- A second job in the analysis pool to run `fpcalc` again: reads every file twice and makes one lookup wait on two pools.
- Storing the compressed form during analysis: a second copy of the same facts, and every library would need analysing
  again.
- A Chromaprint library: a new dependency for a short, fixed encoding.

**Consequences:** A track that has not been analysed cannot be identified by sound, and the page has to say so. The
encoding is ours to keep right, so a test compares it with `fpcalc`. A fingerprint longer than 120 seconds is cut to
that length; one made shorter by a setting is sent as it is and may be recognised less often.

**Verification:** On 2026-12-29 a prototype was compared with `fpcalc` 1.6.2 on eight generated files: tones, noise,
silence, an MP3, and lengths from 5 to 280 seconds. The text was identical every time, and the first part of a long
fingerprint was identical to the 120-second one. **Not verified:** the image's own `fpcalc` version, real music, and
AcoustID accepting the result.
