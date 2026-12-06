# Test debt

Tests that are **not** written, recorded deliberately so they can be picked up later.

**Why this file exists.** From 2026-11-30 the owner's direction is to prioritise a working stack over test
coverage. Gaps are logged here as one-liners rather than closed as they appear, so the omissions stay visible
instead of becoming absences nobody remembers.

**Triaged 2026-12-01**, after release 0.1.0 was deployed and verified on the NAS. Entries are now ranked, so
the next person knows what is worth doing rather than facing an undifferentiated list.

| Priority | Meaning |
|---|---|
| **P0** | Safety. Failure damages the music library. Mandatory before any release that touches files |
| **P1** | Would have caught a bug that actually occurred, or guards a correctness property whose failure is silent |
| **P2** | Ordinary coverage. Worth having, nothing is burning |

**How to use it.** When you write one of these, delete the line. When you knowingly skip a test, add one.
Keep entries to a single line.

**Do not** treat this as a backlog to clear before 0.2. The P1 concurrency tests are worth real effort; most
of the P2 list is better served by the smoke gate, which exercises the whole stack rather than its parts.

---

## P0 — Safety. Verified for 0.1; must stay verified

Release 0.1 is accepted, so these are no longer "before acceptance" items — they are properties that must
not regress. All are now covered by automation that runs on every CI run and every release.

- [x] ~~W12: writes to the synthetic music fixture mount fail with `EROFS`, and fixture bytes are unchanged
      before and after a full stack run.~~ **Done** — `scripts/smoke-test.sh` §4 and §7, run by CI and by the
      release gate, which additionally probes `api` and `analysis` directly for `EROFS`.
- [x] ~~W12: no service in `docker-compose.yml` mounts the music library writable.~~ **Done** —
      `backend/tests/test_compose_safety.py`.
- [x] ~~W12: no `execution` worker service exists in the production Compose file.~~ **Done** — same file.
- [x] ~~The database password appears in no API response, log line, or status payload.~~ **Done** —
      `scripts/smoke-test.sh` §8, plus unit tests in `test_redaction.py` and `test_logging.py`.
- [x] ~~Containers run as non-root with capabilities dropped.~~ **Done 2026-12-01** — six assertions in
      `test_compose_safety.py` cover capabilities, privilege escalation, read-only root filesystem, the
      Docker socket and privileged mode.
- [x] ~~Quarantine containment.~~ **Done** — `test_traversal.py`, plus the smoke gate asserts it against a
      real tagged MP3 deliberately placed in `fixtures/music/_quarantine`.
- [ ] **P0** No API endpoint mutates the filesystem. Asserted by inspection only. There is no such endpoint,
      but nothing fails if one is added. Worth a route-enumeration test like the auth one.
- [x] ~~The release smoke gate fails, and publication is prevented, when a check fails.~~ **Verified
      2026-12-01** by deliberately mounting the music fixture read-write: the status page reported
      `OVERALL: FAILED` with `music_mount: failed`, and `scripts/smoke-test.sh` exited 1. Publication would
      have been blocked. Restored and re-verified green immediately afterwards.

---

## P2 — W2 configuration, logging, CLI

- [ ] `logging.py`: the `console` renderer's colour selection when attached to a TTY (lines 68, 76).
- [ ] `logging.py`: redaction depth limit actually caps recursion on a deeply nested structure.
- [ ] `config.py`: `settings_as_json` output shape is asserted only indirectly, through the CLI.
- [ ] `cli.py`: `__main__` entry path (line 181) is not exercised.

## P2 — W3 database, migrations, persistence

- [ ] `migrations/env.py`: offline mode (`--sql`) is never exercised; the documented upgrade procedure
      recommends reviewing generated SQL, so this path is user-facing.
- [ ] `migrations/env.py`: the fallback that configures logging when application settings are absent.
- [ ] `engine.py`: `session_scope` commit and rollback paths (tested indirectly via plain `Session` instead).
- [ ] `engine.py`: `dispose_engine` and the `get_engine` / `get_sessionmaker` caches.
- [ ] `engine.py`: `pool_pre_ping` genuinely recovers a connection the server closed while idle.
- [ ] `schema.py`: `expected_head` raising on a branched history — the branch-detection code is unexercised
      because no branched history exists to test against.
