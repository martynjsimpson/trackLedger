# TrackLedger development progress

**Current release:** 0.3.0 (prepared) | **Specifications:** PRD v0.9, architecture v0.5
**Status:** Release 0.1 accepted. Releases 0.2, 0.2.5 and 0.2.6 feature-complete, awaiting NAS
acceptance. **Release 0.3 (duplicate discovery and review) is implemented and verified against the
production-topology stack** — see §1d. It has **not** been deployed to the NAS and its owner
acceptance gate is outstanding. Built to [`RELEASE_0.3_PLAN.md`](RELEASE_0.3_PLAN.md).
**Last updated:** 2026-12-02

> This document is the durable record of project state. It is maintained so that a developer or agent
> arriving with no knowledge of previous conversations can resume from it alone.
>
> **Rule for this file:** record what was *verified by execution*, and mark anything unverified as such. Do
> not record an expected result as an observed one. This file was rewritten on 2026-12-01 after it fell
> behind the real implementation during the 0.1.0 deployment; if it looks stale again, trust the code.

---

## 1. Where to start if you are new here

1. [`PRD.md`](../PRD.md) — behavioural requirements. Authoritative.
2. [`TECHNICAL_ARCHITECTURE.md`](../TECHNICAL_ARCHITECTURE.md) — implementation baseline. Authoritative.
3. [`adr/`](../adr/) — decisions taken, including deviations. **Read ADR-0005, 0007 and 0008 before touching
   anything to do with mounts or container users.**
4. [`CONTRIBUTING.md`](../../CONTRIBUTING.md) — the safety rules are not optional.
5. [`TEST_DEBT.md`](../TEST_DEBT.md) — what is deliberately untested, now prioritised.
6. [`RELEASE_0.1_PLAN.md`](RELEASE_0.1_PLAN.md) — the plan 0.1 was built to. Historical; §7 below is the
   authoritative record of what was delivered.

**Scope discipline:** release 0.1 performs no music processing. Do not implement 0.2+ functionality without
an agreed plan.

---

## 1a. Release 0.2 — implemented, awaiting acceptance

| # | Work item | Status |
|---|---|---|
| V1 | Per-service database roles | ✅ Complete |
| V2 | Single-owner authentication | ✅ Complete |
| V3 | Catalogue schema | ✅ Complete |
| V4 | Scan traversal, containment, exclusions | ✅ Complete |
| V5 | File observation: hash, tags, technical properties | ✅ Complete |
| V6 | Embedded artwork and thumbnails | ✅ Complete |
| V7 | Catalogue API | ✅ Complete |
| V8 | Issue-driven Overview | ✅ Complete |
| V9 | Scan orchestration and job control | ✅ Complete |
| V10 | Dark-only frontend shell and catalogue | ✅ Complete |
| V11 | Safety, smoke gate, performance | ✅ Gate extended; **performance not yet measured on real hardware** |
| V12 | Documentation and release 0.2.0 | ✅ Complete |
| V13 | **NAS acceptance — human gate, owner only** | ⬜ **Outstanding** — deploy 0.2.4 |

### Verified for 0.2, by execution

| Check | Result |
|---|---|
| Database role separation | API cannot `CREATE TABLE` or `UPDATE deployment_marker`; worker cannot `DROP TABLE`. Asked of PostgreSQL, not inferred from grants |
| Role migration in place | 0.1 database upgraded with installation identity and data intact |
| Authentication | Every route either carries the owner dependency or is in an explicit public list, asserted by enumerating the app's real routes |
| CSRF | Cross-origin POST with a valid cookie refused; same-origin accepted |
| Quarantine containment | `_quarantine/must-never-be-catalogued.mp3` is visible to the container and absent from the catalogue |
| Symlink containment | A symlink out of the library is not followed; a loop terminates |
| Partial coverage | An unreadable directory sets `coverage_complete=false` and nothing is marked missing |
| Artwork deduplication | Two tracks sharing a cover produce one asset and two links |
| Thumbnails | 600×600 PNG → 1,822-byte WebP; decode limits enforced |
| Malformed file | Catalogued with "can't sync to MPEG frame", not dropped |
| Incremental rescan | No new revisions for unchanged files |
| **Library bytes unchanged** | SHA-256 identical before and after a full scan |
| Overview honesty | Before any scan every metric reads `not_analysed`, never zero |
| Count/filter agreement | "Missing title 7" opens a view headed "7 files matching Missing title" |
| Smoke gate | All 10 sections pass, including the new catalogue scan section |
| **Hostile tags survive a scan** | A `PRIV` frame whose key contains NUL and a 588-character genre are both catalogued; with the fix reverted the test fails and the file is lost |
| Failure reporting | A failed job and a failed scan were injected and checked in a browser: both render their error, and a failed scan is badged red |
| **Library provisioned from empty** | Dev stack destroyed and rebuilt with an empty database: `migrate` logged `library_provisioned` and the smoke gate passed with no manual SQL |
| Provisioning is idempotent | A second `migrate` run returned the same `library_id` and left one row |
| Quarantine change retention | Changing `TRACKLEDGER_QUARANTINE_DIR` retained the old path, reclassified the one catalogued file under the new path, and the next scan reported `files_missing=0` |
| **Issue counts exclude non-audio** | A seeded catalogue reports `missing_artist = 1`, not 3. With the fix reverted the three affected tests fail. The gate queries all seven issue filters against the running stack and fails if any returns an unsupported file |
| **Composition reconciles** | The release gate reported `6 audio + 4 unsupported = 10` against the fixture library |
| **Browsing agrees with its drill-down** | Artist groups and the file counts their rows open are the same number, asserted in the gate and checked in a browser |
| **Distribution marks what is analysed** | `mp3` analysed, `wav` not; bitrate bands account for every audio file |
| **Cancellation and retry work end to end** | A queued scan cancelled through the API; a failed job retried in a browser enqueued a new job and left the original's error intact |
| **Heartbeat survives a long job** | A 3-second job with a 0.5-second heartbeat interval: the heartbeat advances *while the job is running*. With the fix reverted the test fails |
| **Mount identity and free space** | Settings shows `0:44 (virtiofs)`, `read-only`, `51 GB free of 996 GB (95% used)` — no host path disclosed |
| **Collapsed failure detail** | A five-line scan failure renders as one line with `+4 more`, and expands in full on click |
| Suite | 356 tests pass; ruff, mypy strict, eslint, tsc, vite build all clean; the full 10-section smoke gate passes against a built stack |

### 0.2 closeout audit — every CAT and JOB requirement, re-checked against the code, 2026-12-01

