# 0023. Peak envelopes are a per-revision cached artefact, generated lazily in a media pool

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** **Minor.** `TECHNICAL_ARCHITECTURE.md` §4 lists a single
`audio_analysis` entity for derived audio measurement, and `PRD.md` §5.7 JOB-02 names four worker pools
— "discovery, local analysis, external lookups and execution". This adds a separate `file_peaks` table
rather than extending the analysis entities, and a fifth pool, `media`. Both are recorded here and in
§4, §5 and §6 rather than taken quietly.

## Context

Release 0.3.5 WORK-005 needs a min/max amplitude envelope over time buckets, computed from decoded
audio of a whole file, cached, versioned, and served as a compact summary. WORK-006 renders it and makes
it clickable to seek. Three things had to be decided before any of it could be built: where the data
lives, which worker pool generates it, and what decodes the audio.

The constraints are not negotiable and come from the specifications rather than from preference:

- **Nothing is written inside the music tree.** `PRD.md` §4 invariant 11 and the quarantine and
  exclusion rules in CAT-11 mean no sidecar and no cache file. Storage is PostgreSQL or the
  application-managed asset store.
- **The 0.3 acoustic fingerprints are not waveforms.** Separate stores, separate versions, never
  interchangeable.
- **Cache keys are file content or revision plus algorithm version**, never artist, title or path. Two
  distinct files sharing artist, title and duration must get different envelopes.
- **Generation is lazy and per requested track.** No full-library precompute, no library-wide waveform
  job, and the player must be fully usable before any envelope exists.
- **No database transaction may be held open during decoding** (§5).

What makes this less obvious than it looks is that a peak envelope *resembles* the 0.3 analysis
machinery and differs from it in three ways that each pull in a different direction.

| | 0.3 evidence (payload hash, decoded hash, fingerprint) | A peak envelope |
|---|---|---|
| What it is for | Deciding whether two files are the same recording | Drawing a picture of one file |
| Evidential weight | It is the evidence a keeper decision rests on | None. It is a display artefact |
| Who waits for it | Nobody. A run sweeps the library in the background | A person who just pressed play |
| Cost of losing it | An analysis run | One re-decode |

Treating it as a fourth evidence mechanism would borrow machinery built for the left-hand column and
inherit its latency, its grouping semantics and its place in a duplicate decision. None of those is
wanted.

## Options considered

### Storage, Option A — a fourth `file_evidence` mechanism

Faithful to the existing shape, no new table, and invalidation and cascade behaviour already exist.

Three things make it wrong. `file_evidence.value` is `TEXT` holding a hash, and its principal index
exists so that rows sharing a value within one comparison domain can be grouped — an envelope is never
compared for equality with anything, so it would sit in an index built for a question nobody will ask of
it. The table's rows are the evidence a keeper recommendation is computed from, and `analysis_run`
counts them; a display artefact appearing in those counters makes the analysis report wrong. Worst,
putting waveform data in the table that holds fingerprints makes the conflation this release explicitly
forbids *structurally* available — someone would eventually group by it.

### Storage, Option B — a new `file_peaks` table, payload in one `BYTEA`

A separate table with its own version and its own lifecycle, physically unable to be mistaken for
evidence. The payload is fixed-width binary: 2000 buckets of signed 16-bit min and max is 8,000 bytes,
which PostgreSQL stores inline or TOASTs and compresses transparently with no application-level
compression to get wrong.

### Storage, Option C — a file in the content-addressed asset store

There is a precedent: artwork and thumbnails are files there, the workers mount it read-write and the API
read-only ([ADR-0022](0022-the-worker-proves-the-assets-mount-writable.md)), so it would work.

It is the wrong size of answer. The asset store earns its place for images of tens or hundreds of
kilobytes whose identity *is* their content hash; an envelope is 8 KB and its identity is a revision plus
an algorithm, which is not a hash of the payload. A row cascades away with its revision for free, while
an orphaned file needs a sweeper nobody has written. And it would put a second storage system in the read
path of an interactive request for no benefit.