- [ ] `base.py`: `pk_uuid_column` helper is unused and untested; delete it if it stays unused.
- [ ] Concurrency: two migration containers racing to apply the same migration.

## P1 — W4 job queue concurrency

**The most valuable group in this file.** The queue's correctness claims are concurrency claims, and
concurrency bugs do not show up in single-threaded tests. Lease fencing in particular fails *silently*: a
stale worker committing a result corrupts job history rather than raising an error. The single-threaded
fencing tests that exist prove the mechanism; these prove it under contention.

- [ ] **Two concurrent workers never claim the same job** (`FOR UPDATE SKIP LOCKED` under real contention).
- [ ] **A completion presented with a stale lease token is rejected** — `TECHNICAL_ARCHITECTURE.md` §5
      requires that "stale workers cannot commit results".
- [ ] **A killed worker's job is retried after lease expiry and completes** on another worker.
- [ ] A worker whose lease expired mid-run cannot overwrite the retry that replaced it.
- [ ] Lease renewal keeps a long-running job from being reaped.
- [ ] `reap_expired_leases` marks a job failed rather than retrying once `max_attempts` is reached.
- [ ] Retry backoff grows and includes jitter; `not_before` is respected by the claim query.
- [ ] Cancellation takes effect at a safe item boundary, not mid-step.
- [ ] Cancelling a `queued` job transitions straight to `cancelled` without a worker involved.
- [ ] `enqueue` with a duplicate idempotency key returns the existing job rather than raising.
- [ ] The claim query actually uses `ix_job_claimable` (`EXPLAIN` assertion).
- [ ] Priority ordering: a higher-priority job is claimed before an older lower-priority one.
- [ ] Heartbeat pruning removes stale rows without removing live ones.
- [ ] Graceful shutdown on `SIGTERM` finishes the current item and removes the heartbeat row.
- [ ] The assets write probe reports failure (rather than raising) on a read-only or absent mount.
- [ ] `job_event` history is complete and correctly ordered across a full retry cycle.

## Resolved: `make verify` without the dev database (WORK-024)

The integration skip guard (`test_database_url`, in `backend/tests/conftest.py`) now probes reachability
instead of testing whether `TRACKLEDGER_TEST_DATABASE_URL` is set, so `make verify` skips integration tests
cleanly when no database is running. Nothing listening on the target is a skip; something listening that
refuses us (wrong password, missing database) is a failure; and `TRACKLEDGER_REQUIRE_TEST_DATABASE=1` (for
CI) turns even "nothing listening" into a failure. Logic and rationale: `backend/tests/database_probe.py`;
tests: `backend/tests/test_database_probe.py`.

Residual gaps, deliberately left:

- [ ] **P2** A wrong *host or port* with the require flag unset skips rather than fails, because it is
      indistinguishable from "no database here". CI closes this with the require flag; a developer sees the
      skip message naming the target.
- [ ] **P2** A URL with no host or a Unix socket path cannot be classified as absent, so an unavailable one
      fails rather than skips.

## WORK-027 — full-length fingerprints (ADR-0025)

- [ ] **P1 (root cause, now closed for fingerprints only)** No audio fixture produced a full-length
      fingerprint before WORK-027: every one under `fixtures/music/` is a tone of at most 14 seconds, and
      `Various/shared-artwork.flac` is rejected by `fpcalc` as an empty fingerprint. That is why a defect
      affecting every real track over about half a minute reached the owner's NAS with CI green.
      `fixtures/long-audio/` now covers fingerprints. **The class is not closed:** nothing is analysed at
      real scale (tens of thousands of files, real tag and path variety, 3 to 10 minute tracks), and the
      next size- or scale-dependent defect will also be invisible to CI.
