# ADR-0015: A bitrate belongs to its codec, and is never compared across codecs

**Status:** Accepted
**Date:** 2026-12-01
**Release:** 0.2.5
**Supersedes:** nothing. Constrains the CAT-04 and CAT-06 implementations shipped in 0.2.0.

## Context

Release 0.2's Overview has a tile reading "Below 192 kbps", which on the owner's library counts 17,872 files.
It is the single most useful number on the page, because on a collection of 43,502 MP3s assembled over twenty
years it identifies the files genuinely worth replacing.

It is also an MP3 number, and 0.2 had no other kind of file to apply it to.

Adding FLAC and M4A breaks that. The threshold was written as `bitrate_bps < 192_000` over all audio, and
left alone it would have swept in every lossless file in the library and reported them as low quality. The
failure is not subtle, and it would have been visible on the owner's first post-upgrade dashboard.

The investigation turned up something worse than the obvious problem. **An ALAC file's reported bitrate is not
the rate at which it is stored.** Probed directly against Mutagen 1.48.1:

```
alac.m4a   2.0 s, 34,875 bytes on disk   ->  info.bitrate = 1,411,200 bps
```

34,875 bytes over 2 seconds is about 139 kbps actually stored. 1,411,200 is exactly 44,100 × 16 × 2: the
**decoded PCM rate** declared in the container. Mutagen is reporting what the MP4 atom says, and for ALAC the
atom describes the uncompressed stream.

So the naive cross-codec comparison fails in both directions at once. Every FLAC in the library would be
reported as low quality, and every ALAC file would sail past a "320 kbps and above" test — while neither
number says anything about the audio.

FLAC is different again, and better: Mutagen derives FLAC's bitrate from actual compressed frame sizes, so it
is a true measure of what is stored. It is still not comparable with an MP3's, because a 900 kbps FLAC and a
320 kbps MP3 are not in the same units of quality.

## Decision

**Every bitrate is stored with its source**, in `file_revision.bitrate_source`:

| Value | Meaning | Formats |
|---|---|---|
| `frame_header` | Read from the MPEG audio frame headers. The encoded rate | MP3 |
| `frame_sizes` | Derived by the reader from actual compressed frame sizes. The encoded rate | FLAC |
| `container_header` | Declared by the container. **For ALAC this is the decoded PCM rate** | M4A |

A bitrate without its provenance is a number that looks like evidence. Nothing in the API returns one without
the other, and the file detail view shows the source as a row of its own, with an explicit warning on a
container-declared lossless rate.

**The 192 kbps threshold is scoped to MP3, by detected codec rather than by file extension**, and relabelled
"MP3 below 192 kbps". An extension is a claim; `container = 'mp3'` is what the reader established. The label
says MP3 because [ADR-0013](0013-issue-counts-are-about-audio.md) settled that a number needing a footnote to
be read correctly is a number people will read incorrectly.

**Bitrate distributions are per codec, and never pooled.** `/catalogue/distribution` returns one band set per
lossy codec present, plus the MP3 set under its original key with an explicit `bitrate_scope`. There is no
cross-codec distribution.

**Lossless codecs get no bitrate distribution at all.** Banding them would invite exactly the comparison this
ADR exists to prevent. They are summarised by count and bit-depth range instead, which are properties that do
compare.

**There is no overall quality score, and this release introduces nothing that could become one.** Quality-aware
keeper selection is release 0.3's problem, and the 0.2.5 brief is explicit that it "is not a numeric bitrate
contest".

**`lossless` describes the codec, not the audio.** It is recorded because it is a fact about the file, and
every place it surfaces says what it does not mean: an MP3 decoded and re-encoded to FLAC reports `true` and
is no better than the MP3 it came from. 0.3 must not rank every FLAC above every MP3 on the strength of this
column.

**Bit depth is recorded for lossless codecs only.** Mutagen reports `bits_per_sample = 16` for AAC; a lossy
transform codec has no sample precision, and 16 is the decoder's output rather than the file's property.
Recording it would be inventing a property the format does not have, so AAC's is NULL.

## Consequences

- The "Below 192 kbps" figure keeps meaning what it meant, and keeps its value on a library that is 86% MP3.
- A dashboard reader cannot accidentally compare a FLAC with an MP3, because the page never puts them in the
  same distribution.
- `bitrate_mode` is left NULL for FLAC and M4A. Neither declares an equivalent of MP3's CBR/VBR/ABR flag, and
  filling it in — "variable" for FLAC, say — would record a property of the codec as though it had been
  measured from the file. Every FLAC stream is variable by construction; that is not an observation.
- Release 0.3 inherits a schema that makes the correct comparison easy and the incorrect one awkward, which is
  the right way round.
- Adding a fourth format means deciding its `bitrate_source` before it can be catalogued. That is the
  intended friction.

## Alternatives rejected

**Normalise bitrates to a comparable scale.** There is no such scale. A 256 kbps AAC and a 320 kbps MP3 are
arguably equivalent and arguably not, depending on the encoder, the material and the listener; a lossless file
is not on the scale at all.

**Report ALAC's stored rate by dividing file size by duration.** Tempting, and it would be a different
measurement wearing the same name — it includes container overhead and metadata, and it is not what any other
format's bitrate means. The container's declared value is recorded as what it is, with a label saying so.

**Drop the bitrate for lossless files.** Cleanest-looking, and it discards a real measurement: FLAC's
frame-size-derived rate genuinely describes what is stored and is useful for comparing two FLACs of the same
recording. The problem was never the number; it was comparing it with the wrong thing.

**Keep one threshold and exclude lossless files from it.** Nearly right, and it would still have applied an
MP3 threshold to AAC, where 192 kbps means something different.

## Verification

Measured against Mutagen 1.48.1 on Python 3.13, on generated fixtures, before any of this was implemented:

```
flac16.flac   2.0 s  bitrate  99,488    bits_per_sample 16   derived from frame sizes
flac24.flac   2.0 s  bitrate  99,664    bits_per_sample 24
aac.m4a       2.0 s  bitrate 117,406    codec mp4a.40.2  "AAC LC"   bits_per_sample 16 (meaningless)
alac.m4a      2.0 s  bitrate 1,411,200  codec alac       "ALAC"     bits_per_sample 16
              34,875 bytes on disk = ~139 kbps actually stored; 1,411,200 = 44,100 x 16 x 2
```

Asserted in the test suite:

- `test_alac_bitrate_is_marked_as_container_declared` checks the declared rate is more than four times the
  rate implied by the file's own size, so the discrepancy is pinned rather than described.
- `test_aac_bit_depth_is_withheld` and `test_alac_bit_depth_is_recorded` pin the asymmetry.
- `test_low_bitrate_returns_no_lossless_file` and `test_there_is_no_pooled_cross_codec_distribution` are the
  two assertions that would fail if a later change reintroduced the cross-codec comparison.

Asserted in the release smoke gate against the running production image, so it is checked on every release:

```
PASS  the same .m4a container yields both ALAC (lossless) and AAC (lossy)
PASS  bitrate bands are scoped to MP3 and account for all 6 of them
PASS  no lossless codec is given a bitrate distribution: ['aac', 'mp3']
PASS  the below-192-kbps filter returns MP3 files only
```

**Not verified:** whether Mutagen reports a decoded-PCM bitrate for any AAC profile, as it does for ALAC.
Every AAC fixture tested reported a plausible encoded rate. The `bitrate_source` label is
`container_header` for the whole MP4 container either way, so the record stays accurate if it does.