### Storage, Option D — a JSONB array of numbers

A 2000-bucket envelope is 4000 numbers, roughly 20 KB of JSON text, parsed on every read and every write,
with no fixed width and nothing stopping a float appearing where an integer was meant. Rejected on all
three counts. A PostgreSQL `smallint[]` is better than JSON and still worse than `BYTEA`: it round-trips
through psycopg's array adaptation element by element, where `BYTEA` is one `memoryview`.

### Pool, Option A — the existing `analysis` pool

No new container, no schema change, and the FFmpeg plumbing is already there.

It makes "lazy" mean "never". [ADR-0019](0019-one-library-operation-at-a-time.md) permits one library
operation at a time, `TRACKLEDGER_ANALYSIS_CONCURRENCY` defaults to 1, and a duplicate analysis over
45,000 files takes hours. An envelope queued behind one arrives after the owner has stopped listening.
Raising the concurrency to let an interactive job jump a batch job is not a fix; it is two different
latency requirements sharing one knob.

### Pool, Option B — a new bounded `media` pool

JOB-02 already specifies independent pools as the way to separate workloads, and `models.py` records that
`job.pool` is text with a CHECK precisely so that "adding it later is a one-line migration". A pool of its
own gets its own concurrency cap, its own worker service and its own queue depth, and a scan or an
analysis run no longer decides when a waveform appears.

The cost is honest and small: one more Compose service, one more entry in the pool CHECK and the
`WorkerPool` literal, and one more process holding database connections.

### Pool, Option C — generate inline in the API request

Fastest to write and immediately wrong. A 120-second decode becomes a 120-second HTTP request, nothing is
restart-safe, nothing is cancellable, and the acceptance criteria require a bounded worker consistent
with the existing job contract.

### Decoding, Option A — reuse the FFmpeg subprocess pattern of ADR-0016

`ffmpeg` is already in the backend image, already invoked through argument arrays with explicit timeouts
and bounded output, already optional at runtime with a capability report and a
`TRACKLEDGER_FFMPEG_PATH` override, and its licence position is already reviewed and recorded.
No new dependency, no new licence question, no image growth.

### Decoding, Option B — an in-process decoder (`pyav`, `soundfile`, `pyacoustid`-style binding)

This re-opens the exact question [ADR-0016](0016-ffmpeg-and-chromaprint-as-separate-programs.md) closed:
it puts GPL-affected library code inside the application process, and it turns a missing dependency from
a reported capability into an import error at startup. `soundfile`/`libsndfile` would additionally not
help, because it cannot decode ALAC in MP4 — which is a format this project supports and whose lossless
distinction is the reason it supports it.

### Decoding, Option C — FFmpeg plus NumPy for the min/max reduction

The reduction is the one part that is not FFmpeg's: a few hundred million 16-bit samples have to be
collapsed to per-bucket minima and maxima. The assumption that this needs NumPy is what would smuggle in a
new dependency, so it was measured rather than assumed. It does not — see **Verification**. (`audioop`,
which had a purpose-built `minmax`, was removed from the standard library in Python 3.13 by PEP 594, so
there is no stdlib shortcut either; the measurement is of ordinary `min()`/`max()` over a
`memoryview.cast("h")`.)

## Decision

**Storage: Option B. Pool: Option B. Decoding: Option A, with no new dependency.**

### The table