- [ ] **P1** The memory criterion is asserted by capturing SQL and checking the existing-evidence loader
      does not select `file_evidence.value`. Not measured: peak memory is not asserted to be independent
      of value size, and the 45,000-file case (the ~450 MB figure) has never been run. Chosen because
      a memory measurement is flaky and only fails at sizes the fixtures cannot reach. The test is
      coupled to the loader's name, `_existing_evidence`.
- [ ] **P1** The fingerprint stage's bounded cache (`_fingerprint()`) is not tested for boundedness under
      a library larger than the cache.
- [ ] **P2** The migration's behaviour on a database already holding fingerprint rows (downgrade refusing,
      by design) is not exercised by an integration test here; only the empty-schema round trip is.
- [ ] **P2** Fingerprint-pair score is pinned to a golden value measured on a LAME build. A different
      LAME on regeneration changes the fixture bytes and requires re-measuring it.
- [ ] **P2** The old-schema tests migrate to revision `0004` by literal. If 0004 is ever squashed they
      need a new "schema that shipped the defect" anchor.

## P1/P2 — W5 API

**No automated tests were written for W5 at all.** Per the owner's direction of 2026-11-30, the API was
verified by running the real stack and exercising every endpoint by hand; those results are recorded in
`archive/PROGRESS.md` §9. Everything below is therefore outstanding.

- [ ] Every status probe's degraded and failing paths (only the all-healthy path was exercised).
- [ ] `/ready` returns 503 while migrations are pending — **verified only for the ready case**.
- [ ] `/ready` returns 503 when the database is unreachable.
- [ ] `/system/status` degrades rather than returning 500 when the database is down — the code path exists
      and is written for it, but it has not been exercised.
- [ ] Music mount probe reports `read_only` and `read_write` correctly. Only `unknown` was observed
      locally, because macOS has no `/proc/self/mountinfo`; `read_only` was verified separately in a
      container during the ADR-0005 experiment but not through the status endpoint.
- [ ] `assets_storage` reports `unknown` when no worker has reported a probe yet, and `failed` when a
      worker reports the mount unwritable.
- [ ] `workers` check reports `failed` when a pool has no live worker, and distinguishes stale from absent.
- [ ] Overall state aggregation: `failed` dominating `degraded` dominating `unknown`.
- [ ] Correlation ID is propagated from a supplied `x-correlation-id` header.
- [ ] The unhandled-exception handler returns a generic body and leaks no exception text.
- [ ] `GET /jobs` pagination bound (`limit` clamped to 100).
- [ ] No endpoint mutates the filesystem — asserted by inspection only, not by test.

### Bug this cost us

A latent bug reached the smoke test because there were no tests: the session dependency was defined inside
`_install_routes`, and since the module uses `from __future__ import annotations`, FastAPI could not resolve
the alias at module scope and silently treated `session` as a *query parameter*. Every `POST
/system/jobs/synthetic` failed with "query.session: Field required". Dependencies now live in
`api/deps.py` at module level, with a comment saying why. A single request-level test would have caught
this immediately.

## P2 — W6 frontend

**No automated tests were written.** Verified by running the real stack and driving the page in a browser;
results in `archive/PROGRESS.md` §9. `tsc --noEmit`, `eslint` and `vite build` all pass, so type and lint errors are
caught, but no behaviour is asserted.

- [ ] Status rendering for each of ok / degraded / failed / unknown — only `ok` and `unknown` were observed.
- [ ] The "cannot reach the API" alert path (API down while the page is served).
- [ ] Version-mismatch warning between web and API images — **never exercised**: the dev build reports
      version `dev`, which the mismatch check deliberately excludes, so this has only been reasoned about.
- [ ] `asText` rendering of nested/structured detail values.
- [ ] Polling stops once a job reaches a terminal state.
- [ ] Polling backs off when the tab is inactive.
- [ ] Accessibility: keyboard reachability, focus order, and contrast in both themes.
- [ ] Job panel error path when enqueueing fails.

## P2 — W7/W8 containers and Compose

Verified manually against the running dev stack (results in `archive/PROGRESS.md` §9), but **not automated**. These
need to become automated checks in the release smoke gate (W10), where they are the gate's whole purpose.

