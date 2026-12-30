# 0023. Peak envelopes are a per-revision cached artefact, generated lazily in a media pool

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** **Minor.** `TECHNICAL_ARCHITECTURE.md` §4 lists a single `audio_analysis`
entity for derived audio measurement, and `PRD.md` §5.7 JOB-02 names four worker pools. This adds a separate
peaks table rather than extending the analysis entities, and a fifth pool, `media`. Both are recorded here
and in §4, §5 and §6 rather than taken quietly.
**Decides three things together:** where the data lives, which pool generates it, and what decodes the
audio. They are recorded as one record because each alternative was rejected for the same underlying reason
— a waveform resembles the 0.3 evidence machinery and must not share it.

**Decision:** A peak envelope lives in its own table, one current row per revision, holding a fixed-width
binary payload of per-bucket minima and maxima. It is generated lazily by a new bounded `media` pool, never
by a library-wide job, and decoded by the FFmpeg already in the image as a bounded subprocess, with no new
dependency.

**Forced-by:** Release 0.3.5 needs a min/max amplitude envelope over time buckets, computed from decoded
audio of a whole file, cached, versioned and served as a compact summary, with the player fully usable before
any envelope exists. The constraints come from the specifications rather than from preference: nothing may be
written inside the music tree, so storage is PostgreSQL or the managed asset store; the 0.3 acoustic
fingerprints are not waveforms and the two must never be interchangeable; cache keys are content or revision
plus algorithm version, never artist, title or path; generation is lazy and per requested track; and no
database transaction may be held open during decoding.

What makes this less obvious than it looks is that a peak envelope *resembles* the 0.3 analysis machinery and
differs from it in three ways that each pull in a different direction. The evidence mechanisms exist to
decide whether two files are the same recording, carry the weight a keeper decision rests on, and are
produced by a background sweep nobody waits for. An envelope draws a picture of one file, carries no
evidential weight at all, and is waited on by a person who just pressed play. Losing an envelope costs one
re-decode; losing evidence costs an analysis run.

**Rejected:**

- *Storage* — a fourth evidence mechanism in the existing table: its value column holds a hash under an
  index that exists so rows sharing a value can be grouped, and an envelope is never compared for equality
  with anything; its rows are what a keeper recommendation is computed from and what the analysis run
  counts, so a display artefact there makes the analysis report wrong; and worst, putting waveform data in
  the table holding fingerprints makes the conflation this release forbids *structurally* available, so
  somebody would eventually group by it.
- *Storage* — a file in the content-addressed asset store: it would work, and it is the wrong size of
  answer. That store earns its place for images whose identity *is* their content hash, where an envelope is
  8 KB and its identity is a revision plus an algorithm. A row cascades away with its revision for free
  where an orphaned file needs a sweeper nobody has written, and it would put a second storage system in the
  read path of an interactive request for no benefit.
- *Storage* — a JSONB array, or a `smallint[]`: 4000 numbers is roughly 20 KB of JSON text parsed on every
  read and write, with no fixed width and nothing stopping a float appearing where an integer was meant. An
  array type is better than JSON and still worse, because it round-trips through the driver's array
  adaptation element by element where binary is one `memoryview`.
- *Pool* — the existing analysis pool: it makes "lazy" mean "never". One library operation runs at a time
  ([ADR-0019](0019-one-library-operation-at-a-time.md)), the analysis worker takes one job at a time, and a duplicate
  analysis over 45,000 files takes hours, so an envelope queued behind one arrives after the owner has
  stopped listening. Adding workers so that an interactive job can jump a batch job is not a fix; it is
  two different latency requirements sharing one knob.
- *Pool* — generate inline in the API request: a 120-second decode becomes a 120-second HTTP request,
  nothing is restart-safe and nothing is cancellable.
- *Decoding* — an in-process decoder: re-opens the exact question
  [ADR-0016](0016-ffmpeg-and-chromaprint-as-separate-programs.md) closed, putting GPL-affected library code
  inside the application process and turning a missing dependency from a reported capability into an import
  error at startup. `libsndfile` additionally cannot decode ALAC in MP4, which is a format this project
  supports and whose lossless distinction is why it supports it.
- *Decoding* — adding NumPy for the min/max reduction: the assumption that the reduction needs it is what
  would smuggle in a new dependency, so it was measured rather than assumed. It does not — see Verification.

**Consequences:** Waveforms and fingerprints cannot be confused: separate table, separate version, separate
pool, and nothing in the peaks table is reachable from grouping or from the analysis run's counters. No new
dependency means no new licence review and no image growth, and a deployment without FFmpeg reports the
decoder unavailable and keeps working, exactly as decoded comparison and fingerprinting already do. Storage
is negligible — 8 KB per file, around 360 MB for a 45,000-file library *if every track were ever played*,
and in practice a small fraction of that because generation is lazy.

**What the envelope measures, and what it must not do.** Each bucket takes the minimum and maximum across
*all* channels' samples rather than a downmix, because averaging channels both cancels out-of-phase content
and applies a gain reduction — an amplitude change that would have to be declared, and which would make a
mono file's envelope not comparable with a stereo one. Peaks are read at the native sample rate, because a
resampler applies an anti-alias filter that lowers observed peaks. Nothing is normalised, because
normalising would make two copies of different loudness look identical, defeating both the display and the
deferred side-by-side comparison this data is built to be reusable by. The declared duration is not trusted:
samples are accumulated into a fine grid and collapsed once the real sample count is known, so the envelope
covers the true duration including leading and trailing silence without a second decode and without
believing a container that [ADR-0015](0015-bitrate-is-not-comparable-across-codecs.md) already showed can
misdescribe its own stream. Each of these — the channel reduction, the absence of scaling, the sample
format, the bucket-boundary jitter the collapse introduces, and the truncation when a decode cap is hit — is
reported on the response rather than left for a reader to assume.