```
file_peaks
  id                 UUID PK
  library_id         FK library(id)       ON DELETE CASCADE, NOT NULL
  file_id            FK file(id)          ON DELETE CASCADE, NOT NULL
  revision_id        FK file_revision(id) ON DELETE CASCADE, NOT NULL, UNIQUE
  status             TEXT NOT NULL  CHECK IN ('pending','ok','failed')
  generation         INTEGER NOT NULL DEFAULT 1
  job_id             UUID NULL FK job(id) ON DELETE SET NULL
  algorithm          TEXT NOT NULL         -- 'ffmpeg-peaks'
  algorithm_version  TEXT NOT NULL         -- 'v1'
  config_hash        TEXT NOT NULL
  peaks              BYTEA NULL            -- CHECK (status = 'ok') = (peaks IS NOT NULL)
  bucket_count       INTEGER NULL
  sample_rate_hz     INTEGER NULL
  source_channels    INTEGER NULL
  sample_count       BIGINT NULL
  duration_ms        INTEGER NULL          -- decoded audio duration
  analysed_seconds   DOUBLE PRECISION NULL
  truncated          BOOLEAN NOT NULL DEFAULT false
  detail             JSONB NOT NULL DEFAULT '{}'
  requested_at       TIMESTAMPTZ NOT NULL DEFAULT now()
  computed_at        TIMESTAMPTZ NULL
  compute_ms         INTEGER NULL          -- wall-clock cost of generation
```

Indexes: the `UNIQUE (revision_id)` serves the read path; `(file_id)` for the per-file sweep; and a
partial index on `(requested_at) WHERE status = 'pending'` for reclaiming abandoned generations.

**`UNIQUE (revision_id)` — one current envelope per revision, not one per version.** This is
[`FileEvidence`](../../backend/trackledger/persistence/analysis.py)'s recorded reasoning applied
unchanged: keeping every historical algorithm version's output would grow without bound for a question
nobody asks, and the version that produced the current row is recorded on it. It is also what makes
concurrency collapse work, below.

`library_id` and `file_id` are denormalised exactly as they are on `file_evidence`, so a per-library
sweep and a per-file lookup need no join.

`duration_ms` is the decoded audio's duration; `compute_ms` is what generating it cost. `file_evidence`
uses `duration_ms` for the cost, so the names deliberately differ here — on a table that carries both,
one of them has to.

### The payload

One `BYTEA` holding `bucket_count` pairs of signed 16-bit little-endian integers, interleaved
`min₀,max₀,min₁,max₁,…`, full scale ±32767. The API returns it base64-encoded with
`encoding: "int16le-minmax-interleaved"`, so the client decodes it as one `Int16Array` and reads pairs.
No application-level compression: at 8 KB, TOAST already does it, and a second compression layer is a
second thing to get wrong.

### The algorithm, and what it must not do

`algorithm = "ffmpeg-peaks"`, `algorithm_version = "v1"`.

```
ffmpeg -nostdin -nostats -v error -i FILE -map 0:a:0 \
       -t <max_decoded_seconds> -f s16le -c:a pcm_s16le -
```

- **No `-ac`.** FFmpeg's downmix averages channels, which both cancels out-of-phase content and applies
  a gain reduction — an amplitude change that would have to be declared, and which would make a mono
  file's envelope not comparable with a stereo one. Instead each bucket takes the minimum and maximum
  across *all* channels' samples, reported as `channel_reduction: "peak-across-channels"`. True peaks,
  no averaging, no scaling.
- **No `-ar`.** A resampler applies an anti-alias filter, which lowers observed peaks. Peak detection
  reads the native rate.
- **No normalisation.** `amplitude_scaling: "none"`. Normalising would make two copies of different
  loudness look identical, which defeats both the display and the deferred side-by-side comparison
  (REQ-006) this data is built to be reusable by.
- **Single pass, no trust in the declared duration.** Samples are accumulated into a fine grid of 100
  buckets per second (`array.array("h")` accumulators, not a list of tuples), and the fine grid is
  collapsed to the final `bucket_count` by taking the minimum of minima and the maximum of maxima once
  the real sample count is known. This is why the envelope covers the true duration including leading
  and trailing silence without a second decode and without believing a container that
  [ADR-0015](0015-bitrate-is-not-comparable-across-codecs.md) already showed can misdescribe its own
  stream. Memory is bounded by the decode cap: one hour of fine buckets is 360,000 pairs, 1.4 MB.
- A track shorter than `bucket_count` fine buckets reports the fine count as its `bucket_count` rather
  than fabricating resolution it does not have.