- [x] ~~Persistent data survives `down` then `up`~~ — verified manually; automate in W10.
- [x] ~~Non-default `WEB_PORT`~~ — verified manually on port 9443; automate in W10.
- [x] ~~Music mount reports `read_only` from kernel flags in a real container~~ — verified manually.
- [x] ~~No app container can write to music (EROFS)~~ — verified manually; **must be automated (see
      "Must not be deferred")**.
- [ ] Non-default storage paths (`DB_DATA_PATH`, `ASSETS_PATH`) work.
- [ ] Non-default `BIND_ADDRESS` works.
- [ ] The migration container runs exactly once and gates the others — observed, not asserted.
- [ ] A worker that cannot reach the database waits rather than crash-looping.
- [ ] The stack converges when the migration dependency condition is ignored (the K1 fallback).
- [ ] `docker compose config` validation of the production file in CI.
- [ ] Image labels carry the expected version and revision.


---

## Added 2026-12-01 — from the 0.1.0 deployment

- [ ] **P1** An empty environment variable is treated as absent (`_empty_to_none`). This fixed a real startup
      failure — `${DATABASE_URL:-}` resolving to `""` — and is covered only indirectly.
- [ ] **P2** `PUID`/`PGID` with values that do not exist in the image's `/etc/passwd`. Works, because nothing
      looks the user up by name; worth a test before anything starts doing so.
- [ ] **P2** The version-mismatch warning between web and API images. Still never exercised: a dev build
      reports `dev`, which the check deliberately excludes.


---

## Added 2026-12-01 — release 0.2

The 0.2 work was built under the "minimal tests" direction. What exists: traversal safety (14 tests),
authentication including the route-enumeration guard (18), database role privileges asked of PostgreSQL
(8), and Compose safety (30). What does not:

- [ ] **P1** `trackledger/catalogue/scanner.py` has no unit tests at all. It was verified end to end
      against a fixture library and through the API, and the smoke gate exercises it on every release, but
      no test isolates its branches — incremental skip, revision reuse, missing-file marking, the commit
      batching boundary.
- [ ] **P1** `trackledger/catalogue/observer.py` likewise. Verified by running it against real tagged,
      untagged and malformed MP3s; not unit tested. The `_positive_int` zero-is-not-None behaviour matters
      for CAT-04 and is untested.
- [ ] **P1** The artwork store's decompression-bomb path. The limit is set and Pillow's guard is enabled,
      but nothing asserts a bomb is actually refused.
- [ ] **P1** Catalogue API filter/sort allowlisting is verified by hand (422 for `sort=evil`), not by test.
- [ ] **P2** Frozen selection: no test that the ids returned match the ids a subsequent listing would show.
- [ ] **P2** The Overview's four metric states. Only `not_analysed` and `ok` have been observed.
- [ ] **P2** Frontend: no component tests at all. Verified in a browser.
- [ ] **P2** Scan cancellation mid-run, and resume after a worker restart.
- [ ] **P2** `ensure_roles` when a role exists with a different password (rotation).

## Added 2026-12-01 — release 0.2.2, library provisioning

The bug this release fixes was a **missing test of a first install**, not a missing unit test. Every
development stack had a library row inserted by hand, and the smoke gate *skipped* its catalogue section
when no library existed — so the one state that mattered was the one state nothing ever ran against. Both
halves are now covered:

- [x] ~~A clean deployment provisions a usable library with no manual SQL.~~ **Done** — a hard failure in
      `scripts/smoke-test.sh` §8, plus `test_library_provisioning.py::TestFirstInstall`, executed against an
      emptied dev stack.
- [x] ~~Provisioning is idempotent, and changing the quarantine path retains the old location and does not
      cause the next scan to report present files as missing.~~ **Done** —
      `test_library_provisioning.py` (6 tests), including the `_`-as-LIKE-wildcard escaping.