**One current envelope per revision, not one per version**, which is the recorded reasoning of the evidence
table applied unchanged: keeping every historical algorithm version's output would grow without bound for a
question nobody asks, and the version that produced the current row is recorded on it.

**Invalidation is lazy, at read time, and needs no migration, sweeper or mass delete.** Changed audio is a
new revision with a new identity, so the old row is simply not found and a fresh generation happens. A
bumped algorithm version or changed configuration is treated as absence by comparing the row's triple with
the current one, so every envelope is invalidated by a one-line constant change and each is regenerated only
when something actually asks for it. The configuration hash deliberately does **not** cover the decode cap,
so raising the cap does not invalidate every envelope; instead truncation and the seconds actually analysed
are recorded, and a truncated row is regenerated once the cap has grown past what was analysed.

**Concurrent requests collapse onto the pending row, which is the lock**, claimed by one atomic statement so
two simultaneous requests cannot both win and only the winner enqueues. A generation counter is part of the
job's idempotency key because the queue returns an existing job for a known key *even when that job is
terminal* — without the counter, one failed generation would block every later attempt for that revision for
the lifetime of the database. Completion is a conditional update, which is §5's lease-token rule applied to
the row: zero rows updated means the input moved on while the decode ran, so the result is discarded and
logged. A pending row is reclaimable when its owning job is terminal or its lease has expired, reusing the
reservation fencing rather than a second liveness mechanism that is differently wrong. A cancelled
generation is retryable; a job that exhausts its attempts is not, which is what stops a decode that times
out every time from being retried on every play.

**The peak job does not acquire the library operation reservation.** It reads one file read-only and
produces a picture; it is not a library operation, and taking the [ADR-0019](0019-one-library-operation-at-a-time.md)
reservation would make every waveform wait for whatever scan or analysis is running — reintroducing the
exact failure that rejected the analysis pool. Concurrent revision replacement is handled by the generation
fence instead.

**The API answers 200 with a discriminated body** rather than signalling state through status codes, because
the player must render a working fallback for both the pending and the unavailable state and a 404 would be
indistinguishable from "no such file"; 404 means only that. **The envelope's duration is for display and
coverage, not a seek basis** — a click maps to a fraction of the audio element's own duration, because the
browser's decode and FFmpeg's can disagree by a few milliseconds and using the envelope's figure as the
denominator puts a slow drift into every seek.

Two costs fall outside this record and have to be paid elsewhere. A new worker service is needed, running
the backend image on the media pool with music read-only and no assets write access, which is
devops-engineer's to add and without which the release cannot be verified. And the migration that creates
the table must drop and recreate the job-pool check constraint to admit the new pool, reversing it on
downgrade, with the pool list in configuration changed to match or the status page will report a pool set
that does not match the database. Version bumps cost a re-decode per played track, spread over time, which
is the price of lazy invalidation and the right one, since the alternative is the library-wide waveform job
this release forbids.

**Follow-up, due at NAS acceptance for 0.3.5:** measure real decode-plus-reduce time on the NAS for a
typical track and for the longest file in the collection, and report it. The development-hardware figures
below leave headroom, but the NAS is slower and the decode timeout is the lever if a two-hour mix does not
fit.

**Verification:** **The reduction does not need NumPy.** Measured on 2026-12-02 with the project's own
interpreter (CPython 3.13.1, Apple silicon, development machine), reducing interleaved `s16le` PCM to a
10 ms fine grid using `min()`/`max()` over `memoryview.cast("h")` slices and over `array.array("h")` slices:

```
memoryview.cast      5 min stereo 44.1 kHz:  1.09 s   30,000 fine buckets   24.2M samples/s
array.array slice    5 min stereo 44.1 kHz:  0.98 s   30,000 fine buckets   26.9M samples/s
```

A five-minute track costs about one second of reduction and a two-hour mix extrapolates to 24–26 seconds,
both inside a 300-second budget with the decode on top, so the only argument for adding NumPy — that pure
Python cannot keep up — does not hold. The measurement is of random bytes, which is the worst case for
branch prediction and makes the figure conservative rather than flattering. There is no stdlib shortcut
either: `import audioop` raises `ModuleNotFoundError` under this interpreter, because PEP 594 removed it in
3.13, so its purpose-built `minmax` is not an option and the measurement is of the real alternative.

The FFmpeg invocation rests on behaviour already verified in
[ADR-0016](0016-ffmpeg-and-chromaprint-as-separate-programs.md), which observed raw PCM streamed to stdout
at the input's native rate and channel count with no resampling and no downmix, on the exact image base this
project ships. This decision changes only the sample format and adds a duration cap, both documented flags.

**Not verified, and named rather than assumed:** throughput on the NAS, which is the figure that decides
whether the defaults are right, owed at acceptance per the follow-up above; decode time for real FLAC and
ALAC files as opposed to the synthetic measurement above, since the reduction cost is measured and the
decode cost is not; and that a two-hour file in the owner's collection completes inside the default timeout.
If it does not, the honest outcome is a recorded decode timeout with the seek-bar fallback, which the player
ships regardless — not a broken player.