- Fine-to-final collapse introduces up to 10 ms of bucket-boundary jitter. Recorded in `detail`, not
  hidden.
- 16-bit output from a 24-bit source changes peaks by less than 0.01 dB. It is a display artefact,
  declared as `sample_format: "s16le"` in the response.

`config_hash` covers the settings that change a non-truncated result: `bucket_count`, the fine
resolution, the sample format and the channel reduction. It deliberately does **not** cover
`max_decoded_seconds`, so raising the cap does not invalidate every envelope; instead `truncated` and
`analysed_seconds` are recorded, and a truncated row is regenerated when the cap has since grown past
what was analysed.

The subprocess is drained in fixed-size chunks with the deadline checked between chunks — the
[`decoded.py`](../../backend/trackledger/analysis/decoded.py) pattern — and **stderr goes to a temporary
file rather than a pipe**, because a pipe that fills while nobody is reading it deadlocks the decode.

### Invalidation

Both triggers are lazy, at read time. Neither needs a migration, a sweeper or a mass `DELETE`.

- **The audio input changed.** The read path looks up `file.current_revision_id`. New bytes are a new
  revision with a new identity, so the old row is simply not found and a fresh generation happens. The
  stale row is removed by the winning generation, which deletes `WHERE file_id = :file AND revision_id
  <> :revision`, keeping one envelope per file; and it cascades anyway if the revision is deleted.
- **The algorithm version was bumped.** The read path compares the row's `(algorithm,
  algorithm_version, config_hash)` with the current ones and treats a mismatch as absence. Every envelope
  is invalidated by a one-line constant change, and each is regenerated only when something actually asks
  for it — which is what "lazy, no library-wide waveform job" requires.

### Collapsing concurrent requests

The `pending` row *is* the lock. One atomic statement, so two simultaneous requests cannot both win:

```sql
INSERT INTO file_peaks (id, library_id, file_id, revision_id, status, generation,
                        algorithm, algorithm_version, config_hash, requested_at)
VALUES (:id, :lib, :file, :rev, 'pending', 1, :alg, :ver, :cfg, now())
ON CONFLICT (revision_id) DO UPDATE
   SET status = 'pending',
       generation = file_peaks.generation + 1,
       algorithm = :alg, algorithm_version = :ver, config_hash = :cfg,
       peaks = NULL, job_id = NULL, computed_at = NULL, detail = '{}'::jsonb,
       requested_at = now()
 WHERE file_peaks.status <> 'pending'
   AND (file_peaks.algorithm <> :alg
        OR file_peaks.algorithm_version <> :ver
        OR file_peaks.config_hash <> :cfg
        OR (file_peaks.status = 'failed' AND :retryable_failure))
RETURNING generation
```

Exactly one caller gets a row back, and only that caller enqueues. A caller that gets nothing re-reads
and reports what is there.

The job's idempotency key is `peaks:{revision_id}:{generation}`. `generation` is in the key because
`queue.enqueue` returns an existing job for a known key *even when that job is terminal* — without the
counter, one failed generation would block every later attempt for that revision for the lifetime of the
database.

Completion is a conditional update, which is §5's lease-token rule applied to the row:

```sql
UPDATE file_peaks SET status = 'ok', peaks = :peaks, ...
 WHERE revision_id = :rev AND generation = :gen AND status = 'pending'