- [ ] **P1** No other gate in the suite is audited for this failure mode. A `SKIP` whose precondition should
      have been created by the deployment is a silent pass. `scripts/smoke-test.sh` still skips the fixture
      integrity check when the fixture directory is absent, and that one is defensible — the directory is a
      developer artefact, not a deployment product — but nothing distinguishes the two kinds of skip
      mechanically. Worth a convention: `skip_developer_only` versus `fail`.
- [ ] **P2** `ensure_library` when `TRACKLEDGER_MUSIC_DIR` changes. The warning path is implemented and
      logged but not tested; a changed mount point invalidates every catalogued relative path.
- [ ] **P2** Reconciliation is not tested against a library row created by an earlier schema version, only
      against one `ensure_library` created itself.

## Added 2026-12-01 — release 0.2.3, first contact with a real library

Two releases in a row were broken by test data that was too well-behaved. The fixture library's tags were
written by this project, so nothing in it resembled a collection assembled by a dozen other programs. The
fixture `Various/windows-media-player-tags.mp3` now carries the two hazards that actually occurred.

- [x] ~~A file whose ID3 frames contain NUL, or whose tag values exceed their column, must not fail the
      scan.~~ **Done** — `test_catalogue_text.py` (13 tests) and `test_scanner_resilience.py` (4), plus a
      smoke-gate assertion. The resilience tests were confirmed to fail with the fix reverted.
- [ ] **P1** Filenames whose bytes are not valid UTF-8. Handled defensively, **never executed**: macOS
      enforces valid UTF-8 filenames, so the case cannot be built on the development machine. Needs a Linux
      container test that creates the file with raw bytes.
- [ ] **P1** No test asserts that a savepoint rollback leaves no partial rows behind — the `File` row is
      created before the `FileTags` insert that fails, and the test checks the file is absent rather than
      that nothing else leaked.
- [ ] **P2** The scan `error` field truncates to five messages (`"; ".join(errors[:5])`). A library with
      thousands of bad files reports five and a count; nothing tests that boundary or says so in the UI.
- [ ] **P2** No frontend test for the new failure rendering; verified in a browser against injected rows.
- [ ] **P2** Artwork with a description longer than `varchar(512)` is now fitted, but untested.

### Not a test gap, but tracked with them

- [ ] **K9 — performance is unmeasured.** No 50,000-file benchmark exists. The PRD's 1 s p95 target is a
      target. This is the single largest unknown going into 0.3. 0.2.3 added a savepoint per file, which
      adds a round trip per file and is also unmeasured.

---

## Added 2026-12-01 — release 0.2.4, the 0.2 closeout

### P1 — worth writing before 0.3

- [ ] **Configurable columns (CAT-09) are not built at all.** Filters, sorting, grouping and cross-page
      selection are. Choosing which columns the catalogue table shows is not, and no test asserts it,
      because there is nothing to assert. Carried into 0.3 as a UI item, not a test gap.
- [ ] **The browse endpoint is untested above one page.** Pagination over 50 groups is exercised by
      neither the suite nor the gate; the fixture library has two artists. A real library has thousands.
- [ ] **`EXTENSION` is PostgreSQL-specific.** `substring(path, '\.([^./]+)$')` was verified against
      PostgreSQL 16 by hand and by the gate, but nothing pins the behaviour if the expression is edited.
- [ ] **Cancellation is tested at the queue and API boundaries, not through a running scan.** The worker's
      `should_stop()` is checked every 50 files and the synthetic job proves the loop honours it, but no
      test cancels a *library scan* mid-traversal and asserts the catalogue is left consistent.
- [ ] **Retry does not deduplicate.** Clicking Retry twice on the same failed job enqueues two jobs. For a
      scan the second is refused by the "a scan is already running" check, so the exposure is limited to
      future job kinds. Untested either way.

### Closed by 0.2.4

- [x] The catalogue API had no tests of its own. `tests/test_catalogue_api.py` now covers the issue
      predicates, browsing, distribution and job control — 20 tests against a real PostgreSQL.

---

## Release 0.2.5 — native FLAC and M4A

### Closed by 0.2.5

