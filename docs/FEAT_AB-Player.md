# TrackLedger — Feature brief: A/B audio comparison workstation

**Status:** deferred feature requirements; not an active development assignment.

**Target:** optional post-0.3.5 release (0.3.6 is a possible slot, not a commitment). Implement only when the owner explicitly activates this brief. Do not bundle it into 0.3.5 or assume it must precede 0.4.

## 1. Purpose

TrackLedger identifies candidate duplicate recordings using file hashes, encoded payload hashes, decoded audio equality where supported, fingerprints, text and duration evidence. These signals are valuable but do not settle every question. A DJ's collection can include radio edits, extended mixes, remixes, alternative masters, video rips, extra introductions or silence, and multiple encodings of the same recording.

The owner wants a dedicated comparison tool for deliberately investigating two physical files. The main use case is **visual inspection of the two waveforms and durations**, followed by listening when useful. Rapid mid-song A/B switching is useful but secondary. The basic persistent mini-player is a separate, more urgent feature (0.3.5) for casual preview and identification, and must not be held up by this brief.

A similar waveform and duration are supporting evidence, not proof of equality. An acoustic fingerprint may identify common musical content even when tracks differ in encoding or include extra material; a waveform envelope can show where structure, timing or amplitude differ. Neither alone establishes interchangeability or actual encoding quality. Existing duplicate evidence remains visible and authoritative within its documented semantics. The owner decides whether differences matter.

## 2. Entry points and scope

- Select exactly two playable physical-file entries in a catalogue or duplicate-review context, then invoke an `A/B Compare` action or icon. Offer a direct shortcut for comparing a pair within an existing duplicate group where useful.
- Allow comparison of two arbitrary catalogue files, including those not detected as potential duplicates. Do not require membership of a duplicate group.
- Open a dedicated, sufficiently wide comparison modal or equivalent focused overlay. Preserve the underlying page, selection and filters on close. Do not force a permanent side panel into the existing catalogue or main player.
- Use stable file IDs and expected revisions, never a shared recording ID or metadata label as the media source. Clearly distinguish A and B even if titles and artwork match.
- Only two files at a time. No multi-deck mixer, DJ performance features, automated editing or format conversion.

## 3. Core visual requirements

### AB-01 — Shared timeline and real waveforms

- Display two real full-track audio envelopes stacked vertically, with clear A/B labels, a common horizontal **absolute time scale** and visible duration markers. Set the default timeline to the longer of the two tracks. Shorter tracks end at their true duration; leave the rest empty instead of stretching or normalising the horizontal axis to fit.
- Reuse cached versioned waveform data from 0.3.5 where compatible. If higher resolution is required for zoom, generate bounded additional detail lazily or use a multiresolution representation. Never use fabricated or synthetic waveforms to represent a real library file.
- Preserve leading/trailing silence and timing offsets. Render amplitude consistently: provide a common amplitude scale by default or clearly label any normalised view. Independently normalised peaks can conceal mastering/level differences, so do not imply amplitude equivalence from them. Document channel reduction, bucket size and any limitations.
- Show elapsed position/playheads, time ticks and duration for each track. Clicking a waveform seeks that track. Provide useful zoom and horizontal pan with a shared time domain so corresponding sections remain comparable. No requirement for sample-accurate waveform display.
- Display actual loading, unavailable and error states. Never infer silence from missing waveform data.

### AB-02 — Context and evidence

Show each file's title, artist, version/remix where present, relative path or identifiable filename, duration, format/container, codec, bitrate with provenance where available, sample rate, channels, bit depth where meaningful, and artwork/other metadata as useful. Use existing observed data and show unknown values honestly.

Surface existing duplicate evidence for this pair: file equality, encoded-payload equality, decoded-audio equality, acoustic match and text/duration evidence, as available from the current implementation. Show algorithm/version and meaningful uncertainty rather than inventing confidence percentages or claiming a fingerprint proves equivalence. Distinguish evidence that was not calculated from a negative result.

### AB-03 — Listening and comparison controls