```

Zero rows updated means the input moved on while the decode ran; the result is discarded and logged. A
`pending` row is reclaimable when its owning job has reached a terminal state or its lease has expired —
the same fencing [`reservations.py`](../../backend/trackledger/analysis/reservations.py) uses, rather
than a second liveness mechanism that is differently wrong.

A cancelled generation writes `failed` with `detail.reason = "cancelled"` and `detail.retryable = true`.
A job that exhausts its attempts writes `failed` with `retryable = false`, which is what stops a decode
that times out every time from being retried on every play.

### The pool, and what it must not take

A new pool `media` and a new job kind `peak_envelope`, with `TRACKLEDGER_MEDIA_CONCURRENCY` defaulting
to 1.

**The peak job does not acquire the library operation reservation.** It reads one file read-only and
produces a picture; it is not a library operation, and taking the ADR-0019 reservation would make every
waveform wait for whatever scan or analysis is running — reintroducing the exact failure that rejected
the `analysis` pool. Concurrent revision replacement is handled by the `generation` fence above, not by
excluding the scan.

New settings, all conservative and all configurable:

| Setting | Default |
|---|---|
| `TRACKLEDGER_MEDIA_CONCURRENCY` | 1 |
| `TRACKLEDGER_PEAKS_BUCKET_COUNT` | 2000 (100–8000) |
| `TRACKLEDGER_PEAKS_DECODE_TIMEOUT_SECONDS` | 300 |
| `TRACKLEDGER_PEAKS_MAX_DECODED_SECONDS` | 7200 |

### The API contract

One endpoint, `GET /api/v1/catalogue/files/{file_id}/peaks`, authenticated like every other private
read. It always answers `200` with a discriminated body rather than signalling state through status
codes, because WORK-006 must render a working fallback for *both* the pending and the failed state and a
`404` would be indistinguishable from "no such file":

```jsonc
{ "status": "ready", "file_id": "…", "revision_id": "…",
  "algorithm": "ffmpeg-peaks", "algorithm_version": "v1",
  "encoding": "int16le-minmax-interleaved", "peaks": "<base64>",
  "bucket_count": 2000, "full_scale": 32767,
  "duration_ms": 312480, "sample_rate_hz": 44100, "source_channels": 2,
  "sample_count": 13780488, "samples_per_bucket": 6890.244, "bucket_duration_ms": 156.24,
  "channel_reduction": "peak-across-channels", "amplitude_scaling": "none",
  "sample_format": "s16le", "analysed_seconds": 312.48, "truncated": false,
  "computed_at": "…" }

{ "status": "pending", "file_id": "…", "revision_id": "…", "job_id": "…", "retry_after_ms": 2000 }

{ "status": "unavailable", "file_id": "…", "revision_id": "…",
  "reason": "unsupported_format", "message": "…", "retryable": false }