- [x] ~~Formats other than MP3 were untested because none were supported.~~ **Done** —
      `tests/test_readers.py` covers all three formats against committed fixtures (40 tests),
      `tests/test_formats.py` covers the registry and its two copies (33 tests), and
      `tests/test_format_promotion.py` covers the upgrade, promotion, reader-version invalidation and
      idempotence against a real PostgreSQL (19 tests).
- [x] ~~Nothing asserted that a migration's duplicated extension lists agree with the application's.~~
      **Done** — `TestMigrationAgreesWithTheRegistry` parses the literals out of migration `0003` and
      compares them with the registry, because the migration cannot import the application and the copies
      would otherwise drift silently.
- [x] ~~The upgrade path was only ever tested from an empty database.~~ **Done, by execution** — a real
      v0.2.4 stack was built and its populated database carried over. Recorded in `archive/PROGRESS.md` §1b.
- [x] ~~A repeat scan was asserted not to duplicate rows, but not to *converge*.~~ **Done** —
      `test_a_refreshed_revision_converges` is what caught a re-read that would have recurred for ever.

### P1 — worth writing before 0.3

- [ ] **No fixture has a FLAC `METADATA_BLOCK_PICTURE` comment.** The decoder for base64 artwork in a
      Vorbis comment is written, bounded and error-handled, and is exercised by no test: the committed
      FLAC fixtures carry real `PICTURE` blocks, which is what ffmpeg and every ordinary tagger write.
      Some taggers write the comment form, so the path is reachable on a real library.
- [ ] **Artwork larger than the 16 MB limit is untested for FLAC and M4A.** The limit is enforced in one
      shared helper, so MP3's coverage probably carries, but "probably" is the gap.
- [ ] **A 24-bit ALAC fixture does not exist.** Bit depth is asserted for 16-bit ALAC and for 16- and
      24-bit FLAC, so the ALAC path is tested at one depth only.
- [ ] **Uppercase `.M4A` is untested.** `.FLAC` has a fixture and a test; the registry is case-insensitive
      for all three, and only two of the three are proved by a real file.
- [ ] **No test asserts the frontend's format column and bitrate caveat.** There are no frontend unit
      tests at all (a pre-existing gap); the API contract they consume is tested, the rendering is not.
- [ ] **Promotion is untested with a cancelled scan.** A scan cancelled part-way through promoting should
      leave the remaining files still awaiting analysis and promote them on the next run. The mechanism
      makes this near-certain — promotion is decided per file — but it is not asserted.

### P2

- [ ] `readers/mp4.py` `_decode_freeform` returns `None` for a non-text data type; no fixture carries a
      freeform atom declaring a binary type, so the "recorded as opaque bytes with its size" path is
      covered by reading the code only.
- [ ] FLAC `CUESHEET` and `APPLICATION` blocks are recorded as present-but-not-captured. The committed
      fixtures have neither, so only the `SEEKTABLE`/padding cases are exercised in practice.

---

## Release 0.2.6 — scan progress reporting

### Closed

- [x] ~~Nothing asserted what the Jobs page's live progress line actually says.~~ **Done** —
      `tests/test_scan_progress.py`, 9 tests. The line had been reporting added and unchanged only, so a
      0.2.5 promotion scan displayed `0 new` while reading 1,702 files. One of the tests compares the
      counters on `ScanProgress` against the ones the line reports, so a counter added to the first and
      not the second fails rather than going quiet — which is how the original defect happened.

### P2

- [ ] **The progress line is not asserted end to end.** The tests cover the builder; nothing checks that
      a running scan's `job.progress.stage` reaches the Jobs page carrying it. The smoke gate asserts a
      synthetic job reports checkpointed progress, but not its wording.

---

## Release 0.3 — duplicate discovery and review

The suite went from 478 to 822 tests. What follows is what is **not** covered, deliberately or
otherwise. Nothing here bears on read-only safety, data integrity or a release gate; those are
covered and are listed under "Closed by 0.3".

### Closed by 0.3