- Provide independent play/pause and seek controls for A and B. Default to a single audible source at a time to avoid overlapping tracks and misleading comparisons.
- Support optional linked seeking at the same absolute elapsed time, and a switch-to-other-file control that retains approximately the same position when valid. Independent playback from the start or any chosen section must remain simple.
- Label same-position switching as elapsed-time comparison, not sample-synchronised or content-aligned A/B. If the second track ends before the requested time, indicate the unavailable position rather than misleadingly claiming a match.
- Preserve the mini-player's existing queue and playback context. Recommended default: pause its playback when entering active comparison, prevent simultaneous audio, and return it to its prior paused position on close; do not auto-resume unexpectedly. The agent may choose an equivalent simple, predictable coordination model and document it.
- Do not change playback speed, apply EQ, compress, normalise loudness or otherwise process audible output by default. Keep source identity clear. No automatic volume matching required.

## 4. Optional enhancements, subject to evidence and owner need

Consider these only after core comparison works and only if justified by actual review experience:

- A clearly labelled optional offset/aligned view, based on reliable fingerprint alignment evidence or a manual offset. Preserve an easy return to the unaligned absolute timeline, because different intros and edits are important observations. Do not silently shift or time-stretch one track to make it look equivalent.
- Display matched intervals or potential additional intro/outro regions when supported by existing evidence. Do not invent automated edit detection based solely on similar-looking envelopes. Show the limitations of truncated fingerprints and uncertain alignment.
- Convenient links back to the duplicate decision controls or an existing supported keep/distinct review decision. Reuse the established decision model; never create an independent action system or automatically approve removal based on playback or waveform appearance.

No requirement for spectrograms, beat grids, tempo matching, cue points, automatic mastering analysis, sample-level null tests, waveform similarity scoring or advanced signal processing. Those are separate potential features, not implicit acceptance criteria.

## 5. Technical boundaries

Read the actual current PRD, architecture, ADRs, implementation and release history before planning. This feature should build on the existing authenticated media endpoints, application-shell playback coordination, file/revision identity and waveform cache introduced in 0.3.5. Avoid a second unrelated playback stack. Reuse format-neutral catalogue contracts and existing analysis workers where appropriate. Support MP3, FLAC and M4A/AAC/ALAC within tested browser capability; report codec limitations rather than silently transcoding.

All music access remains read-only for this feature, regardless of future execution capabilities. Apply authentication, path containment, quarantine/exclusion and stale-revision protections to media and waveform requests. Bound memory, CPU, decoder work, cache resolution and API response sizes; generate detail on demand, not for the entire library. No music-file writes, no new execution capability, no permanent deletion, no new external services. Comparison itself does not alter observed tags or create actions. Keep the existing queue and catalogue data intact through upgrades.

If activated, update the PRD and architecture to reflect the final approved release allocation, create a work-item plan and acceptance criteria, document material decisions and keep progress current. Do not change the existing roadmap merely because this deferred brief exists.

## 6. Acceptance criteria when activated

- From catalogue and duplicate review, selecting exactly two supported playable files exposes a comparison action; other selection counts do not. Verify identical titles with different physical files show the correct respective audio and details.
- Use representative synthetic audio pairs: equal audio with different tags; re-encoded copies; one with a known extra introduction; shorter edit; different level/mastering; and unrelated recordings of the same duration. Confirm actual waveform data and common time axis make differences visible without claiming equivalence. Include corrupt/unavailable input and codec limitations.
- Demonstrate actual waveform seeking, independent playback, linked seek and position-preserving switching, shared-axis zoom/pan, duration boundaries and clear playback source. Do not claim exact alignment unless verified separately. Confirm no simultaneous audible streams by default.
- Demonstrate opening/closing the comparison leaves the underlying UI selection, player queue and previous position in a predictable state. Verify navigation/logout and session expiry do not leak playback.
- Verify authenticated access, path/revision safety, bounded generation, reuse of cached data, source fixture hashes unchanged and absence of music writes. Test upgrade compatibility and preserve existing reconciliation decisions.
- Record actual test results, limitations and owner NAS acceptance using the established release process. Do not claim any matching accuracy or feature completeness that has not been demonstrated.

## 7. Product decision to revisit

After 0.3 duplicate analysis and 0.3.5 playback are in real use, review how often ambiguous duplicates require more than quick listening. If the existing evidence and mini-player are sufficient, defer this feature until it is useful. If implemented, prioritise visual inspection and comparison over sophisticated real-time A/B switching.