```

`reason` is one of `not_audio`, `unsupported_format`, `file_missing`, `file_quarantined`,
`path_excluded`, `changed_on_disk`, `no_audio_stream`, `too_long`, `decoder_unavailable`,
`decode_timeout`, `decode_failed`. `404` means only "no such file ID".

**`duration_ms` is the decoded duration, and it is not the seek basis.** WORK-006 maps a click to
`fraction × audioElement.duration`, never to `fraction × duration_ms`: the browser's decode and
FFmpeg's can disagree by a few milliseconds, and using the envelope's figure as the denominator puts a
slow drift into every seek. The field is there for display and for verifying coverage.

## Consequences

- **A new worker service.** `docker-compose.yml`, `compose.dev.yaml` and `.env.example` need a
  `worker-media` service running the backend image with `--pool media`, mounting music read-only and
  needing no assets write access. That is devops-engineer's to add, and the release cannot be verified
  without it. The worker CLI takes one pool per process, so this is a service rather than a flag.
- **The migration alters a CHECK.** `WORKER_POOLS` gains `media`, so `ck_job_pool_is_known` must be
  dropped and recreated in the same migration that creates `file_peaks`, and reversed on downgrade. The
  `WorkerPool` literal in `config.py` and the pool list in the settings summary
  (`config.py`, `"pools": ["analysis", "metadata"]`) change with it, or the status page will report a
  pool set that does not match the database.
- **No new dependency, so no new licence review and no image growth.** ADR-0016's position is
  unchanged, and a deployment without FFmpeg reports `decoder_unavailable` and keeps working, exactly as
  decoded comparison and fingerprinting already do.
- **Waveforms and fingerprints cannot be confused.** Separate table, separate version, separate pool, and
  nothing in `file_peaks` is reachable from grouping or from `analysis_run`'s counters.
- **Envelope storage is negligible.** 8 KB per file, one per file after the sweep: around 360 MB for a
  45,000-file library *if every track were ever played*, and in practice a small fraction of that because
  generation is lazy.
- **Version bumps cost a re-decode per played track, spread over time.** That is the price of lazy
  invalidation and it is the right one: the alternative is a library-wide waveform job, which this
  release forbids.
- **Follow-up, due at NAS acceptance for 0.3.5:** measure real decode-plus-reduce time on the NAS for a
  typical track and for the longest file in the collection, and report it. The development-hardware
  figures below leave headroom, but the NAS is slower and `TRACKLEDGER_PEAKS_DECODE_TIMEOUT_SECONDS` is
  the lever if a two-hour mix does not fit.

## Verification

**The reduction does not need NumPy.** Measured on 2026-12-02 with the project's own interpreter
(CPython 3.13.1, Apple silicon, development machine), reducing interleaved `s16le` PCM to a 10 ms fine
grid using `min()`/`max()` over `memoryview.cast("h")` slices and over `array.array("h")` slices:

```
memoryview.cast      5 min stereo 44.1 kHz:  1.09 s   30,000 fine buckets   24.2M samples/s
array.array slice    5 min stereo 44.1 kHz:  0.98 s   30,000 fine buckets   26.9M samples/s
```

A five-minute track costs about one second of reduction; a two-hour mix extrapolates to 24–26 seconds.
Both sit inside a 300-second budget with the decode on top, so the only argument for adding NumPy — that
pure Python cannot keep up — does not hold. The measurement is of random bytes, which is the worst case
for branch prediction and makes the figure conservative rather than flattering.

**`audioop` is gone.** `import audioop` under the project interpreter raises
`ModuleNotFoundError: No module named 'audioop'`. PEP 594 removed it in 3.13, so its `minmax` is not an
option and the measurement above is of the real alternative.

**The FFmpeg invocation rests on behaviour already verified.** ADR-0016 observed that
`ffmpeg -nostdin -v error -i FILE -map 0:a:0 -f s32le -c:a pcm_s32le -` streams raw PCM to stdout at the
input's native rate and channel count with no resampling and no downmix, on the exact image base this
project ships. This decision changes only the sample format and adds `-t`, both documented FFmpeg flags.

**Not verified here, and named rather than assumed:**

- Throughput on the NAS, which is the figure that decides whether the defaults are right. Owed at
  acceptance, per the follow-up above.
- Decode time for real FLAC and ALAC files as opposed to the synthetic measurement above; the reduction
  cost is measured, the decode cost is not.
- That a two-hour file in the owner's collection completes inside the default timeout. If it does not,
  the honest outcome is a recorded `decode_timeout` with the seek-bar fallback, which WORK-006 ships
  regardless — not a broken player.

## Implementation notes for 0.3.5

The implementation uses an insert with conflict handling and a row lock in one
short transaction. The row lock serialises invalidation, explicit retry and job
creation. The worker checks its lease and the current revision before committing
a generation. A winning generation removes obsolete rows. Retrying a failed job
in Jobs allocates a fresh generation and refuses superseded revisions.

The decoder opens the validated descriptor through /dev/fd with the detected
demuxer. It discards stderr to bound disk use and reports path-free failures.
It reads up to one extra second to distinguish an exact fit from an over-limit
track. Over-limit audio returns too_long and the player keeps the ordinary seek
bar. Raising the duration limit makes that failure eligible for regeneration.

The browser supplies the expected revision to both media endpoints. The peaks
endpoint can also report revision_stale, cancelled or the shared resolver's
more specific refusal codes. The Compose service is named media. Each replica
handles one job at a time.

While waiting for a generation, the browser requests `poll=true`. A poll
returns a cancelled generation as unavailable, even though it is retryable.
Reopening the track or explicitly retrying the job can start a new generation.
An expired worker lease still permits recovery during polling.