- [x] ~~Cancellation is tested at the queue and API boundaries, not through a running scan.~~
      **Done** for analysis — `TestCancellation` stops a real run part-way and asserts the catalogue is
      consistent, the run is recorded cancelled and the library reservation is released. Still not done
      for a *scan* mid-traversal; carried forward below.
- [x] ~~Nothing asserts the frontend's format column and bitrate caveat.~~ **Partly done, by
      execution rather than by unit test.** The review interface was driven in a browser against the
      production-topology stack: the group drawer, the bitrate provenance tooltip, the overlapping-group
      refusal and the radio-edit classification were each observed. There are still no frontend unit
      tests — see below.
- [x] ~~`library.mount_identity` is never populated.~~ **Done.** The worker records it at the start of a
      scan or analysis and verifies it before analysing; a mismatch fails the run with a message naming
      both identities. Asserted in `TestTheRunItself`.

### P1 — worth writing before 0.4

- [ ] **No frontend unit tests exist, and 0.3 roughly doubled the frontend.** The API contracts the
      Duplicates page consumes are tested; the rendering is not. The specific risks are the ones that
      carry meaning rather than layout: that a bitrate is never rendered without its provenance, that a
      text score is never labelled as audio similarity, and that a refusal's conflicting groups are
      shown. All three were verified in a browser once, which is not the same as being guarded.
- [ ] **Scan cancellation mid-traversal is still untested.** Analysis cancellation now is; the scan's
      equivalent is the same mechanism and a different handler.
- [ ] **The 50,000-row seeded-catalogue scale test is not written.** The plan called for one, asserting
      no quadratic pair enumeration and recording measured timing. What exists instead is the
      architectural guarantee — grouping is `GROUP BY`, candidate generation is blocked and capped, and
      a cap that fires is reported — plus measurements on a 50-file fixture library. **This is the
      largest gap in 0.3's verification**, and it is why no throughput figure is published. The owner's
      NAS acceptance is what will produce one.
- [ ] **Concurrency above one is untested.** `TRACKLEDGER_ANALYSIS_CONCURRENCY` defaults to 1 and the
      code path is sequential at that setting. Raising it is configuration nobody has exercised.
- [ ] **No test drives two workers against one library simultaneously.** The reservation's unique index
      is asserted by two sequential acquisitions, which proves the constraint but not the race it exists
      to settle.
- [ ] **Restart recovery mid-analysis is untested end to end.** A killed container's reservation is
      reclaimed and its evidence is committed in batches, both asserted in isolation; killing a worker
      part-way through a real run and restarting it is not.

### P2

- [ ] **MP4 edge cases are covered by the parser's own tests, not by files.** Multi-track audio, an
      encrypted track, a QuickTime version 1 or 2 sound entry and a `co64` chunk table are each refused
      or handled by code paths exercised through constructed input rather than a real fixture. Several
      cannot be synthesised without the thing being refused (**K10**).
- [ ] **A FLAC with an appended APEv2 tag has no fixture.** ID3v1 does; the APE path is covered by a
      synthetic byte-pattern test of the trailing-tag walk.
- [ ] **Oversized candidate blocks are tested by configuration, not by data.** The cap is asserted by
      lowering it, not by a fixture library containing a 500-file block of identically-titled tracks.
- [ ] **Chromaprint's `-algorithm` variants are not compared.** Algorithm 2 is pinned; nothing asserts
      what happens if a future fpcalc changes its default, beyond the pin itself.
- [ ] **Inheritance suggestions for artwork are tested through the API, not through a group whose
      keeper genuinely lacks a cover and whose sibling has two of different sizes.**

### Not a test gap, but tracked with them

- **Analysis thresholds are tuned on synthetic fixtures and no accuracy is claimed beyond them.** The
  fixtures are a harder case than real music — every source is the same kind of signal — but they are
  not real music. Whether 0.85/0.80/5% is right for the owner's collection is a question only the
  collection can answer, which is why all three are configuration.
- **The backend image grew from 230 MB to 679 MB**, about 190 MB of which is a GPU filtering stack
  pulled in by FFmpeg's dependencies and never used. Recorded in
  [ADR-0016](adr/0016-ffmpeg-and-chromaprint-as-separate-programs.md) with the reversal path.

