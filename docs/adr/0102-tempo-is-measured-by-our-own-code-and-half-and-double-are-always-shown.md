# 0102. Tempo is measured by our own code, and half and double are always shown

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — AUD-01

**Decision:** Tempo is measured by TrackLedger's own code on NumPy, which is already installed. Every tempo is shown
with its half and its double, and choosing one of those is the owner typing a value.

**Forced-by:** AUD-01 asks for tempo with half and double visible. In published tests even commercial DJ software is
wrong about one dance track in four, mostly by half or double.

**Rejected:**

- aubio, bpm-tools and SoundTouch: wrong on a third to a half of generated tracks.
- qm-dsp: less accurate, and needs a program of our own around it.
- Essentia: no more accurate on generated tracks, and refused for its packaging in
  [ADR-0101](0101-key-comes-from-libkeyfinder-built-by-us-and-run-as-a-separate-program.md).
- librosa: hundreds of megabytes for the same method.
- A preferred range, such as 88 to 175: a second setting to explain before anyone has asked for it.
- Showing half and double only when unsure: the measurement cannot tell when it has picked the wrong one.

**Consequences:** The method is ours to maintain, and any change to it is a new version. A track at 60 BPM can be
reported as a confident 120, so the levels are advice. If the check against the owner's own tags is poor, Essentia's
tempo method is the fallback and needs its own decision.

**Verification:** On 2026-12-30, 68 generated tracks from 60 to 180 BPM in four styles: 52 right to within 0.05 BPM,
16 half or double, none otherwise wrong. Of 39 marked clear, 36 were right and the other three were 60 read as 120.
Silence, noise, speech-like sound, random clicks and held chords gave no tempo. **Not verified:** any real music. No
published figure exists for this method.
