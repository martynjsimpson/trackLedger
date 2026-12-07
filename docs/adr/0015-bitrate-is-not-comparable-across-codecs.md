# 0015. A bitrate belongs to its codec, and is never compared across codecs

**Status:** Accepted — extended by [ADR-0020](0020-cross-codec-quality-is-held-for-review.md)
**Date:** 2026-12-01
**Release:** 0.2.5
**Deviates from specification:** No — constrains the CAT-04 and CAT-06 implementations shipped in 0.2.0.

**Decision:** Every bitrate is stored with the source it was measured from — `frame_header` for MP3's encoded
rate read from the MPEG frame headers, `frame_sizes` for FLAC's encoded rate derived from actual compressed
frame sizes, and `container_header` for what an MP4 declares, **which for ALAC is the decoded PCM rate**.
Nothing in the API returns a bitrate without its source, and no comparison, threshold or distribution spans
two sources.

**Forced-by:** Release 0.2's Overview has a "Below 192 kbps" tile counting 17,872 files, which is the single
most useful number on the page: on 43,502 MP3s assembled over twenty years it identifies the files genuinely
worth replacing. It is also an MP3 number, and 0.2 had no other kind of file to apply it to. The threshold was
written as a plain comparison over all audio, so adding FLAC and M4A would have swept in every lossless file
in the library and reported it as low quality — visibly, on the owner's first post-upgrade dashboard.

The investigation turned up something worse. **An ALAC file's reported bitrate is not the rate at which it is
stored.** Probed against Mutagen 1.48.1, a 2-second ALAC file of 34,875 bytes — about 139 kbps actually
stored — reports 1,411,200 bps, which is exactly 44,100 × 16 × 2: the decoded PCM rate declared in the
container atom. So the naive cross-codec comparison fails in both directions at once. Every FLAC would be
reported as low quality, and every ALAC file would sail past a "320 kbps and above" test, while neither number
says anything about the audio. FLAC is better — Mutagen derives its rate from real compressed frame sizes, so
it genuinely measures what is stored — but still not comparable with an MP3's, because a 900 kbps FLAC and a
320 kbps MP3 are not in the same units of quality.

**Rejected:**

- Normalise bitrates to a comparable scale — there is no such scale; a 256 kbps AAC and a 320 kbps MP3 are
  arguably equivalent and arguably not depending on encoder, material and listener, and a lossless file is
  not on the scale at all.
- Report ALAC's stored rate as file size over duration — a different measurement wearing the same name; it
  includes container overhead and metadata and is not what any other format's bitrate means.
- Drop the bitrate for lossless files — cleanest-looking, and it discards a real measurement, since FLAC's
  frame-size-derived rate is useful for comparing two FLACs of the same recording. The problem was never the
  number but comparing it with the wrong thing.
- Keep one threshold and exclude lossless files from it — nearly right, and it would still apply an MP3
  threshold to AAC, where 192 kbps means something different.

**Consequences:** The "Below 192 kbps" figure keeps meaning what it meant, and keeps its value on a library
that is 86% MP3. It is now scoped by detected codec rather than by file extension — an extension is a claim,
while the container value is what the reader established — and relabelled to name MP3, because
[ADR-0013](0013-issue-counts-are-about-audio.md) settled that a number needing a footnote is a number people
read incorrectly. The file detail view shows the source as a row of its own, with an explicit warning on a
container-declared lossless rate, because a bitrate without its provenance is a number that looks like
evidence.

Distributions are per codec and never pooled, and lossless codecs get no bitrate distribution at all, since
banding them would invite exactly the comparison this record exists to prevent; they are summarised by count
and bit-depth range instead, which are properties that do compare. There is no overall quality score, and
this release introduces nothing that could become one — quality-aware keeper selection is 0.3's problem and
is explicitly not a numeric bitrate contest.

Three narrower commitments follow. The lossless flag describes the codec, not the audio: it is recorded
because it is a fact about the file, and every place it surfaces says what it does not mean, since an MP3
decoded and re-encoded to FLAC reports true and is no better than the MP3 it came from — 0.3 must not rank
every FLAC above every MP3 on the strength of it. Bit depth is recorded for lossless codecs only, because
Mutagen reports 16 for AAC where a lossy transform codec has no sample precision and 16 is the decoder's
output rather than the file's property. And the MP3 bitrate mode flag is left NULL for FLAC and M4A, since
neither declares an equivalent; filling it in would record a property of the codec as though it had been
measured from the file, and every FLAC stream being variable by construction is not an observation.

Release 0.3 inherits a schema that makes the correct comparison easy and the incorrect one awkward, which is
the right way round. Adding a fourth format means deciding its bitrate source before it can be catalogued.
That is the intended friction.

**Verification:** Measured against Mutagen 1.48.1 on Python 3.13, on generated fixtures, before any of this
was implemented:

```
flac16.flac   2.0 s  bitrate  99,488    bits_per_sample 16   derived from frame sizes
flac24.flac   2.0 s  bitrate  99,664    bits_per_sample 24
aac.m4a       2.0 s  bitrate 117,406    codec mp4a.40.2  "AAC LC"   bits_per_sample 16 (meaningless)
alac.m4a      2.0 s  bitrate 1,411,200  codec alac       "ALAC"     bits_per_sample 16
              34,875 bytes on disk = ~139 kbps actually stored; 1,411,200 = 44,100 x 16 x 2
```

In the test suite, `test_alac_bitrate_is_marked_as_container_declared` checks the declared rate is more than
four times the rate implied by the file's own size, so the discrepancy is pinned rather than described;
`test_aac_bit_depth_is_withheld` and `test_alac_bit_depth_is_recorded` pin the asymmetry; and
`test_low_bitrate_returns_no_lossless_file` and `test_there_is_no_pooled_cross_codec_distribution` are the
two assertions that would fail if a later change reintroduced the cross-codec comparison. The release smoke
gate asserts the same against the running production image on every release: that the same `.m4a` container
yields both ALAC and AAC, that bitrate bands are scoped to MP3 and account for all of them, that no lossless
codec is given a bitrate distribution, and that the below-192-kbps filter returns MP3 files only.

**Not verified:** whether Mutagen reports a decoded-PCM bitrate for any AAC profile, as it does for ALAC.
Every AAC fixture tested reported a plausible encoded rate, and the source label is `container_header` for
the whole MP4 container either way, so the record stays accurate if it does.