## Added 2026-12-02 — release 0.3.1, the library-resolution defect

The v0.3.0 release gate caught a defect that every local check had missed, and the way it was missed is
itself worth recording.

### P1

- [ ] **No test asserts that a deployment has exactly one library.** The fix makes resolution
      deterministic, so a second row no longer splits the application's view, but nothing fails loudly
      when one appears. A second library is misconfiguration, and the application now quietly works on
      the oldest. The gate asserts that endpoints *agree*; it does not assert there is only one to agree
      about.
- [ ] **`docker compose down -v` does not give a fresh development database, and nothing says so.** The
      dev database is a bind mount at `./.scratch/postgres`, which `-v` does not touch. Three gate runs
      during this fix were believed to be against a clean deployment and were not: one failed on
      decisions left by an earlier run, which read as a defect in the fix. The database must be reset by
      removing that directory. A `make dev-reset` target, or a gate that refuses to start against a
      non-empty database, would have turned fifteen minutes of false diagnosis into an error message.

### Not a test gap, but tracked with them

- **The dev stack's Postgres and the disposable test database both want port 55432.** Bringing the stack
  up takes the port the Makefile's `TRACKLEDGER_TEST_DATABASE_URL` points at, and the integration suite
  then connects to the stack's database under the wrong credentials and fails 280 tests with errors that
  say nothing about the cause. They need distinct default ports.
- **A verified image is not a verified source tree.** One two-library gate run appeared to prove the fix
  worked when it had tested the previous image: `compose.dev.yaml` uses `trackledger-backend:dev`, which
  is not rebuilt by `up`. The conclusion was wrong in the safe direction that time — the run failed — but
  it could as easily have produced a false pass.

## Release 0.3.5 — docked player (WORK-002)

### P1

- [x] Local Chrome checks confirmed footer spacing and control hit targets at 320, 390, 768 and
      1440 pixels, plus drawer and queue interaction. The browser journey is outside CI.
- [x] In a disposable copy of App.tsx, keying PlaybackProvider by page made the real navigation
      test fail the audio node identity assertion immediately on opening Catalogue.

### P2

- [ ] Sign-out clears the queue only observably up to the provider unmounting (a probe records it reaching 0);
      the queue is React state in the provider, so "gone after unmount" is structural rather than asserted.
- [ ] The `loading` status is reachable only through the pure reducer (`mediaState.test.ts`): through the UI
      a browser's `play()` with no data emits `waiting` straight after `play`, so a mounted test sees `buffering`.
- [x] Volume and mute changes passed in Chrome and in the mounted player test. WORK-006 covers dragging in jsdom and Chrome.

## Release 0.3.10 — sorting, columns, resets, badges (WORK-023, 032, 034, 035, 036)

### P1

- [ ] **Nothing automated shows a badge or a drawer row is not clipped or taller.** jsdom performs no layout, so
      the WORK-036 and WORK-034 criteria about clipping, wrapping and row height rest on browser measurements
      at 1440, 1024, 768 and 390 pixels. The suite proves the full label is in the DOM and that the shared theme
      is applied (`badge-labels.test.tsx`, with a control that fails without the theme). A real-browser
      journey (Playwright, TECHNICAL_ARCHITECTURE §11) is where a layout regression would be caught.

### P2

- [ ] The theme's `Drawer` and `Modal` overrides (the footer offset, `src/theme.ts`) have no test. They were
      untested before the harness used the shared theme and still are; the harness now renders with them, so
      the existing 97 tests exercise them incidentally, but nothing asserts them. Pre-existing gap, recorded
      for the Product Manager.
- [ ] A badge whose `meaning.label` is the empty string renders an empty pill: the pair card and the group
      drawer use `??`, which falls back for a missing or null label but not an empty one. Not covered, because
      the API never sends one today. If it ever should fall back, that is an implementation change first.
- [ ] `useTableSort` is tested only through the catalogue and jobs pages, not as a hook on its own.