Done for 0.2.4 at the owner's request: "re-check the PRD and make sure we have met the requirements of
0.2". Three P0 requirements were specified and had never been built. They are built now. Where a
requirement is judged met by something other than a literal reading, the reasoning is stated rather than
the box simply being ticked.

| Req | Requirement | Verdict |
|---|---|---|
| CAT-01 | Mounted root, validated readability, **mount identity and free space in Settings** | ✅ **Fixed in 0.2.4.** Identity and free space were never displayed; the probe now reports the kernel device number and filesystem type (never the host path — that is the operator's configuration) and `statvfs` free space |
| CAT-02 | Owner-initiated recursive scan, incremental/full, exclusions, quarantine pruned during traversal, coverage semantics | ✅ Verified by fixtures and by a 50,140-file real scan |
| CAT-03 | Stable id, path, size, timestamps, SHA-256, all frames including unknown, originals separate from normalised | ✅ |
| CAT-04 | Duration, codec, sample rate, channels, bitrate mode; unavailable ≠ zero; analyser version | ✅ |
| CAT-05 | Searchable paginated catalogue, sortable/filterable; detail with original tags and provenance | ✅ Duplicates and errors-as-a-sort are 0.3; BPM/key are read and displayed, not calculated |
| CAT-06 | Dashboard with file count, **format/bitrate distribution**, coverage, scan errors; drill-down from every metric | ✅ **Fixed in 0.2.4.** No distribution existed. `GET /catalogue/distribution` now reports extensions across everything inventoried (marking which this release analyses) and bitrate bands across audio |
| CAT-07 | Browser audio preview | ⬜ **P1, deliberately not in 0.2.** Not in the agreed plan |
| CAT-08 | Issue-driven Overview; distinguish not analysed / unavailable / in progress / zero | ✅ The four states were always honest. 0.2.4 fixed what the numbers *counted* — see ADR-0013 |
| CAT-09 | Combined filters, grouping, **artist and album browsing with counts and drill-down**, cross-page selection | ✅ **Fixed in 0.2.4.** Browsing never existed. Added as views within the Catalogue, not a fifth nav item, because §8.2 fixes the navigation and CAT-09 rules out an album-first workflow. **Configurable columns remain unbuilt** — logged in `TEST_DEBT.md`, not claimed here |
| CAT-10 | Coverage per field, issue counts, scan progress; no composite health score | ✅ Judged met: the issue counts *are* the per-field measure, and 0.2.4 added the denominator (`Audio files`) that makes them readable as coverage. No composite score exists, as required |
| CAT-11 | Quarantine reserved, pruned during traversal, previous locations retained | ✅ Verified, including a quarantine rename retaining the old path |
| JOB-01 | Durable state, progress, stage, **elapsed time**, errors | ✅ **Elapsed time added in 0.2.4.** `paused` is still absent by design — see `JobState`'s docstring; nothing in 0.2 can pause |
| JOB-02 | Independent pools, checkpointing at file level | ✅ `analysis` and `metadata`; checkpoint every 50 files. Per-pool CPU/IO limits are Compose-level, not application configuration |
| JOB-03 | Restart-safe retries, **cancellation at safe boundaries**, **explicit retry of failures** | ✅ **Fixed in 0.2.4.** The queue has honoured cancellation since 0.2 and the worker stops at an item boundary — but **nothing exposed it**, so the only way to stop a 50,000-file scan was to restart the container. `POST /jobs/{id}/cancel` and `/retry` now exist, with controls on Jobs and a Stop button on the Overview |
| JOB-04 | Scheduled scans, quiet hours | ⬜ **P1, release 0.8** |
| JOB-05 | CSV/JSON export, documented backup and restore | ⬜ **P1, release 0.8.** Backup/restore *is* documented in the README |

**Three P0 requirements had been missed: CAT-01's free space and mount identity, CAT-06's distribution,
CAT-09's browsing — and JOB-03's cancellation, which is the one that mattered in practice.** The lesson is
the same one 0.2.2 taught: a requirement with no gate asserting it is a requirement nobody notices is
missing. Each of the four now has an assertion in `scripts/smoke-test.sh`, not only a unit test.

### Known gaps in 0.2

- **A savepoint per file is unmeasured overhead.** It is expected to be lost in hashing I/O, but that is an
  expectation, not a measurement. Tracked with K9.
- **Filenames that are not valid UTF-8 are handled but untested.** They are stored with U+FFFD
  substitutions, so the stored path does not round-trip to the file. macOS enforces valid UTF-8 filenames,
  so the case could not be constructed on the development machine.
- `library.mount_identity` is still never populated, although Settings now *displays* mount identity
  (0.2.4, from the worker's live probe, which is the honest source — the migration task has no music
  mount). The column remains dormant: nothing writes it and nothing reads it. Detecting a *replaced*
  mount across restarts still needs it, which is 0.3 work.
- **Configurable columns (CAT-09) are not built.** Filters, sorting, grouping and cross-page selection
  are; choosing which columns the table shows is not.
- **Performance is unmeasured.** No 50,000-file benchmark has been run. The PRD's 1 s p95 target is a
  target, not a measurement, and the plan's V11 acceptance criterion for it is not met.
- Bulk *operations* do not exist; the frozen selection mechanism does, because getting it wrong in 0.4
  would mean acting on files nobody reviewed.
- Settings is read-only. Configuration comes from the environment, so an editable form would be a lie.

## 1b. Release 0.2.5 — native FLAC and M4A, implemented and awaiting acceptance

Extends the read-only catalogue to FLAC and M4A before 0.3 builds duplicate analysis on an MP3-only
schema. Plan: [`RELEASE_0.2.5_PLAN.md`](RELEASE_0.2.5_PLAN.md).

### Verified for 0.2.5, by execution

| Property | Evidence |
|---|---|
| Three formats read natively | 469 backend tests pass, including 40 reader tests against committed fixtures |
| AAC and ALAC distinguished inside one container | `test_the_same_extension_yields_opposite_codecs`; smoke gate asserts it against the production image |
| MP3 thresholds confined to MP3 | `test_low_bitrate_returns_no_lossless_file`, plus a smoke-gate assertion on every release |
| Misleading extension is an error, not a parse | A WAV named `.flac` records `malformed` and claims no container; asserted in tests and in the gate |
| Artwork deduplicates across formats | One cover embedded in both an MP3 and a FLAC resolves to one asset; asserted in tests and in the gate |
| Upgrade from the real v0.2.4 | A v0.2.4 stack was built, run and its database carried over. See below |
| Scan counters reconcile | `seen = added + updated + unchanged + unsupported + promoted + failed`, asserted |
| Nothing written to the library | Fixture SHA-256 digests identical before and after a full scan |

### The upgrade, measured on a real v0.2.4 installation

Not simulated. A v0.2.4 worktree was built as a full Compose stack against the 0.2.5 fixture library (19
files, 6 FLAC, 2 M4A, 2 WAV, ancillary). 0.2.4 catalogued the 8 FLAC/M4A files as `unsupported` with no
revision and reported `seen=19 added=7`. Its PostgreSQL data directory was then carried over to the 0.2.5
stack, as the owner's bind mount will be.

| Step | Result |
|---|---|
| Migration | `0002 → 0003`, installation id and `first_seen` preserved |
| Immediately after migration | 8 files reported as awaiting analysis; 6 MP3 revisions backfilled to `mp3/mp3/lossless=false/frame_header` in SQL; the malformed MP3 left NULL |
| First incremental scan | `seen=19 added=0 updated=0 unchanged=7 promoted=8 unsupported=4 failed=0` |
| Second incremental scan | `promoted=0 unchanged=15` — converged |
| File-id drift | **None.** All 19 preserved |
| `first_seen_at` drift | **None.** All 19 preserved |
| MP3 files re-read | **None.** All 7 kept their revision, `observed_at` and reader version `0.2.0` |
| Installation identity | Unchanged, still recording `created_by_version = 0.2.4` |

### Two defects found while building it

- **A re-read never converged.** Re-reading unchanged bytes hit the `unique_observation` constraint, reused
  the existing revision and left its stale reader version in place, so the file would have been re-read on
  every scan for ever. The same bytes at the same path are one observation by design, so a newer reading now
  refreshes that row and replaces its derived tags and artwork. [ADR-0014](../adr/0014-per-format-reader-versions.md).
- **The release smoke gate could pass against a stale scan.** It waited for "the newest run is completed",
  which a *previous* completed run satisfies before the worker has claimed the new job. On a persistent
  database every assertion after it was checking a stale catalogue — and it hid this release's entire
  fixture set on the first run of the new gate. It now waits for a run that is genuinely its own.

### Known gaps in 0.2.5

- **Performance at the owner's scale is unmeasured.** Every figure above comes from a 19-file library. The
  time to parse 1,702 FLAC and M4A files, and the cost of an incremental scan over 50,140 files, are
  unknown. Tracked with K9.
- **No DRM-protected or non-audio MP4 fixture exists.** The refusal path is covered by a unit test of the
  codec-family mapping (`drms`, `drmi`, `ac-3`, `mp4v` and an empty codec all refuse) rather than by a real
  file, because neither can be synthesised without the thing being refused.
- **FLAC `CUESHEET`, `SEEKTABLE` and `APPLICATION` blocks are recorded as present but not captured.** That
  is deliberate and disclosed in the file detail view; nothing in 0.2.5 needs their contents.
- **`bitrate_mode` is NULL for FLAC and M4A.** Neither declares one, and inferring a value would record a
  property of the codec as though it had been measured. [ADR-0015](../adr/0015-bitrate-is-not-comparable-across-codecs.md).
- **ALAC's declared bitrate is the decoded PCM rate**, not what the file stores. Recorded with
  `bitrate_source = container_header` and surfaced with a warning rather than corrected, because a
  size-derived figure would be a different measurement wearing the same name.
- Everything still open from 0.2 below remains open: `library.mount_identity`, configurable columns, and
  bulk operations.

## 1c. Release 0.2.6 — released, and re-verified independently

The owner confirms 0.2.6 complete. This section records what was checked rather than taking the earlier
note at its word, because the earlier note said the opposite: it claimed "**0.2.6 is not released**: the
version is bumped so `main` stays releasable, and tagging is the owner's call". That was true when it was
written and had gone stale.

Re-verified on 2026-12-01 by querying git and GitHub directly:

| Claim | Checked by | Result |
|---|---|---|
| The tag exists and is pushed | `git ls-remote --tags origin` | `refs/tags/v0.2.6` → `e583663e3a12`, the same commit as `main` |
| The release workflow ran and succeeded | `gh run list --workflow=release.yml` | Run 46692316279, `success`, 4 m 41 s |
| The exact images passed the smoke gate | `gh run view 46692316279 --log` | "All smoke tests passed" in the verification gates, and "Image IDs are unchanged since the smoke gate" before publication |
| The images were published | the same run's log | Both pushed after the gate, and the run's registry verification step succeeded |
| A GitHub release exists | `gh release view v0.2.6` | Published 2026-12-01, with `sbom-backend.spdx.json` and `sbom-web.spdx.json` attached |
| CI on `main` | `gh run list` | Run 46692219588, green |
| The suite still passes here | `make test` | **478 passed** against PostgreSQL 16.16 |

**Not verified, and not claimed:** GHCR package visibility. An anonymous manifest request still returns
HTTP 401, exactly as it did at 0.1.0. That is **K6**, unchanged, and it is the owner's to check.

**Not verified, and not claimed:** NAS acceptance of 0.2, 0.2.5 or 0.2.6. Those remain the owner's gates.
Nothing in this session deployed to the NAS or observed the owner's collection.

## 1d. Release 0.3 — duplicate discovery and review, implemented and awaiting acceptance

Plan: [`RELEASE_0.3_PLAN.md`](RELEASE_0.3_PLAN.md).

| # | Work item | Status |
|---|---|---|
| W1 | Reconcile the repository; 0.2.6 release evidence re-verified | ✅ Complete — §1c |
| W2 | FFmpeg and Chromaprint in the image, capability detection, licence review | ✅ Complete — [ADR-0016](../adr/0016-ffmpeg-and-chromaprint-as-separate-programs.md), closes the FFmpeg half of **K4** |
| W3 | Analysis schema, migration `0004` | ✅ Complete — eleven tables, additive, reversible |
| W4 | Encoded-payload extraction, one rule per container | ✅ Complete — [ADR-0017](../adr/0017-encoded-payload-hash-domains.md) |
| W5 | Decoded-audio hashing and acoustic fingerprints | ✅ Complete — [ADR-0017](../adr/0017-encoded-payload-hash-domains.md), [ADR-0021](../adr/0021-fingerprint-thresholds-and-coverage.md) |
| W6 | Text, filename and duration candidates with version tokens | ✅ Complete |
| W7 | The analysis engine: reservations, mount identity, incremental reuse, grouping, pairs, caps | ✅ Complete — [ADR-0018](../adr/0018-equality-groups-and-fuzzy-pairs.md), [ADR-0019](../adr/0019-one-library-operation-at-a-time.md) |
| W8 | Keeper recommendations | ✅ Complete — [ADR-0020](../adr/0020-cross-codec-quality-is-held-for-review.md) |
| W9 | Decisions, last-keeper protection, staleness, bulk review | ✅ Complete |
| W10 | Analysis and duplicate-review API | ✅ Complete |
| W11 | The review interface | ✅ Complete — driven in a browser, see below |
| W12 | Fixtures, 336 new tests, release gate extended | ✅ Complete |
| W13 | Documentation, specifications, release 0.3.0 | ✅ Complete |
| W14 | **NAS acceptance — human gate, owner only** | ⬜ **Outstanding** |

### Verified for 0.3, by execution

Everything below was run. Nothing here is an expectation.

| Property | Evidence |
|---|---|
| Suite | **822 tests pass** (478 before 0.3), including integration tests against PostgreSQL 16.16; ruff, mypy strict over 97 files, eslint, tsc and vite build all clean |
| Migration `0004` | `upgrade`, `downgrade base`, `upgrade` again, and `alembic check` reports no drift |
| The same audio with different tags hashes the same | In **all three containers**, and the pairs are not byte-identical so the test proves something. Growing an MP3's ID3v2 tag by 20 KB of artwork — which moves every audio byte — leaves the digest unchanged |
| FLAC and ALAC of one master decode identically | `781324bd…` for both. This was the open risk in the plan: ALAC's encoder delay could have made cross-container lossless equality impossible |
| A radio edit is **related**, not established | 1.000 similarity at **0.53 coverage** of the longer fingerprint, durations differing by 5.3 s. Measuring coverage against the shorter one would have called it a full-track match |
| The A~B~C chain stays three files | B relates to A and to C; A and C are not related at all; **no group contains two of the three** |
| Unrelated fixtures stay unrelated | All 55 unrelated pairs between **0.571 and 0.688**, against a 0.70 candidate floor |
| Better audio beats better tags | A 320 kbps file with no tags wins over a 128 kbps file with a full tag set and artwork |
| Cross-codec quality is held, not guessed | 256 kbps AAC against 320 kbps MP3 is incomparable; so is lossless against a 320 kbps MP3. An unresolved group is **not** then settled by the lossy file's better tags |
| Quality comparison is antisymmetric | Asserted across the whole matrix, and the recommendation does not depend on member order |
| Last-keeper protection, across overlapping groups | Marking all three copies unwanted was refused **in a browser**, naming both the byte group and the payload group it would empty |
| Decisions survive a rerun | The release gate records a decision, re-runs analysis and asserts it is unchanged |
| Incremental reuse | An unchanged library computes **nothing** and reuses everything. A full reanalysis recomputes everything |
| One operation per library | Two acquisitions: the second raises. An analysis started while a scan holds the library refuses, naming the scan |
| Mount identity | Populated at last — the dormant 0.2 column. Observed `0:45:virtiofs` on the dev stack and verified before analysing |
| **Library bytes unchanged** | Every fixture hashed before and after several full analyses — which decode every lossless file and fingerprint every readable one. Identical. Asserted again in the release gate |
| No write call exists | A test reads the payload package's own source and asserts it contains none |
| Release gate | **All 11 sections pass** against the production-topology stack, including the new section 9: real analysis, all three relations grouped, 55 candidates of which 9 related, a keeper recommended with reasoning, a refused decision set, bulk preview, and decisions surviving a rerun |

### Five defects found by running it, not by reasoning about it

Each was invisible to the tests that existed when it was written.

- **`job.progress_stage` is `varchar(64)` and the analysis progress line overflowed it.** The checkpoint
  raised `DataError` — not an `OSError`, so it escaped the handler — and failed an analysis run that had
  computed all its evidence correctly. Only PostgreSQL could show this. Progress lines are now fitted to
  the column in the queue, where no future handler can reintroduce it. This is
  [ADR-0012](../adr/0012-real-world-text-is-not-storable-text.md)'s lesson a second time: a value that fits
  in development and overflows in production.
- **`mode="full"` was not a full reanalysis.** It only retried previously failed evidence and reused
  everything that looked current — an incremental run with a different name. The brief asks for "a
  deliberate full reanalysis option", and now it is one.
- **Quality was reported incomparable inside groups whose audio is identical by construction.** Two AAC
  files with the same payload hash hold the same audio, and an AAC bitrate is a container claim that
  cannot be compared, so the group came back "unresolved" over a settled question.
- **Pairs already proven equal were re-listed as acoustic candidates**, which is the "five unrelated
  duplicate lists" the brief rules out. On the fixtures this took recorded pairs from 361 to 55.
- **The application could disagree with itself about which library it has — found by the v0.3.0 release
  gate, after the merge.** Six call sites resolved the library with `SELECT ... LIMIT 1` and no
  `ORDER BY`, which has no defined result once a second row exists. 0.3 made that reachable by writing
  `library.mount_identity` for the first time: the `UPDATE` rewrites the row, it moves in the heap, and a
  sequential scan then reaches a different one first. The gate's deployment had two library rows — one
  provisioned by `migrate`, one inserted by the workflow itself — and the scan and the analysis filled one
  while the review endpoints read the other. A deployment holding 45 catalogued files and 134 pieces of
  evidence reported an empty catalogue and no duplicate groups, every count a clean zero. **That is the
  exact failure 0.3 exists to prevent**, arrived at from the opposite direction: not stale evidence
  presented as current, but a complete analysis rendered invisible. Resolution is now a single ordered
  helper, the obsolete seed step is gone from the release workflow, and the gate asserts that every
  endpoint resolves the same library *after* the analysis run — the point at which the flip happened.

Two more came from writing the tests: structured API errors were being flattened to "Request failed.",
so a refusal naming the groups it would empty arrived with nothing to show; and the deterministic
tie-breaker was unreachable, because the location rank included the full path and a library's paths are
unique.

### Known gaps in 0.3

- **No 50,000-row scale test exists.** The plan called for one. What exists is the architectural
  guarantee — grouping is one `GROUP BY` per relation, candidate generation is blocked and capped, and a
  cap that fires is reported as incomplete coverage — plus measurements on a 50-file fixture library.
  **This is the largest gap in 0.3's verification, and it is why no throughput figure is published.**
  Tracked with K9.
- **Thresholds are tuned on synthetic fixtures.** They are a harder case than real music, and they are
  not real music. All three are configuration for that reason.
- **The backend image grew from 230 MB to 679 MB**, measured by building both. About 190 MB is LLVM,
  Mesa and Z3, pulled in through FFmpeg's dependency on a GPU filtering stack this project never uses.
  Purging them was tried and rejected — `libflite1` is a hard dependency of the ffmpeg binary and a
  hand-broken package state is a trap for 0.6. The apt layer is stable across releases, so subsequent
  pulls are about 124 MB. [ADR-0016](../adr/0016-ffmpeg-and-chromaprint-as-separate-programs.md).
- **There are still no frontend unit tests**, and 0.3 roughly doubled the frontend. The interface was
  driven in a browser once; that is not the same as being guarded.
- **Concurrency above 1 is untested**, and restart recovery mid-analysis is tested in parts rather than
  end to end. Both in `TEST_DEBT.md`.
- Everything still open from 0.2 and 0.2.5 remains open except `library.mount_identity`, which 0.3
  closed: configurable columns and bulk *operations* (as opposed to bulk review) are still unbuilt.

## 2. Release 0.1 — complete

| # | Work item | Status |
|---|---|---|
| W1 | Repository foundation and version control | ✅ Complete |
| W2 | Backend skeleton, configuration and logging | ✅ Complete |
| W3 | Database models, migrations, persistence | ✅ Complete |
| W4 | Durable job queue, worker and heartbeat | ✅ Complete |
| W5 | API: health, readiness, system status, job control | ✅ Complete |
| W6 | Frontend: Coming Soon page with genuine system status | ✅ Complete |
| W7 | Containers and local development stack | ✅ Complete |
| W8 | Production Compose and Portainer contract | ✅ Complete |
| W9 | CI workflow | ✅ Complete |
| W10 | Release workflow and `make verify` | ✅ Complete |
| W11 | Documentation | ✅ Complete (2026-12-01) |
| W12 | Safety and security tests | ✅ Complete — see §6 |
| W13 | **NAS acceptance — human gate** | ✅ **Confirmed by the owner, 2026-12-01** |

---

## 3. What exists

```
backend/trackledger/
  config.py          environment config, DSN assembly, fail-fast validation
  logging.py         structured UTC logging; stdlib loggers routed through it
  redaction.py       two-layer secret redaction
  cli.py             config-check | migrate | worker | api
  migrate.py         wait-for-database, apply, report status
  persistence/       models, engine, schema introspection, deployment marker
  jobs/              queue (lease fencing), worker, handlers, filesystem probes
  api/               FastAPI app, status assembly, request dependencies
  migrations/        Alembic env + revision 0001 (inside the package)
frontend/src/        React 19, Mantine 9, TanStack Query status page
docker-compose.yml   production stack (GHCR images, Portainer Git deployment)
compose.dev.yaml     local stack (builds from source, synthetic fixtures)
scripts/smoke-test.sh  the release gate
```

**Schema:** four tables — `deployment_marker`, `worker_heartbeat`, `job`, `job_event`. One migration, `0001`.

---

## 4. Things to know before changing this code

Each of these cost real debugging time. They are not stylistic preferences.

1. **API dependencies must stay in `api/deps.py` at module level.** The package uses
   `from __future__ import annotations`, so FastAPI resolves annotations against the *module* namespace. A
   dependency alias defined inside a function is invisible, and FastAPI silently degrades the parameter to a
   query parameter. Every `POST /system/jobs/synthetic` failed with "query.session: Field required".
2. **`_fenced_update` takes an explicit mapping, not keyword arguments.** A caller clearing `lease_token`
   collided with the function's own parameter of that name, so the fence applied against the wrong token.
   Do not revert that signature.
3. **An empty environment variable means absent** (`_empty_to_none` in `config.py`). Compose turns
   `${DATABASE_URL:-}` into `""`, which was parsed as a DSN and broke startup with "Could not parse
   SQLAlchemy URL".
4. **The venv is built at `/app` in the builder stage**, the same path as the runtime stage. Console scripts
   bake an absolute shebang, so building at `/build` and copying leaves every entry point broken. It is also
   installed `--no-editable`, or the entry point raises `ModuleNotFoundError`.
5. **PostgreSQL needs five capabilities** (`CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `SETGID`, `SETUID`) to drop
   from root to its own user. `cap_drop: ALL` alone restart-loops it.
6. **Workers must not inherit the image's HEALTHCHECK.** It probes the API's HTTP endpoint; a worker serves
   no HTTP and sits permanently "unhealthy", masking real problems.
7. **`PUID`/`PGID` apply to the four backend services only** — not `db`, not `web`. See
   [ADR-0008](../adr/0008-configurable-container-uid-gid.md).
8. **`/health` must never touch a dependency.** It is the container health check; failing it during a
   database outage turns a recoverable outage into a restart loop.
9. **Migrations import only SQLAlchemy, never `trackledger`.** A migration is history and must survive
   refactors. A test asserts this.
10. **The music probe never writes.** It reads kernel mount flags. A probe that writes to prove it cannot
    write succeeds precisely when the mount is misconfigured.
11. **A gate that skips when its precondition is absent tests nothing.** The smoke gate skipped the
    catalogue section when no library was configured, which is exactly the state a fresh deployment is in —
    so 0.2.0 and 0.2.1 both shipped unable to scan anything. Absent preconditions that *should* have been
    created by the deployment are failures, not skips. See
    [ADR-0011](../adr/0011-library-provisioned-from-configuration.md).
12. **Real tag text is not storable text, and one bad file must not cost the scan.** A `PRIV` frame with
    a UTF-16 payload gives mutagen a frame *key* containing NUL, which PostgreSQL refuses; a sixty-value
    genre overruns `varchar(256)`. Both raise `DataError`, which is not `OSError`, so before 0.2.3 they
    escaped the per-file handler and discarded the uncommitted batch. Every file is now written inside its
    own savepoint. See [ADR-0012](../adr/0012-real-world-text-is-not-storable-text.md).
13. **`coverage_complete` must mean the whole tree was examined.** It previously recorded how far the
    traversal got before an exception, so a scan that died partway still claimed complete coverage — and
    marking files missing is gated on that flag.
14. **A recorded error that no endpoint returns does not exist.** `job.error` and `scan_run.error` were
    both written from 0.2 and returned by neither endpoint until 0.2.3, so a failure showed as a red badge
    and nothing else. When adding a column that explains a failure, add it to the response in the same
    change.
15. **Nothing creates application state lazily on first use.** The `library` row and the deployment marker
    are both written by `trackledger migrate`, the one container that runs exactly once per deployment and
    the only one holding the owner role. The API role cannot write catalogue data, deliberately.

16. **A count must say what it counts.** The Overview reported 14,198 files "missing album"; 6,676 of them
    were artwork, playlists and project files that cannot have one. The predicates were written against
    outer-joined rows, where an absent tags row reads as NULL and so matches every `IS NULL` test. Three of
    the seven filters were unaffected only by accident, which is why the rule is now explicit and enforced
    by the gate rather than left to the shape of each expression. See
    [ADR-0013](../adr/0013-issue-counts-are-about-audio.md).

17. **A capability nothing exposes is a capability you do not have.** Job cancellation was implemented,
    tested and honoured by the worker at safe boundaries from 0.2.0 — with no endpoint and no button. The
    API's own error message told the owner to "wait for it to finish, or cancel it", advice they could not
    act on. The requirement was ticked because the mechanism existed; what was never checked was whether
    anyone could reach it.

18. **The heartbeat was only written between jobs.** A multi-hour scan left it untouched throughout, so
    Settings reported "No live worker in: analysis" while the worker was demonstrably working. The *lease*
    was renewed at every checkpoint, so nothing was at risk — but a liveness indicator that goes red during
    normal operation teaches you to ignore it, which is worse than not having one.

---

## 5. Architectural decisions

| ADR | Decision | Deviation? |
|---|---|---|
| [0001](../adr/0001-toolchain-and-runtime-versions.md) | Python 3.13, Node 24 LTS, TypeScript 6.0.3, PostgreSQL 16 | No |
| [0002](../adr/0002-apache-2-licence.md) | Apache-2.0 licence | No |
| [0003](../adr/0003-database-credential-contract.md) | Discrete `DB_*` canonical, `DATABASE_URL` an override | **Yes** — owner approved |
| [0004](../adr/0004-single-database-role-in-0-1.md) | Single application database role in 0.1 | **Yes** — owner approved |
| [0005](../adr/0005-read-only-mount-verification.md) | Read-only mount verified via kernel flags, never by writing | No |
| [0006](../adr/0006-synchronous-database-access.md) | Synchronous SQLAlchemy throughout | No |
| [0007](../adr/0007-library-access-mode-detection.md) | Library access is a detected mode, not a fixed assumption | No |
| [0008](../adr/0008-configurable-container-uid-gid.md) | Configurable container UID/GID (`PUID`/`PGID`) | No |
| [0009](../adr/0009-no-ffmpeg-in-release-0-2.md) | No FFmpeg in release 0.2 | **Yes** — owner approved |
| [0010](../adr/0010-technical-properties-on-the-revision.md) | Technical properties on the revision, not a separate analysis table | Minor — see the ADR |
| [0011](../adr/0011-library-provisioned-from-configuration.md) | The library is provisioned from configuration by the migration task | No |
| [0012](../adr/0012-real-world-text-is-not-storable-text.md) | Real-world tag text is cleaned and fitted; each file is isolated in a savepoint | No |
| [0013](../adr/0013-issue-counts-are-about-audio.md) | Issue counts are about audio; files that are not audio get their own tile and filter | No |

### Owner decisions

| Decision | Outcome | Date |
|---|---|---|
| Licence | Apache-2.0 | 2026-11-30 |
| GHCR package visibility | Public intended — **see §8 K6, not confirmed** | 2026-11-30 |
| Database credential contract | Discrete variables canonical | 2026-11-30 |
| Database roles | Single role in 0.1 | 2026-11-30 |
| Library access mode | Read-only permanently supported; not a fixed assumption | 2026-11-30 |
| Testing approach | Prioritise a working stack; log gaps in `TEST_DEBT.md` | 2026-11-30 |

---

## 6. Verified results

Executed results only. Local verification is on macOS/arm64; the NAS is x86-64.

### Scan performance on the owner's library — measured 2026-12-01

**The first real measurement.** Reported by the owner from the NAS, on the actual collection of 50,100
files, running release 0.2.x with MP3-only parsing. This is what K9 asked for, and it is now partly
answered.

| Scan | Files | Duration | Rate | Per file |
|---|---|---|---|---|
| Full verification — hash and parse every MP3 | 50,100 seen; 43,462 MP3s read | **1 h 35 m** | 8.8 files/s | **131 ms per MP3** |
| Incremental, nothing changed | 50,100 seen; 43,462 unchanged | **31 m 08 s** | 26.8 files/s | **37 ms per file** |

**The second row is the finding.** An incremental scan that reads no audio at all still costs 31 minutes —
a third of a full scan — because the work is per-file database and traversal overhead, not I/O on the
music. That is the floor for every incremental scan, and it does not shrink as the library settles.

The scan counters in the first row are also the gap ADR-0013 and 0.2.5 describe from the other end:
43,424 added + 38 unchanged = 43,462, against 50,100 seen. The missing 6,638 are the unsupported and
ancillary files, which incremented nothing. 0.2.5's `files_unsupported` is what closes that.

**UI responsiveness, owner-reported:** the catalogue page shows a spinner for roughly half a second on the
50,100-row catalogue, with the stack otherwise responsive during and after scanning. The PRD's target is
under 1 s at p95 for paginated catalogue queries; this is consistent with meeting it, though it is an
impression rather than an instrumented measurement.

**Not measured:** the 0.2.5 promotion scan. Deriving it from the 131 ms/MP3 rate gives 31 minutes of
baseline plus 4–19 minutes for the 1,702 FLAC and M4A files depending on their size — **roughly 35 to 50
minutes, estimated, not observed.** A result far outside that range would mean the lossless readers cost
more than hashing alone explains.

### Release 0.1.0 — NAS acceptance

**Confirmed by the owner, 2026-12-01.** Deployed to a Synology DS1621+ through Portainer CE 2.45.3 LTS
using the Git repository stack mechanism and published GHCR images. All system status indicators green.
Running with `PUID=1029`, `PGID=100`.

Issues found and fixed during that deployment: assets directory ownership in CI and in the release gate;
`workflow_call` needed on the CI workflow; configurable `PUID`/`PGID` for Synology ACL compatibility. A
separate NAS DNS problem was unrelated to TrackLedger.

### Automated

| Suite | Result | Date |
|---|---|---|
| `ruff check` / `ruff format --check` | Clean | 2026-12-01 |
| `mypy` strict (37 source files) | Clean | 2026-12-01 |
| `pytest` | **266 passed**, including integration tests against PostgreSQL 16.16 | 2026-12-01 |
| Frontend `eslint` / `tsc` / `vite build` | Clean | 2026-12-01 |
| `docker compose config` (both files) | Valid | 2026-12-01 |
| CI on `main` | Green | 2026-12-01 |
| Release workflow for `v0.1.0` | Succeeded; images built, smoke-tested, IDs confirmed unchanged, pushed | 2026-12-01 |

### Stack behaviour, verified by running it

| Check | Result |
|---|---|
| Full containerised stack | All six services healthy; `migrate` exits 0 and gates the rest |
| System status through the web proxy | `OVERALL: OK`, every check green |
| Music mount | `access_mode = read_only`, `mount_options = ro,nosuid,nodev,relatime` from the kernel |
| Music writes from `api` and `analysis` | Blocked, errno 30 (EROFS) |
| `metadata` worker | Has no music mount at all |
| Fixture bytes | Unchanged after a full stack run |
| Non-root | `api`/`analysis`/`metadata` uid 10001 (or `PUID`), `web` uid 101 |
| Synthetic job | `queued` to `running` to `succeeded`, with real checkpointed progress |
| **Persistence** | Installation identity and job history survived `compose down` and full recreation |
| Non-default port | `WEB_PORT=9443` and `8099` served with no rebuild |
| Credential leak check | `devpass` absent from all logs; status response redacts the DSN |

### Safety gate failure path — verified 2026-12-01

The most important verification in this list, because a gate that has only ever passed proves nothing.

The music fixture was deliberately mounted `:rw` and the stack started. Result:

- Status page: `OVERALL: FAILED`, `music_mount: failed` — *"Music directory is mounted READ-WRITE. Release
  0.1 requires a read-only mount; change the volume to ':ro' and redeploy."*
- `scripts/smoke-test.sh` exited **1**.

**Publication would have been blocked.** The mount was restored and the stack re-verified green (exit 0)
immediately afterwards.

---

## 7. Release 0.1 acceptance criteria — all met

| Criterion | Status |
|---|---|
| Local repository connected to the GitHub repository | Met |
| Codebase appropriately structured and documented | Met |
| All required automated tests pass | Met — 266 tests |
| Local development stack operates successfully | Met |
| CI runs successfully in GitHub Actions | Met |
| Versioned release workflow succeeds | Met — `v0.1.0` |
| Production images available in GHCR | Met — `X.Y.Z`, `X.Y`, `X`, `sha-` tags |
| Production stack deploys via Portainer Git deployment | Met — on the owner's DS1621+ |
| Frontend reports genuine system connectivity | Met |
| Backend, database and workers communicate successfully | Met |
| Synthetic background job completes successfully | Met |
| Database migrations execute correctly | Met |
| Persistent data survives container replacement and stack recreation | Met |
| Non-default host ports and storage paths work | Met |
| Music directory remains strictly read-only | Met — verified in both directions |
| No release 0.2 or later functionality implemented | Met — asserted by test |
| **Owner has deployed and validated on the actual NAS** | **Met — confirmed 2026-12-01** |

---

## 8. Known issues and open questions

| # | Issue | Status |
|---|---|---|
| K1 | Compose feature support behind Portainer on DSM | **Resolved.** `service_completed_successfully` and `create_host_path: false` both work on Portainer CE 2.45.3 |
| K2 | amd64 images cannot be natively verified on the arm64 development machine | Accepted. CI builds and smoke-tests on amd64 runners |
| ~~K3~~ | ~~Audio dependencies untested on Python 3.13~~ | **Resolved for 0.2**: mutagen 1.48.1 and pillow 13.0.0 verified in production use. Essentia (0.6) remains untested under K4 |
| K9 | ~~**Performance is unmeasured**~~ → **narrowed 2026-12-01, widened again by 0.3.** 0.2's throughput is now measured on the owner's 50,100-file library: 131 ms per MP3 on a full scan, 37 ms per file on an incremental that finds nothing (§6). What remains unmeasured is the 0.2.5 promotion scan, and whether the 31-minute incremental floor is acceptable as the library grows | Partly open. Promotion cost measured at 0.2.5 NAS acceptance. **0.3 adds a second unmeasured thing: analysis throughput.** No 50,000-row scale test exists, and no figure is published. The first real measurement comes from NAS acceptance |
| K4 | ~~Essentia (AGPL-3.0) and FFmpeg build licensing vs Apache-2.0~~ → **narrowed 2026-12-02.** The FFmpeg and Chromaprint half is **resolved**: both are in the 0.3 image as unmodified Debian packages, invoked as separate programs and optional at runtime, with versions, terms and source location recorded in [ADR-0016](../adr/0016-ffmpeg-and-chromaprint-as-separate-programs.md) and `NOTICE`. Debian's ffmpeg is effectively GPL-3.0-or-later; Chromaprint is Expat. **Essentia remains unassessed** and is not a dependency | Partly open. Essentia assessed before 0.6, if it is wanted at all |
| K10 | **No DRM-protected or video MP4 fixture.** The refusal path is covered by a unit test of the codec-family mapping, not by a real file | Open, accepted. Neither can be synthesised without the thing being refused |
| K5 | Owner's host paths, bind address and port | Resolved at deployment |
| K6 | **GHCR package visibility not confirmed.** An anonymous manifest request returns 404, which is what GHCR returns for a private package. The NAS pull succeeded, so either the packages are public and the probe is misleading, or Portainer holds registry credentials | **Open — needs the owner to check** `github.com/users/martynjsimpson/packages`. If private, either make them public or document registry authentication |
| K7 | `make verify` fails rather than skips when the test database URL is set but unreachable | Open, P1 in `TEST_DEBT.md` |
| ~~K8~~ | ~~Per-service least-privilege database roles~~ | **Resolved in 0.2** |

---

## 9. Outstanding technical debt

| # | Debt | Due | Source |
|---|---|---|---|
| ~~D1~~ | ~~Per-service database roles~~ | **Resolved in 0.2 (V1)** — three roles, enforced by PostgreSQL | [ADR-0004](../adr/0004-single-database-role-in-0-1.md) |
| D2 | TypeScript pinned to 6.0.3 pending `typescript-eslint` support for 7 | When upstream ships | [ADR-0001](../adr/0001-toolchain-and-runtime-versions.md) |
| D3 | Docker secrets instead of environment variables for the database password | Unscheduled | [ADR-0003](../adr/0003-database-credential-contract.md) |
| D4 | `linux/arm64` image publication | Post-0.1 | Specification §3.1 |
| ~~D5~~ | ~~`TECHNICAL_ARCHITECTURE.md` §3.2 documents `DATABASE_URL` as required~~ | **Resolved 2026-12-01** — specification v0.3 now describes it as an optional override citing ADR-0003 | [ADR-0003](../adr/0003-database-credential-contract.md) |
| D6 | Test debt, now prioritised | Ongoing | [`TEST_DEBT.md`](../TEST_DEBT.md) |

---

## 10. Release history

| Version | Date | Notes |
|---|---|---|
| 0.3.1 | 2026-12-02 | **Prepared, awaiting owner release and NAS acceptance.** Everything 0.3.0 contains, plus the defect 0.3.0's own release gate caught: the application resolved its library with an unordered `SELECT ... LIMIT 1`, so with more than one library row different endpoints could report on different libraries, and a fully analysed catalogue presented itself as empty. Resolution is now one ordered helper used by every call site, covered by a regression test verified to fail against the previous query. The release workflow no longer inserts a library by hand — `migrate` has provisioned it since 0.2.2 — and the gate asserts that every endpoint agrees on the library after an analysis run, which is when the mount-identity write moves the row. Re-run on a genuinely fresh database in both shapes, one library and two: 72 assertions, exit 0 |
| 0.3.0 | 2026-12-02 | *Tagged but not published* — see 0.3.1. The gate refused to publish: with two library rows the duplicate review reported zero groups over 45 analysed files, so nothing reached GHCR. Duplicate discovery and review. Five kinds of evidence — byte, encoded-payload per container and codec, decoded PCM for lossless codecs, Chromaprint, and text with duration — each recording its algorithm, version, configuration and limitations, and presented as **one** review rather than five lists. Equality is grouped and similarity is paired, so a group of 500 identical files is 501 rows and a pair that resembles two others never becomes a group of three. Group identity is derived from the relation, domain and hash, so decisions survive regrouping. Keeper ranking admits when quality is not comparable rather than guessing, and an equality group skips the quality step entirely because its audio is identical by construction. Last-keeper protection checks every group an affected file belongs to, not only the one on screen. Scans and analysis now share one exclusive library reservation, and `library.mount_identity` — dormant since 0.2 — is populated and verified. FFmpeg and Chromaprint arrive as separate programs, optional at runtime, with the licence position recorded. Five defects were found by running the engine and the gate rather than by reasoning about it; see §1d |
| 0.2.6 | 2026-12-01 | **Released.** The Jobs page's live progress line reported a promotion scan as "0 new", because it listed added and unchanged only — complete when it was written, and no longer complete once 0.2.5 added promotion. The one screen showing live progress was hiding the number the upgrade is about. Also records the first measured scan performance on the owner's library (§6): 131 ms per MP3 on a full scan, 37 ms per file on an incremental that finds nothing. Release evidence re-verified in §1c |
| 0.2.5 | 2026-12-01 | **Released.** Native FLAC and M4A. Three formats are read through their own metadata vocabularies — ID3 frames, Vorbis comments, MP4 atoms — with container and codec recorded separately, so AAC and ALAC are distinguished although both are `.m4a`. Three Mutagen behaviours found by probing changed the design: an ALAC file's declared bitrate is the *decoded* PCM rate (1,411,200 bps for a file storing ~139 kbps), AAC's reported bit depth is meaningless, and FLAC picture dimensions of 0 mean undeclared. So every bitrate carries its source, the below-192-kbps filter is scoped to MP3, bit depth is lossless-only, and there is no cross-codec quality figure. Reader versions are per format, so the owner's 43,502 MP3 observations stay valid and no MP3 is re-read on upgrade; migration `0003` backfills their new columns in SQL. Previously unsupported FLAC and M4A entries are promoted by the next incremental scan — verified on a real upgrade from v0.2.4 with zero id or history drift. Also fixes a re-read that never converged, and a smoke gate that could pass against a stale scan run |
| 0.2.4 | 2026-12-01 | **Released.** 0.2 closeout. Issue counts restricted to audio (ADR-0013); scan cancellation, artist/album browsing and format/bitrate distribution shipped |
| 0.2.3 | 2026-12-01 | **Released.** First real-library fixes. A `PRIV` frame carrying a UTF-16 payload produces a mutagen frame key containing NUL, which PostgreSQL refuses; that `DataError` escaped the scanner's per-file handler and stopped the owner's 20,000-file scan at 50 catalogued files, discarding the uncommitted batch. Tag text is now cleaned and fitted to its column, every file is written inside its own savepoint, a failed scan no longer claims complete coverage, and job and scan failures are returned by the API and shown in the interface |
| 0.2.2 | 2026-12-01 | **Released.** Library provisioning fix. 0.2.0 and 0.2.1 contained no code path that created the `library` row, so a fresh deployment came up with nothing to scan and no way to create it — there is no setup UI. `trackledger migrate` now provisions it from configuration and reconciles it on every later run. The smoke gate's "no library configured" **skip**, which is why this shipped twice, is now a hard failure |
| 0.1.0 | 2026-12-01 | Foundation release. Deployed and accepted on the owner's DS1621+ |
| 0.2.1 | 2026-12-01 | Release-pipeline fix: the persistence gate still called the status endpoint without authenticating, which 0.2 requires. The gate caught it and refused to publish, so v0.2.0 was tagged but never released |
| 0.2.0 | 2026-12-01 | *Tagged but not published* — see 0.2.1. Catalogue release. Database role separation, single-owner authentication, read-only scanning, tags, technical properties, artwork and thumbnails, issue-driven Overview, searchable catalogue, dark-only UI |
| 0.1.1 | 2026-12-01 | **Released.** Deployment fixes formalised (`PUID`/`PGID`), documentation completed, safety gate failure path verified, test debt triaged. No functional change to the application |

## 11. Specifications

Updated during release 0.2.5 to **PRD v0.8** and **technical architecture v0.4**, extending the supported
format scope from MP3 alone to MP3, FLAC and M4A. The changes are additive: no earlier agreed requirement
was dropped, and where previous wording was MP3-specific it was separated into genuinely format-independent
requirements and MP3-only ones. In particular §4 of the architecture now states that the catalogue data
model is format-neutral and that everything format-specific lives behind a per-format reader, CAT-04 now
requires container and codec to be recorded separately with the provenance of each bitrate, ART-01 covers
all three formats' artwork structures, DUP-01 requires payload hashing to be codec-specific and versioned,
DUP-05 no longer describes keeper ranking as a bitrate comparison, and §9 requires native writers with
declared capabilities and per-format readback before any write.

### Earlier: PRD v0.7 and architecture v0.3

Updated by the owner on 2026-12-01 to **PRD v0.7** and **technical architecture v0.3**, refining the 0.2
catalogue decisions. The owner confirmed nothing in the update affects 0.1.x, and review bears that out: the
new text cites ADR-0003 and ADR-0004 by name and states that no 0.1 scope change is intended.

Changes that matter for 0.2 planning:

- **Quarantine lives inside the library root** (default `_quarantine`), not in a separate vault, and must be
  excluded during traversal rather than filtered after indexing (CAT-11, a 0.2 requirement).
- **Permanent deletion of music files is prohibited outright**, manual or automatic. No purge, no expiry, no
  bypass.
- **Scans are explicitly owner-initiated.** No scan on deployment.
- **Issue-driven, bulk-first** (principle 10): the Overview becomes the default post-scan landing page, with
  actionable counts that open filtered workspaces, and selection must span all matching records rather than
  the visible page.
- **Portability by design** (principle 11): musical metadata belongs in interoperable ID3 tags. The database
  holds evidence and operational state, never indispensable musical information. No proprietary tags.
- **Dark-only UI for 0.2.** Our 0.1 shell has a light/dark toggle, so this is a deliberate change, not drift.
- **Per-service database roles are required in 0.2** (closes D1/K8).
- **Single-owner authentication** from deployment-configured credentials, with no account setup UI.
