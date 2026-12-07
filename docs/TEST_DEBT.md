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

## WORK-040 audit, 2026-12-07

Every entry below carries a verdict, written in place, and this file is retained only until WORK-041 deletes
it; git history keeps it. **Bar applied:** does the test catch something the suite would otherwise miss. The
old list existed to speed a proof of concept and was never a backlog.

**Counting rule.** Every top-level `- ` bullet is one entry, whatever its checkbox: 118 open, 26 ticked and 4
"not a test gap" notes, **148 in all** (the brief estimated 39). Each gets exactly one verdict. An entry that
two tests close is counted once, and where two entries describe one test (the two "no endpoint mutates the
filesystem" entries, the two version-mismatch entries) each is counted and says so.

| Verdict | Entries |
|---|---|
| Test written by WORK-040 | 81 |
| Already covered by a named existing test or gate (including ticked entries verified against the suite) | 37 |
| Dropped, with the reason stated | 28 |
| Closed by WORK-039, recorded without re-judging | 2 |
| **Total** | **148** |

Verdicts name the test. "Checked" means I confirmed the named test or gate exists in the tree; I did not re-run
the Docker-based gate (`scripts/smoke-test.sh`), which needs the stack. Browser-only entries are dropped
citing REQ-038 and add no dependency.

---

## P0 — Safety. Verified for 0.1; must stay verified

Release 0.1 is accepted, so these are no longer "before acceptance" items — they are properties that must
not regress. All are now covered by automation that runs on every CI run and every release.

- [x] ~~W12: writes to the synthetic music fixture mount fail with `EROFS`, and fixture bytes are unchanged
      before and after a full stack run.~~ **Done** — `scripts/smoke-test.sh` §4 and §7, run by CI and by the
      release gate, which additionally probes `api` and `analysis` directly for `EROFS`.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `scripts/smoke-test.sh` fails the gate unless the
      music mount reports `read_only` from kernel flags (line 98) and it re-verifies fixture checksums
      afterwards (section 10). That is a gate, not a pytest, and it needs the stack, so I did not re-run it.
      The `§4`/`§7` numbering above is stale; the checks exist.
- [x] ~~W12: no service in `docker-compose.yml` mounts the music library writable.~~ **Done** —
      `backend/tests/test_compose_safety.py`.
      **Verdict (WORK-040): ALREADY COVERED.** Checked:
      `test_compose_safety.py::TestProductionComposeSafety::test_no_service_mounts_music_writable`, and the
      same assertion for the dev file in `TestDevelopmentComposeSafety`.
- [x] ~~W12: no `execution` worker service exists in the production Compose file.~~ **Done** — same file.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_has_no_execution_worker`, in both the production
      and the development classes.
- [x] ~~The database password appears in no API response, log line, or status payload.~~ **Done** —
      `scripts/smoke-test.sh` §8, plus unit tests in `test_redaction.py` and `test_logging.py`.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_redaction.py`,
      `test_logging.py::TestRedactionDepth`,
      `test_status_api.py::TestStatusOverHttp::test_every_probe_reports_and_nothing_secret_or_host_specific_does`
      and `TestWithTheDatabaseDown::test_the_failure_response_carries_no_credential`,
      `test_persistence_engine.py::TestOfflineMigrations::test_no_credential_reaches_the_emitted_sql`, and the
      gate's secret grep (`smoke-test.sh` line 727).
- [x] ~~Containers run as non-root with capabilities dropped.~~ **Done 2026-12-01** — six assertions in
      `test_compose_safety.py` cover capabilities, privilege escalation, read-only root filesystem, the
      Docker socket and privileged mode.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `TestContainerHardening` (six tests: capabilities
      dropped and not added back, privilege escalation, read-only root filesystem, Docker socket, privileged
      mode) and `TestContainerUser`.
- [x] ~~Quarantine containment.~~ **Done** — `test_traversal.py`, plus the smoke gate asserts it against a
      real tagged MP3 deliberately placed in `fixtures/music/_quarantine`.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_traversal.py`. The gate's
      real-MP3-in-`_quarantine` assertion lives in the smoke script and was not re-run.
- [ ] **P0** No API endpoint mutates the filesystem. Asserted by inspection only. There is no such endpoint,
      but nothing fails if one is added. Worth a route-enumeration test like the auth one.
      **Verdict (WORK-040): TEST WRITTEN.** `test_api_filesystem_safety.py`. It enumerates every operation
      from the OpenAPI schema (the app's route list cannot be walked: FastAPI 0.165 hides included routers),
      requires each to be in a reviewed inventory of mutating routes, and proves with a spy on the filesystem
      calls that none of them writes under the library. A new route that is not in the inventory fails the
      suite. The old route-guard test in `test_auth.py` was vacuous (it saw 6 of 46 operations) and now uses
      the same inventory.
- [x] ~~The release smoke gate fails, and publication is prevented, when a check fails.~~ **Verified
      2026-12-01** by deliberately mounting the music fixture read-write: the status page reported
      `OVERALL: FAILED` with `music_mount: failed`, and `scripts/smoke-test.sh` exited 1. Publication would
      have been blocked. Restored and re-verified green immediately afterwards.
      **Verdict (WORK-040): ALREADY COVERED.** A one-off manual verification, which is history rather than a
      test. The mechanism it exercised is `fail` in `scripts/smoke-test.sh` (non-zero exit on any failed
      check) and the CI job that runs it. Not re-run: it needs the Docker stack.

---

## P2 — W2 configuration, logging, CLI

- [ ] `logging.py`: the `console` renderer's colour selection when attached to a TTY (lines 68, 76).
      **Verdict (WORK-040): DROPPED.** Colour selection on a TTY is cosmetic and only the developer-facing
      `console` renderer uses it. A wrong colour is visible at once to the one person who sees it, nothing
      parses the output, and asserting escape codes would pin a library's styling, not TrackLedger's
      behaviour.
- [ ] `logging.py`: redaction depth limit actually caps recursion on a deeply nested structure.
      **Verdict (WORK-040): TEST WRITTEN.** `test_logging.py::TestRedactionDepth`. The depth cap is checked by
      calling `_redact_value` directly, because the JSON renderer itself raises `RecursionError` on a
      5,000-deep structure before redaction is reached (see finding in the report).
- [ ] `config.py`: `settings_as_json` output shape is asserted only indirectly, through the CLI.
      **Verdict (WORK-040): TEST WRITTEN.** `test_config.py::TestSettingsAsJson`.
- [ ] `cli.py`: `__main__` entry path (line 181) is not exercised.
      **Verdict (WORK-040): TEST WRITTEN.** `test_cli.py::TestEntryPoints`.

## P2 — W3 database, migrations, persistence

- [ ] `migrations/env.py`: offline mode (`--sql`) is never exercised; the documented upgrade procedure
      recommends reviewing generated SQL, so this path is user-facing.
      **Verdict (WORK-040): TEST WRITTEN.** `test_persistence_engine.py::TestOfflineMigrations`: the offline
      SQL covers every revision in order, connects to nothing and carries no credential.
- [ ] `migrations/env.py`: the fallback that configures logging when application settings are absent.
      **Verdict (WORK-040): TEST WRITTEN.**
      `test_persistence_engine.py::TestMigrationsWithoutApplicationConfiguration`.
- [ ] `engine.py`: `session_scope` commit and rollback paths (tested indirectly via plain `Session` instead).
      **Verdict (WORK-040): TEST WRITTEN.** `test_persistence_engine.py::TestSessionScope` (commit, rollback
      and re-raise, connection returned to the pool).
- [ ] `engine.py`: `dispose_engine` and the `get_engine` / `get_sessionmaker` caches.
      **Verdict (WORK-040): TEST WRITTEN.** `test_persistence_engine.py::TestEngineCaches`.
- [ ] `engine.py`: `pool_pre_ping` genuinely recovers a connection the server closed while idle.
      **Verdict (WORK-040): TEST WRITTEN.** `test_persistence_engine.py::TestConnectionRecovery`, with a
      control that fails without `pool_pre_ping`, so the test is shown to be the thing that proves it.
- [ ] `schema.py`: `expected_head` raising on a branched history — the branch-detection code is unexercised
      because no branched history exists to test against.
      **Verdict (WORK-040): TEST WRITTEN.** `test_persistence_engine.py::TestBranchedHistory`, against a fake
      script directory with two heads, one head, none, and unreadable scripts.
- [ ] `base.py`: `pk_uuid_column` helper is unused and untested; delete it if it stays unused.
      **Verdict (WORK-040): DROPPED.** `pk_uuid_column` is still unused (defined at `persistence/base.py:127`,
      referenced nowhere). A test would exercise dead code. Deleting it is a backend change, so it is reported
      rather than done.
- [ ] Concurrency: two migration containers racing to apply the same migration.
      **Verdict (WORK-040): DROPPED.** Compose runs the migration as a single-instance task, asserted by
      `TestStartupOrdering::test_the_migration_task_is_a_single_instance`. Two migrations racing means two
      deployments pointed at one database, which is outside the supported topology, and a test of it would
      assert PostgreSQL's locking, not TrackLedger's.

## P1 — W4 job queue concurrency

**The most valuable group in this file.** The queue's correctness claims are concurrency claims, and
concurrency bugs do not show up in single-threaded tests. Lease fencing in particular fails *silently*: a
stale worker committing a result corrupts job history rather than raising an error. The single-threaded
fencing tests that exist prove the mechanism; these prove it under contention.

- [ ] **Two concurrent workers never claim the same job** (`FOR UPDATE SKIP LOCKED` under real contention).
      **Verdict (WORK-040): TEST WRITTEN.** `test_job_queue_concurrency.py::TestNoDoubleClaim`, which races
      real threads on separate connections; checked by mutation: removing `skip_locked` makes it fail.
- [ ] **A completion presented with a stale lease token is rejected** — `TECHNICAL_ARCHITECTURE.md` §5
      requires that "stale workers cannot commit results".
      **Verdict (WORK-040): TEST WRITTEN.**
      `TestLostWorker::test_a_stale_completion_after_the_job_finished_is_still_rejected` and the
      single-threaded `TestLeaseFencing` in `test_jobs_integration.py`; checked by mutation: removing the
      lease-token fence makes it fail.
- [ ] **A killed worker's job is retried after lease expiry and completes** on another worker.
      **Verdict (WORK-040): TEST WRITTEN.**
      `TestLostWorker::test_a_killed_workers_job_is_retried_and_completes_elsewhere`.
- [ ] A worker whose lease expired mid-run cannot overwrite the retry that replaced it.
      **Verdict (WORK-040): TEST WRITTEN.**
      `TestLostWorker::test_a_worker_that_lost_its_lease_cannot_overwrite_the_retry`; fails if the fence is
      removed.
- [ ] Lease renewal keeps a long-running job from being reaped.
      **Verdict (WORK-040): TEST WRITTEN.** `TestLeaseRenewal` (renewal and checkpoint both keep a long job
      from being reaped).
- [ ] `reap_expired_leases` marks a job failed rather than retrying once `max_attempts` is reached.
      **Verdict (WORK-040): ALREADY COVERED.** Already covered:
      `test_jobs_integration.py::TestLeaseReaping::test_fails_an_expired_job_with_no_attempts_left`, and
      `test_job_queue_concurrency.py::TestRetryScheduling::test_the_history_of_an_exhausted_job_ends_in_failure`.
- [ ] Retry backoff grows and includes jitter; `not_before` is respected by the claim query.
      **Verdict (WORK-040): TEST WRITTEN.** `TestRetryScheduling`: a backed-off retry is not claimable until
      `not_before`, and does not jump ahead of fresh work; fails if the claim ignores `not_before`. Growth and
      jitter were already in `test_jobs_integration.py::TestFailureAndRetry`.
- [ ] Cancellation takes effect at a safe item boundary, not mid-step.
      **Verdict (WORK-040): TEST WRITTEN.**
      `TestStoppingARunningJob::test_cancellation_takes_effect_at_a_step_boundary`.
- [ ] Cancelling a `queued` job transitions straight to `cancelled` without a worker involved.
      **Verdict (WORK-040): ALREADY COVERED.** Already covered:
      `test_jobs_integration.py::TestCancellation::test_cancels_a_queued_job_outright`.
- [ ] `enqueue` with a duplicate idempotency key returns the existing job rather than raising.
      **Verdict (WORK-040): ALREADY COVERED.** Already covered:
      `test_jobs_integration.py::TestEnqueue::test_deduplicates_on_idempotency_key`.
- [ ] The claim query actually uses `ix_job_claimable` (`EXPLAIN` assertion).
      **Verdict (WORK-040): TEST WRITTEN.** `TestClaimQueryPlan`, an `EXPLAIN` assertion that the claim is
      served by `ix_job_claimable`.
- [ ] Priority ordering: a higher-priority job is claimed before an older lower-priority one.
      **Verdict (WORK-040): ALREADY COVERED.** Already covered:
      `test_jobs_integration.py::TestClaim::test_respects_priority`.
- [ ] Heartbeat pruning removes stale rows without removing live ones.
      **Verdict (WORK-040): TEST WRITTEN.** `TestHeartbeatPruning` (removes only what is old enough);
      `test_jobs_integration.py::TestHeartbeat::test_prunes_only_stale_rows` covered the simple case.
- [ ] Graceful shutdown on `SIGTERM` finishes the current item and removes the heartbeat row.
      **Verdict (WORK-040): TEST WRITTEN.**
      `TestStoppingARunningJob::test_sigterm_finishes_the_current_step_and_leaves_cleanly`, which delivers a
      real signal and asserts the heartbeat row is gone.
- [ ] The assets write probe reports failure (rather than raising) on a read-only or absent mount.
      **Verdict (WORK-040): TEST WRITTEN.** `test_assets_probe.py`: a path that is a file and a directory that
      cannot be written are each reported, not raised (the unwritable case is skipped when running as root).
      Missing-mount was already in `test_jobs_integration.py::TestProbes`, and
      `test_status_api.py::TestAssetsStorage` covers how the endpoint reports it.
- [ ] `job_event` history is complete and correctly ordered across a full retry cycle.
      **Verdict (WORK-040): TEST WRITTEN.**
      `TestRetryScheduling::test_the_history_of_a_retry_cycle_is_complete_and_ordered`,
      `test_the_history_of_an_exhausted_job_ends_in_failure` and
      `test_a_lease_expiry_appears_in_the_history_before_its_retry`.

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
      **Verdict (WORK-040): DROPPED.** A wrong host or port with the require flag unset is indistinguishable
      from "no database here" by construction, and the skip message names the target. CI sets
      `TRACKLEDGER_REQUIRE_TEST_DATABASE=1` (`.github/workflows/ci.yml:108`), which is what closes it; a test
      of the unset case would assert the trade-off, not defend against anything.
- [ ] **P2** A URL with no host or a Unix socket path cannot be classified as absent, so an unavailable one
      fails rather than skips.
      **Verdict (WORK-040): DROPPED.** A URL with no host or a Unix socket fails rather than skips, which is
      the safe direction: it can never produce a silent pass. `test_database_probe.py` already covers
      malformed URLs failing rather than skipping. Exercising a socket would need a Unix-socket server for no
      behaviour that matters.

## WORK-027 — full-length fingerprints (ADR-0025)

- [ ] **P1 (root cause, now closed for fingerprints only)** No audio fixture produced a full-length
      fingerprint before WORK-027: every one under `fixtures/music/` is a tone of at most 14 seconds, and
      `Various/shared-artwork.flac` is rejected by `fpcalc` as an empty fingerprint. That is why a defect
      affecting every real track over about half a minute reached the owner's NAS with CI green.
      `fixtures/long-audio/` now covers fingerprints. **The class is not closed:** nothing is analysed at
      real scale (tens of thousands of files, real tag and path variety, 3 to 10 minute tracks), and the
      next size- or scale-dependent defect will also be invisible to CI.
      **Verdict (WORK-040): ALREADY COVERED.** Closed for the class that occurred: `fixtures/long-audio/` and
      `test_long_fingerprint.py` (full-length fingerprints serialised far past the B-tree limit, round-tripped
      unaltered, scored as always). The scale remainder (tens of thousands of real files) cannot be built from
      redistributable material and is what the owner's NAS acceptance and K9 measure; no CI test can stand in
      for it.
- [ ] **P1** The memory criterion is asserted by capturing SQL and checking the existing-evidence loader
      does not select `file_evidence.value`. Not measured: peak memory is not asserted to be independent
      of value size, and the 45,000-file case (the ~450 MB figure) has never been run. Chosen because
      a memory measurement is flaky and only fails at sizes the fixtures cannot reach. The test is
      coupled to the loader's name, `_existing_evidence`.
      **Verdict (WORK-040): ALREADY COVERED.** The SQL-capture half is covered:
      `test_long_fingerprint.py::test_the_current_ness_check_does_not_load_the_value_column`. A peak-memory
      assertion is dropped: it is flaky and only fails at sizes the fixtures cannot reach. The coupling to the
      name `_existing_evidence` is acknowledged and acceptable, because a rename fails the test loudly.
- [ ] **P1** The fingerprint stage's bounded cache (`_fingerprint()`) is not tested for boundedness under
      a library larger than the cache.
      **Verdict (WORK-040): TEST WRITTEN.** `test_fingerprint_cache.py`: a library larger than the cache does
      not grow it, a cached fingerprint is not read again, and the least-recently-used entry is the one
      dropped.
- [ ] **P2** The migration's behaviour on a database already holding fingerprint rows (downgrade refusing,
      by design) is not exercised by an integration test here; only the empty-schema round trip is.
      **Verdict (WORK-040): TEST WRITTEN.**
      `test_migration_with_data.py::TestDowngradeRefusesWhileFingerprintsExist`: with a real fingerprint row
      present the downgrade stops and leaves everything as it was, the documented remedy lets it proceed, and
      the upgrade returns.
- [ ] **P2** Fingerprint-pair score is pinned to a golden value measured on a LAME build. A different
      LAME on regeneration changes the fixture bytes and requires re-measuring it.
      **Verdict (WORK-040): DROPPED.** A maintenance note for whoever regenerates the fixtures, not a gap: the
      golden score is already pinned by `test_the_re_encode_pair_scores_exactly_as_it_always_did`, which fails
      loudly (not silently) if a different LAME changes the bytes. That is the intended behaviour.
- [ ] **P2** The old-schema tests migrate to revision `0004` by literal. If 0004 is ever squashed they
      need a new "schema that shipped the defect" anchor.
      **Verdict (WORK-040): DROPPED.** If revision `0004` is ever squashed the old-schema tests fail with an
      unknown-revision error from Alembic, loudly and at once. A test of that would assert Alembic. Recorded
      as a maintenance note.

## P1/P2 — W5 API

**No automated tests were written for W5 at all.** Per the owner's direction of 2026-11-30, the API was
verified by running the real stack and exercising every endpoint by hand; those results are recorded in
`archive/PROGRESS.md` §9. Everything below is therefore outstanding.

- [ ] Every status probe's degraded and failing paths (only the all-healthy path was exercised).
      **Verdict (WORK-040): TEST WRITTEN.** `test_status_api.py`: `TestOverallStateAggregation`,
      `TestMusicMountVerdict`, `TestAssetsStorage`, `TestWorkerLiveness`, each probe's degraded and failing
      path.
- [ ] `/ready` returns 503 while migrations are pending — **verified only for the ready case**.
      **Verdict (WORK-040): TEST WRITTEN.** `test_status_api.py::TestReadiness`: 503 while migrations have not
      run, when the database is behind, and when it is ahead of this build.
- [ ] `/ready` returns 503 when the database is unreachable.
      **Verdict (WORK-040): TEST WRITTEN.** `TestWithTheDatabaseDown::test_ready_says_503_and_why` (and
      `test_health_still_answers`).
- [ ] `/system/status` degrades rather than returning 500 when the database is down — the code path exists
      and is written for it, but it has not been exercised.
      **Verdict (WORK-040): TEST WRITTEN.**
      `TestWithTheDatabaseDown::test_status_degrades_instead_of_returning_500`.
- [ ] Music mount probe reports `read_only` and `read_write` correctly. Only `unknown` was observed
      locally, because macOS has no `/proc/self/mountinfo`; `read_only` was verified separately in a
      container during the ADR-0005 experiment but not through the status endpoint.
      **Verdict (WORK-040): TEST WRITTEN.** `test_status_api.py::TestMusicMountVerdict` (read-only is ok;
      writable fails and says how to fix it; an undeterminable mode is unknown, not a pass; missing and
      unreadable directories fail) and `test_mountinfo_parsing.py`, which feeds the probe the lines a Linux
      kernel writes: `ro` is told from `rw`, parsing survives variable optional fields, and a path that is not
      a mount point, or no mountinfo at all, is unknown rather than a guess. That is what a macOS run could
      never observe.
- [ ] `assets_storage` reports `unknown` when no worker has reported a probe yet, and `failed` when a
      worker reports the mount unwritable.
      **Verdict (WORK-040): TEST WRITTEN.** `TestAssetsStorage`: unknown until a worker reports, ok when
      writable, failed when unwritable or not mounted, and not asked of the media pool.
- [ ] `workers` check reports `failed` when a pool has no live worker, and distinguishes stale from absent.
      **Verdict (WORK-040): TEST WRITTEN.** `TestWorkerLiveness`: a pool with no worker fails, stale is told
      apart from absent, and a live worker beside a stale one keeps the pool live.
- [ ] Overall state aggregation: `failed` dominating `degraded` dominating `unknown`.
      **Verdict (WORK-040): TEST WRITTEN.** `TestOverallStateAggregation`: the worst state wins, order does
      not matter, unknown is never reported as ok.
- [ ] Correlation ID is propagated from a supplied `x-correlation-id` header.
      **Verdict (WORK-040): TEST WRITTEN.**
      `TestCorrelationAndErrors::test_a_supplied_correlation_id_is_propagated` (and one is generated when none
      is supplied).
- [ ] The unhandled-exception handler returns a generic body and leaks no exception text.
      **Verdict (WORK-040): TEST WRITTEN.**
      `TestCorrelationAndErrors::test_an_unhandled_exception_returns_a_generic_body_and_leaks_nothing`.
- [ ] `GET /jobs` pagination bound (`limit` clamped to 100).
      **Verdict (WORK-040): TEST WRITTEN.** `TestJobListBound`: default 20, a limit honoured, an enormous
      limit clamped to 100, and a non-positive limit returns one job rather than all of them.
- [ ] No endpoint mutates the filesystem — asserted by inspection only, not by test.
      **Verdict (WORK-040): TEST WRITTEN.** The same test as the P0 entry above,
      `test_api_filesystem_safety.py`.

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
      **Verdict (WORK-040): ALREADY COVERED.** Already covered: `StateBadge.test.tsx` (every state carries a
      text label, a glyph, and unknown is never a pass), and `badge-states.test.tsx`, which renders the
      Settings page with degraded, unknown and failed checks.
- [ ] The "cannot reach the API" alert path (API down while the page is served).
      **Verdict (WORK-040): TEST WRITTEN.** `settings-page.test.tsx::the API cannot be reached`: an HTTP
      failure shows the server's message instead of an empty report, and a failed connection shows a readable
      message.
- [ ] Version-mismatch warning between web and API images — **never exercised**: the dev build reports
      version `dev`, which the mismatch check deliberately excludes, so this has only been reasoned about.
      **Verdict (WORK-040): TEST WRITTEN.** `settings-page.test.tsx::image version mismatch`. The web version
      is baked in at build time, so the test replaces it: it warns naming both versions and
      `TRACKLEDGER_VERSION` when they differ, and says nothing when they match, for a development build, or
      before the backend has answered.
- [ ] `asText` rendering of nested/structured detail values.
      **Verdict (WORK-040): DROPPED.** `asText` no longer exists anywhere in `frontend/src`; the code this
      entry describes has been removed.
- [ ] Polling stops once a job reaches a terminal state.
      **Verdict (WORK-040): ALREADY COVERED.** The only project-owned logic is the predicate, `isTerminal`,
      covered by `api.test.ts`. The interval itself is TanStack Query's `refetchInterval`, whose timing a test
      would assert about the library.
- [ ] Polling backs off when the tab is inactive.
      **Verdict (WORK-040): DROPPED.** There is no back-off to test: nothing in `frontend/src` reacts to tab
      visibility. TanStack Query already declines to poll in a background tab by default
      (`refetchIntervalInBackground` is false), which is the behaviour the entry wanted.
- [ ] Accessibility: keyboard reachability, focus order, and contrast in both themes.
      **Verdict (WORK-040): DROPPED.** Keyboard order, focus and contrast need a real browser or an
      accessibility engine; jsdom has no layout or computed colour. Adding either is a new dependency
      (REQ-038, ADR-0026). The parts jsdom can show are already asserted: accessible names on badges and
      `aria-sort` on sortable headers.
- [ ] Job panel error path when enqueueing fails.
      **Verdict (WORK-040): TEST WRITTEN.** The panel no longer exists. Its live descendant is starting a scan
      from the Overview: `overview.test.tsx::starting a scan` asserts a refused start shows "Could not start
      the scan" with the server's message, and that no library disables scanning and says what to check.

## P2 — W7/W8 containers and Compose

Verified manually against the running dev stack (results in `archive/PROGRESS.md` §9), but **not automated**. These
need to become automated checks in the release smoke gate (W10), where they are the gate's whole purpose.

- [x] ~~Persistent data survives `down` then `up`~~ — verified manually; automate in W10.
      **Verdict (WORK-040): ALREADY COVERED.** A one-off manual check, kept as history.
      `TestProductionComposeSafety::test_persistent_paths_are_required_variables` and
      `test_bind_mounts_refuse_to_create_missing_paths` cover how persistence is wired; the down/up cycle
      itself needs a stack and is not a suite test.
- [x] ~~Non-default `WEB_PORT`~~ — verified manually on port 9443; automate in W10.
      **Verdict (WORK-040): DROPPED.** The port is one interpolation, `${WEB_PORT:-8080}`
      (`docker-compose.yml` line 313); `test_only_web_publishes_a_port` guards what is published and the gate
      and `make stack` both take the URL from `WEB_PORT`, so a non-default run is possible. A test would
      assert Docker's interpolation.
- [x] ~~Music mount reports `read_only` from kernel flags in a real container~~ — verified manually.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: the gate asserts `read_only` from kernel flags
      (`smoke-test.sh` line 98); the parsing is covered by `test_status_api.py::TestMusicMountVerdict`.
- [x] ~~No app container can write to music (EROFS)~~ — verified manually; **must be automated (see
      "Must not be deferred")**.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_no_service_mounts_music_writable` (production
      and dev), and the gate's fixture-integrity check (section 10) proves nothing wrote to the mount.
- [ ] Non-default storage paths (`DB_DATA_PATH`, `ASSETS_PATH`) work.
      **Verdict (WORK-040): ALREADY COVERED.** Checked:
      `TestProductionComposeSafety::test_persistent_paths_are_required_variables` (no default) and
      `test_bind_mounts_refuse_to_create_missing_paths`, and `make verify` runs the production file with
      non-default paths.
- [ ] Non-default `BIND_ADDRESS` works.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_bind_address_is_required_with_no_default` and
      `test_only_web_publishes_a_port`; `make verify` supplies a value.
- [ ] The migration container runs exactly once and gates the others — observed, not asserted.
      **Verdict (WORK-040): TEST WRITTEN.** `test_compose_safety.py::TestStartupOrdering`: the database is
      waited for until healthy, everything that reads the schema waits for the migration to succeed, the
      migration waits for nothing but the database and is a single instance, and the web container waits for
      the API.
- [ ] A worker that cannot reach the database waits rather than crash-looping.
      **Verdict (WORK-040): TEST WRITTEN.** `test_worker_startup.py`: a worker whose database is unreachable
      keeps trying for the whole window and reports why it stopped; one whose schema is not ready waits and
      converges without being restarted, and a shutdown request ends the wait promptly.
- [ ] The stack converges when the migration dependency condition is ignored (the K1 fallback).
      **Verdict (WORK-040): TEST WRITTEN.** The same `test_worker_startup.py::TestSchemaNotReadyYet`: workers
      converge by waiting for the schema even when the compose dependency condition is not honoured, which is
      the K1 fallback.
- [ ] `docker compose config` validation of the production file in CI.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `docker compose -f docker-compose.yml config -q` and
      the dev file's equivalent run in `.github/workflows/ci.yml` (lines 265 to 279), and in `make verify`.
- [ ] Image labels carry the expected version and revision.
      **Verdict (WORK-040): TEST WRITTEN.** `test_image_provenance.py`: the build arguments are declared
      inside the final stage that uses them, before the label that reads them; the release workflow builds
      both images with the version and commit and inspects the published labels afterwards. This is a static
      check of the wiring, not a built image.


---

## Added 2026-12-01 — from the 0.1.0 deployment

- [ ] **P1** An empty environment variable is treated as absent (`_empty_to_none`). This fixed a real startup
      failure — `${DATABASE_URL:-}` resolving to `""` — and is covered only indirectly.
      **Verdict (WORK-040): TEST WRITTEN.** `test_config.py::TestBlankValuesAreAbsentValues`, including that a
      blank `DATABASE_URL` no longer overrides the discrete variables (the original startup failure), and that
      a blank required password is reported as missing.
- [ ] **P2** `PUID`/`PGID` with values that do not exist in the image's `/etc/passwd`. Works, because nothing
      looks the user up by name; worth a test before anything starts doing so.
      **Verdict (WORK-040): DROPPED.** Nothing looks a user up by name, so there is no behaviour to defend;
      the entry says as much. `test_compose_safety.py::TestContainerUser` asserts PUID/PGID are honoured and
      defaulted, which is the part that can regress.
- [ ] **P2** The version-mismatch warning between web and API images. Still never exercised: a dev build
      reports `dev`, which the check deliberately excludes.
      **Verdict (WORK-040): TEST WRITTEN.** Same test as the W6 entry above, `settings-page.test.tsx::image
      version mismatch`.


---

## Added 2026-12-01 — release 0.2

The 0.2 work was built under the "minimal tests" direction. What exists: traversal safety (14 tests),
authentication including the route-enumeration guard (18), database role privileges asked of PostgreSQL
(8), and Compose safety (30). What does not:

- [ ] **P1** `trackledger/catalogue/scanner.py` has no unit tests at all. It was verified end to end
      against a fixture library and through the API, and the smoke gate exercises it on every release, but
      no test isolates its branches — incremental skip, revision reuse, missing-file marking, the commit
      batching boundary.
      **Verdict (WORK-040): TEST WRITTEN.** `test_scanner_branches.py`: `TestIncrementalScan`,
      `TestMissingFiles` (including that an unreadable directory is not an absent one, and coverage restored),
      `TestCancellation`, `TestCommitBoundary`, `TestPerFileIsolation`, `TestAwkwardFilenames`. Load-bearing
      behaviour checked by mutation (coverage rule, savepoint, cancellation).
- [ ] **P1** `trackledger/catalogue/observer.py` likewise. Verified by running it against real tagged,
      untagged and malformed MP3s; not unit tested. The `_positive_int` zero-is-not-None behaviour matters
      for CAT-04 and is untested.
      **Verdict (WORK-040): TEST WRITTEN.** `test_observer.py`: the hash and size read, a file that changes
      while being read is discarded, an unreadable file raises rather than returning a guess, and
      `TestZeroIsNotUnavailable` pins the `_positive_int` rule CAT-04 depends on.
- [ ] **P1** The artwork store's decompression-bomb path. The limit is set and Pillow's guard is enabled,
      but nothing asserts a bomb is actually refused.
      **Verdict (WORK-040): TEST WRITTEN.**
      `test_artwork_store.py::TestHostileImages::test_a_decompression_bomb_is_refused_not_decoded`, plus write
      failures and the size limit.
- [ ] **P1** Catalogue API filter/sort allowlisting is verified by hand (422 for `sort=evil`), not by test.
      **Verdict (WORK-040): TEST WRITTEN.** `test_catalogue_api.py::TestUserSuppliedNamesAreAllowlisted`: an
      unlisted sort, state, issue or format is a 422 on the file list and the selection endpoint (including an
      injection-shaped value, after which the table is intact), every listed sort is accepted in both
      directions, and a bad direction is refused.
- [ ] **P2** Frozen selection: no test that the ids returned match the ids a subsequent listing would show.
      **Verdict (WORK-040): TEST WRITTEN.**
      `test_catalogue_api.py::TestPagingBeyondOnePage::test_a_frozen_selection_holds_the_ids_a_listing_shows`,
      across a drill-down, a search and no filter at all.
- [ ] **P2** The Overview's four metric states. Only `not_analysed` and `ok` have been observed.
      **Verdict (WORK-040): TEST WRITTEN.** `frontend/tests/components/overview.test.tsx::MetricCard states`:
      a measured number, a measured zero (never rendered as "not analysed"), not analysed, in progress and not
      in this release, and that only an ok metric with something to show is clickable.
- [ ] **P2** Frontend: no component tests at all. Verified in a browser.
      **Verdict (WORK-040): ALREADY COVERED.** Stale: there are now 25 frontend test files under
      `frontend/tests`. The specific risks the entry stands for are judged in the 0.3 and 0.3.5 entries below.
- [ ] **P2** Scan cancellation mid-run, and resume after a worker restart.
      **Verdict (WORK-040): TEST WRITTEN.** `test_scanner_branches.py::TestCancellation` (cancel part-way,
      catalogue consistent, nothing marked missing, the next scan resumes and does not redo finished work).
      The worker-restart half is `test_job_queue_concurrency.py::TestLostWorker`.
- [ ] **P2** `ensure_roles` when a role exists with a different password (rotation).
      **Verdict (WORK-040): TEST WRITTEN.** `test_roles_integration.py::TestPasswordRotation`: after a
      rotation the old password stops authenticating and the new one works, and rotating one role leaves the
      other alone. Both restore the original password, because roles outlive every test.

## Added 2026-12-01 — release 0.2.2, library provisioning

The bug this release fixes was a **missing test of a first install**, not a missing unit test. Every
development stack had a library row inserted by hand, and the smoke gate *skipped* its catalogue section
when no library existed — so the one state that mattered was the one state nothing ever ran against. Both
halves are now covered:

- [x] ~~A clean deployment provisions a usable library with no manual SQL.~~ **Done** — a hard failure in
      `scripts/smoke-test.sh` §8, plus `test_library_provisioning.py::TestFirstInstall`, executed against an
      emptied dev stack.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_library_provisioning.py::TestFirstInstall`, and
      the gate's hard failure.
- [x] ~~Provisioning is idempotent, and changing the quarantine path retains the old location and does not
      cause the next scan to report present files as missing.~~ **Done** —
      `test_library_provisioning.py` (6 tests), including the `_`-as-LIKE-wildcard escaping.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `TestQuarantinePathChange` (previous location
      retained, files reclassified, `_` is not a wildcard) and `TestFirstInstall::test_is_idempotent`.
- [ ] **P1** No other gate in the suite is audited for this failure mode. A `SKIP` whose precondition should
      have been created by the deployment is a silent pass. `scripts/smoke-test.sh` still skips the fixture
      integrity check when the fixture directory is absent, and that one is defensible — the directory is a
      developer artefact, not a deployment product — but nothing distinguishes the two kinds of skip
      mechanically. Worth a convention: `skip_developer_only` versus `fail`.
      **Verdict (WORK-040): DROPPED.** The gate now has a single `SKIP` left (`smoke-test.sh` line 721, the
      fixture checksums when the fixture directory is absent), and that is the defensible developer-only one
      the entry itself accepts. A convention for one case is overhead. The test-suite analogue is handled by
      `TRACKLEDGER_REQUIRE_TEST_DATABASE` in CI. Editing the script is devops-owned.
- [ ] **P2** `ensure_library` when `TRACKLEDGER_MUSIC_DIR` changes. The warning path is implemented and
      logged but not tested; a changed mount point invalidates every catalogued relative path.
      **Verdict (WORK-040): TEST WRITTEN.** `test_library_provisioning.py::TestMountPointChange`: a changed
      music directory is updated and logged as a `library_root_changed` warning naming both paths, and an
      unchanged one says nothing.
- [ ] **P2** Reconciliation is not tested against a library row created by an earlier schema version, only
      against one `ensure_library` created itself.
      **Verdict (WORK-040): TEST WRITTEN.** `test_migration_with_data.py::TestLibraryFromAnEarlierSchema`: a
      row written at revision 0002 is reconciled, not duplicated.

## Added 2026-12-01 — release 0.2.3, first contact with a real library

Two releases in a row were broken by test data that was too well-behaved. The fixture library's tags were
written by this project, so nothing in it resembled a collection assembled by a dozen other programs. The
fixture `Various/windows-media-player-tags.mp3` now carries the two hazards that actually occurred.

- [x] ~~A file whose ID3 frames contain NUL, or whose tag values exceed their column, must not fail the
      scan.~~ **Done** — `test_catalogue_text.py` (13 tests) and `test_scanner_resilience.py` (4), plus a
      smoke-gate assertion. The resilience tests were confirmed to fail with the fix reverted.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_catalogue_text.py` and
      `test_scanner_resilience.py` exist and run in the suite.
- [ ] **P1** Filenames whose bytes are not valid UTF-8. Handled defensively, **never executed**: macOS
      enforces valid UTF-8 filenames, so the case cannot be built on the development machine. Needs a Linux
      container test that creates the file with raw bytes.
      **Verdict (WORK-040): TEST WRITTEN.** `test_scanner_branches.py::TestAwkwardFilenames`. The portable
      test asserts a name with undecodable bytes is catalogued under a storable name. The real-filesystem test
      (a file created with raw non-UTF-8 bytes) skips on macOS, which refuses to create one, so it has not run
      on this machine; I ran the traversal in a Linux container and it yielded `caf\udce9.mp3`. It runs in
      Linux CI.
- [ ] **P1** No test asserts that a savepoint rollback leaves no partial rows behind — the `File` row is
      created before the `FileTags` insert that fails, and the test checks the file is absent rather than
      that nothing else leaked.
      **Verdict (WORK-040): TEST WRITTEN.**
      `TestPerFileIsolation::test_a_failure_part_way_through_a_file_leaves_nothing_of_it_behind`: no partial
      rows for the failed file in any table, not just no `File` row.
- [ ] **P2** The scan `error` field truncates to five messages (`"; ".join(errors[:5])`). A library with
      thousands of bad files reports five and a count; nothing tests that boundary or says so in the UI.
      **Verdict (WORK-040): TEST WRITTEN.**
      `TestPerFileIsolation::test_only_the_first_five_messages_are_kept_but_every_failure_is_counted`. Whether
      the UI says the list is cut is a product question, reported rather than tested (see finding on the
      Overview's five-path list).
- [ ] **P2** No frontend test for the new failure rendering; verified in a browser against injected rows.
      **Verdict (WORK-040): TEST WRITTEN.** `overview.test.tsx::the last scan when it did not go cleanly`: the
      incomplete-coverage alert says no file was marked missing, the failed and missing counts show, and the
      unreadable-directory list stops at five of eight.
- [ ] **P2** Artwork with a description longer than `varchar(512)` is now fitted, but untested.
      **Verdict (WORK-040): TEST WRITTEN.** `test_scanner_branches.py::TestArtworkDescriptions`: a description
      longer than its column is fitted, not fatal.

### Not a test gap, but tracked with them

- [ ] **K9 — performance is unmeasured.** No 50,000-file benchmark exists. The PRD's 1 s p95 target is a
      target. This is the single largest unknown going into 0.3. 0.2.3 added a savepoint per file, which
      adds a round trip per file and is also unmeasured.
      **Verdict (WORK-040): DROPPED.** Not a test. A 50,000-file benchmark needs a library that cannot be
      committed (no real music in the repository) and would be a flaky timing assertion in CI. The owner's NAS
      acceptance is the measurement. Left to the product manager's K9 tracking.

---

## Added 2026-12-01 — release 0.2.4, the 0.2 closeout

### P1 — worth writing before 0.3

- [ ] **Configurable columns (CAT-09) are not built at all.** Filters, sorting, grouping and cross-page
      selection are. Choosing which columns the catalogue table shows is not, and no test asserts it,
      because there is nothing to assert. Carried into 0.3 as a UI item, not a test gap.
      **Verdict (WORK-040): ALREADY COVERED.** Built in 0.3.10 and now covered:
      `frontend/tests/components/catalogue-columns.test.tsx` and `frontend/tests/catalogue-columns.test.tsx`.
- [ ] **The browse endpoint is untested above one page.** Pagination over 50 groups is exercised by
      neither the suite nor the gate; the fixture library has two artists. A real library has thousands.
      **Verdict (WORK-040): TEST WRITTEN.** `test_catalogue_api.py::TestPagingBeyondOnePage`: walking every
      browse page shows each group exactly once, with the right total and page count; a page past the end is
      empty, not an error; walking the file list shows each file once.
- [ ] **`EXTENSION` is PostgreSQL-specific.** `substring(path, '\.([^./]+)$')` was verified against
      PostgreSQL 16 by hand and by the gate, but nothing pins the behaviour if the expression is edited.
      **Verdict (WORK-040): TEST WRITTEN.** `test_extension_expression.py`, which evaluates the production
      `EXTENSION` expression in PostgreSQL over a literal: case folded, a dot in a directory name is not an
      extension, no extension is NULL, a trailing dot is NULL.
- [ ] **Cancellation is tested at the queue and API boundaries, not through a running scan.** The worker's
      `should_stop()` is checked every 50 files and the synthetic job proves the loop honours it, but no
      test cancels a *library scan* mid-traversal and asserts the catalogue is left consistent.
      **Verdict (WORK-040): TEST WRITTEN.** `test_scanner_branches.py::TestCancellation` (a real scan
      cancelled part-way, run recorded as cancelled, nothing marked missing).
- [ ] **Retry does not deduplicate.** Clicking Retry twice on the same failed job enqueues two jobs. For a
      scan the second is refused by the "a scan is already running" check, so the exposure is limited to
      future job kinds. Untested either way.
      **Verdict (WORK-040): TEST WRITTEN.**
      `test_catalogue_api.py::TestJobControl::test_retrying_a_cancelled_scan_twice_never_leaves_two_scans_live`.
      **It found a defect:** a second Retry of the same job answers 200 and leaves two queued scans. It is a
      strict `xfail` that fails the moment the endpoint refuses or returns the existing job, and then the
      marker is to be removed. Reported to the backend developer.

### Closed by 0.2.4

- [x] The catalogue API had no tests of its own. `tests/test_catalogue_api.py` now covers the issue
      predicates, browsing, distribution and job control — 20 tests against a real PostgreSQL.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_catalogue_api.py` exists and is now
      substantially larger than 20 tests.

---

## Release 0.2.5 — native FLAC and M4A

### Closed by 0.2.5

- [x] ~~Formats other than MP3 were untested because none were supported.~~ **Done** —
      `tests/test_readers.py` covers all three formats against committed fixtures (40 tests),
      `tests/test_formats.py` covers the registry and its two copies (33 tests), and
      `tests/test_format_promotion.py` covers the upgrade, promotion, reader-version invalidation and
      idempotence against a real PostgreSQL (19 tests).
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_readers.py`, `test_formats.py` and
      `test_format_promotion.py` exist and run.
- [x] ~~Nothing asserted that a migration's duplicated extension lists agree with the application's.~~
      **Done** — `TestMigrationAgreesWithTheRegistry` parses the literals out of migration `0003` and
      compares them with the registry, because the migration cannot import the application and the copies
      would otherwise drift silently.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_formats.py::TestMigrationAgreesWithTheRegistry`.
- [x] ~~The upgrade path was only ever tested from an empty database.~~ **Done, by execution** — a real
      v0.2.4 stack was built and its populated database carried over. Recorded in `archive/PROGRESS.md` §1b.
      **Verdict (WORK-040): ALREADY COVERED.** Done by execution at the time. The suite equivalent is
      `test_format_promotion.py` (upgrade, promotion and idempotence against a real PostgreSQL) and, for a
      populated database across a migration, `test_migration_with_data.py`.
- [x] ~~A repeat scan was asserted not to duplicate rows, but not to *converge*.~~ **Done** —
      `test_a_refreshed_revision_converges` is what caught a re-read that would have recurred for ever.
      **Verdict (WORK-040): ALREADY COVERED.** Checked:
      `test_format_promotion.py::test_a_refreshed_revision_converges`; reinforced by
      `test_scanner_branches.py::TestPromotionIsInterrupted`, which ends with a third scan that has nothing
      left to do.

### P1 — worth writing before 0.3

- [ ] **No fixture has a FLAC `METADATA_BLOCK_PICTURE` comment.** The decoder for base64 artwork in a
      Vorbis comment is written, bounded and error-handled, and is exercised by no test: the committed
      FLAC fixtures carry real `PICTURE` blocks, which is what ffmpeg and every ordinary tagger write.
      Some taggers write the comment form, so the path is reachable on a real library.
      **Verdict (WORK-040): TEST WRITTEN.** `test_observer.py::TestFlacPictureComment`: the artwork is decoded
      and attributed to the comment, a comment that is not base64 costs the picture and not the file, base64
      that is not a picture block is recorded not raised, and a comment claiming more than the limit is
      refused before decoding.
- [ ] **Artwork larger than the 16 MB limit is untested for FLAC and M4A.** The limit is enforced in one
      shared helper, so MP3's coverage probably carries, but "probably" is the gap.
      **Verdict (WORK-040): TEST WRITTEN.** `test_observer.py::TestArtworkOverTheLimit` for M4A; for FLAC the
      limit is exercised through the comment path above. A FLAC PICTURE block itself cannot exceed 16 MiB,
      because the format caps a metadata block at 2^24 bytes, so there is nothing larger to test.
- [ ] **A 24-bit ALAC fixture does not exist.** Bit depth is asserted for 16-bit ALAC and for 16- and
      24-bit FLAC, so the ALAC path is tested at one depth only.
      **Verdict (WORK-040): TEST WRITTEN.** `test_alac_depth.py` builds 24-bit and 16-bit ALAC with ffmpeg in
      a temporary directory (skipped without ffmpeg) rather than adding a committed fixture, which would
      change every count the gate and the catalogue tests assert.
- [ ] **Uppercase `.M4A` is untested.** `.FLAC` has a fixture and a test; the registry is case-insensitive
      for all three, and only two of the three are proved by a real file.
      **Verdict (WORK-040): TEST WRITTEN.** `test_observer.py::TestUppercaseExtensions` (`.M4A` read as MP4,
      `.MP3` as MP3).
- [ ] **No test asserts the frontend's format column and bitrate caveat.** There are no frontend unit
      tests at all (a pre-existing gap); the API contract they consume is tested, the rendering is not.
      **Verdict (WORK-040): DROPPED.** The caveat is a Mantine `Tooltip` shown on hover; asserting it in jsdom
      tests the library's hover timing, not this project. The data it renders (`bitrate_source`, `lossless`)
      is tested on the backend in `test_readers.py`. The format column's presence and order is covered by
      `catalogue-columns.test.tsx`.
- [ ] **Promotion is untested with a cancelled scan.** A scan cancelled part-way through promoting should
      leave the remaining files still awaiting analysis and promote them on the next run. The mechanism
      makes this near-certain — promotion is decided per file — but it is not asserted.
      **Verdict (WORK-040): TEST WRITTEN.** `test_scanner_branches.py::TestPromotionIsInterrupted`: a scan
      cancelled half-way through promotion leaves the unreached files still waiting, the next scan promotes
      exactly the remainder without redoing the rest, and a third finds nothing to do.

### P2

- [ ] `readers/mp4.py` `_decode_freeform` returns `None` for a non-text data type; no fixture carries a
      freeform atom declaring a binary type, so the "recorded as opaque bytes with its size" path is
      covered by reading the code only.
      **Verdict (WORK-040): TEST WRITTEN.** `test_uncaptured_blocks.py::TestFreeformAtoms`: a binary atom is
      recorded with its byte count and not as text, UTF-16 is decoded, and an atom declaring UTF-8 but holding
      other bytes is not guessed at.
- [ ] FLAC `CUESHEET` and `APPLICATION` blocks are recorded as present-but-not-captured. The committed
      fixtures have neither, so only the `SEEKTABLE`/padding cases are exercised in practice.
      **Verdict (WORK-040): TEST WRITTEN.** `test_uncaptured_blocks.py::TestFlacBlocks`: a CUESHEET and an
      APPLICATION block are each recorded as present and not captured, and captured blocks are not listed as
      uncaptured. Built from a copy of a committed file.

---

## Release 0.2.6 — scan progress reporting

### Closed

- [x] ~~Nothing asserted what the Jobs page's live progress line actually says.~~ **Done** —
      `tests/test_scan_progress.py`, 9 tests. The line had been reporting added and unchanged only, so a
      0.2.5 promotion scan displayed `0 new` while reading 1,702 files. One of the tests compares the
      counters on `ScanProgress` against the ones the line reports, so a counter added to the first and
      not the second fails rather than going quiet — which is how the original defect happened.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_scan_progress.py`, including the test that
      compares `ScanProgress`'s counters with the ones the line reports.

### P2

- [ ] **The progress line is not asserted end to end.** The tests cover the builder; nothing checks that
      a running scan's `job.progress.stage` reaches the Jobs page carrying it. The smoke gate asserts a
      synthetic job reports checkpointed progress, but not its wording.
      **Verdict (WORK-040): TEST WRITTEN.** `test_scanner_branches.py::TestScanJobReportsItsProgress` runs the
      real scan handler with a recording `JobContext`: every checkpoint carries the wording, the counts match,
      and the job's result accounts for the whole library. The page that renders the stage is covered by
      `jobs.test.tsx`.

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
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `test_analysis_integration.py::TestCancellation`; and
      the scan equivalent is now `test_scanner_branches.py::TestCancellation`.
- [x] ~~Nothing asserts the frontend's format column and bitrate caveat.~~ **Partly done, by
      execution rather than by unit test.** The review interface was driven in a browser against the
      production-topology stack: the group drawer, the bitrate provenance tooltip, the overlapping-group
      refusal and the radio-edit classification were each observed. There are still no frontend unit
      tests — see below.
      **Verdict (WORK-040): ALREADY COVERED.** Its unit-testable remainder is judged under the 0.3 and 0.2.5
      entries (the provenance caveat is dropped, with the reason given there, and the score label and the
      refusal are tested).
- [x] ~~`library.mount_identity` is never populated.~~ **Done.** The worker records it at the start of a
      scan or analysis and verifies it before analysing; a mismatch fails the run with a message naming
      both identities. Asserted in `TestTheRunItself`.
      **Verdict (WORK-040): TEST WRITTEN.**
      `test_analysis_integration.py::TestTheRunItself::test_the_mount_identity_is_recorded` existed, but the
      mismatch it claimed was not asserted anywhere. `test_mount_identity.py` now covers it: first use
      records, the same identity passes, a different one stops the run naming both and how to recover without
      overwriting the record, an unreadable identity is neither a match nor a change.

### P1 — worth writing before 0.4

- [ ] **No frontend unit tests exist, and 0.3 roughly doubled the frontend.** The API contracts the
      Duplicates page consumes are tested; the rendering is not. The specific risks are the ones that
      carry meaning rather than layout: that a bitrate is never rendered without its provenance, that a
      text score is never labelled as audio similarity, and that a refusal's conflicting groups are
      shown. All three were verified in a browser once, which is not the same as being guarded.
      **Verdict (WORK-040): TEST WRITTEN.** `duplicates-meaning.test.tsx`: a tag score is labelled "tags
      match" and an acoustic one "audio similarity", never the reverse, and none is shown for a pair without a
      score; and a refused decision says nothing was changed and names each conflicting group with its reason.
      The third risk, bitrate provenance, is dropped under the 0.2.5 hover entry.
- [ ] **Scan cancellation mid-traversal is still untested.** Analysis cancellation now is; the scan's
      equivalent is the same mechanism and a different handler.
      **Verdict (WORK-040): TEST WRITTEN.** Same tests as the 0.2.4 entry,
      `test_scanner_branches.py::TestCancellation`.
- [ ] **The 50,000-row seeded-catalogue scale test is not written.** The plan called for one, asserting
      no quadratic pair enumeration and recording measured timing. What exists instead is the
      architectural guarantee — grouping is `GROUP BY`, candidate generation is blocked and capped, and
      a cap that fires is reported — plus measurements on a 50-file fixture library. **This is the
      largest gap in 0.3's verification**, and it is why no throughput figure is published. The owner's
      NAS acceptance is what will produce one.
      **Verdict (WORK-040): DROPPED.** No redistributable 50,000-row library exists, and a seeded one would
      measure timing, which is flaky in CI and says nothing about the NAS. The property that matters, no
      quadratic pair enumeration, is structural (grouping is `GROUP BY`, candidate blocks are capped) and the
      cap is now tested (see the oversized-block entry). The owner's NAS acceptance produces the figure.
- [ ] **Concurrency above one is untested.** `TRACKLEDGER_ANALYSIS_CONCURRENCY` defaults to 1 and the
      code path is sequential at that setting. Raising it is configuration nobody has exercised.
      **Verdict (WORK-040): DROPPED.** There is nothing to test: `TRACKLEDGER_ANALYSIS_CONCURRENCY` is
      declared in `config.py` and documented in `.env.example`, but nothing in `trackledger` reads it.
      Reported as a finding (a documented setting with no effect).
- [ ] **No test drives two workers against one library simultaneously.** The reservation's unique index
      is asserted by two sequential acquisitions, which proves the constraint but not the race it exists
      to settle.
      **Verdict (WORK-040): TEST WRITTEN.** `test_reservation_race.py` races six threads on separate
      connections: exactly one reservation is taken, every other caller gets `LibraryBusyError`, the database
      holds one live row, and the library is available again once the winner lets go.
- [ ] **Restart recovery mid-analysis is untested end to end.** A killed container's reservation is
      reclaimed and its evidence is committed in batches, both asserted in isolation; killing a worker
      part-way through a real run and restarting it is not.
      **Verdict (WORK-040): ALREADY COVERED.** Covered link by link: a killed worker's job is retried
      (`test_job_queue_concurrency.py::TestLostWorker`), a reservation with no job is reclaimed
      (`test_analysis_integration.py::test_a_reservation_with_no_job_is_reclaimed`), evidence is committed in
      batches and a second run computes nothing new. Killing a real process part-way needs the stack and is a
      gate matter.

### P2

- [ ] **MP4 edge cases are covered by the parser's own tests, not by files.** Multi-track audio, an
      encrypted track, a QuickTime version 1 or 2 sound entry and a `co64` chunk table are each refused
      or handled by code paths exercised through constructed input rather than a real fixture. Several
      cannot be synthesised without the thing being refused (**K10**).
      **Verdict (WORK-040): DROPPED.** Constructed-input tests are the right level: the entry itself records
      that these cases cannot be synthesised without the thing being refused (K10). A fixture would add
      nothing the parser tests do not.
- [ ] **A FLAC with an appended APEv2 tag has no fixture.** ID3v1 does; the APE path is covered by a
      synthetic byte-pattern test of the trailing-tag walk.
      **Verdict (WORK-040): TEST WRITTEN.** `test_uncaptured_blocks.py::TestTrailingApeTag` appends an APEv2
      tag to a copy of a committed FLAC and checks it is read as before, with the Vorbis comment still
      winning.
- [ ] **Oversized candidate blocks are tested by configuration, not by data.** The cap is asserted by
      lowering it, not by a fixture library containing a 500-file block of identically-titled tracks.
      **Verdict (WORK-040): TEST WRITTEN.** `test_analysis_integration.py::TestOversizedCandidateBlock`. The
      entry said the cap was tested by lowering it; no test did. With the cap at 1 a run now reports blocks
      capped and refuses to claim complete coverage, and an uncapped run claims it again.
- [ ] **Chromaprint's `-algorithm` variants are not compared.** Algorithm 2 is pinned; nothing asserts
      what happens if a future fpcalc changes its default, beyond the pin itself.
      **Verdict (WORK-040): TEST WRITTEN.** `test_fingerprint.py::TestAlgorithmIsPinned`: every invocation
      names `-algorithm` explicitly and the stored comparison domain says which, so a changed `fpcalc` default
      cannot alter fingerprints silently.
- [ ] **Inheritance suggestions for artwork are tested through the API, not through a group whose
      keeper genuinely lacks a cover and whose sibling has two of different sizes.**
      **Verdict (WORK-040): TEST WRITTEN.** `test_inheritance_artwork.py`: the larger of a sibling's two
      images is offered, the largest across siblings wins, a keeper that already has a cover is never offered
      another, no cover anywhere offers nothing, and undeclared dimensions are offered and said so.

### Not a test gap, but tracked with them

- **Analysis thresholds are tuned on synthetic fixtures and no accuracy is claimed beyond them.** The
  fixtures are a harder case than real music — every source is the same kind of signal — but they are
  not real music. Whether 0.85/0.80/5% is right for the owner's collection is a question only the
  collection can answer, which is why all three are configuration.
      **Verdict (WORK-040): DROPPED.** Not a test. Whether 0.85/0.80/5% suits the owner's collection can only
      be answered by that collection, which is why all three are configuration.
- **The backend image grew from 230 MB to 679 MB**, about 190 MB of which is a GPU filtering stack
  pulled in by FFmpeg's dependencies and never used. Recorded in
  [ADR-0016](adr/0016-ffmpeg-and-chromaprint-as-separate-programs.md) with the reversal path.
      **Verdict (WORK-040): DROPPED.** Not a test. A fact about the image, recorded with its reversal path in
      ADR-0016.

## Added 2026-12-02 — release 0.3.1, the library-resolution defect

The v0.3.0 release gate caught a defect that every local check had missed, and the way it was missed is
itself worth recording.

### P1

- [ ] **No test asserts that a deployment has exactly one library.** The fix makes resolution
      deterministic, so a second row no longer splits the application's view, but nothing fails loudly
      when one appears. A second library is misconfiguration, and the application now quietly works on
      the oldest. The gate asserts that endpoints *agree*; it does not assert there is only one to agree
      about.
      **Verdict (WORK-040): DROPPED.** Asserting that only one library exists would assert something the
      schema does not enforce, and the application deliberately works on the oldest. Making a second row fail
      loudly is a data-model decision for the principal architect. Resolution is deterministic and tested
      (`TestResolutionIsDeterministic`).
- [ ] **`docker compose down -v` does not give a fresh development database, and nothing says so.** The
      dev database is a bind mount at `./.scratch/postgres`, which `-v` does not touch. Three gate runs
      during this fix were believed to be against a clean deployment and were not: one failed on
      decisions left by an earlier run, which read as a defect in the fix. The database must be reset by
      removing that directory. A `make dev-reset` target, or a gate that refuses to start against a
      non-empty database, would have turned fifteen minutes of false diagnosis into an error message.
      **Verdict (WORK-040): DROPPED.** Not a test gap. `make stack-destroy` now says its data directories
      under `.scratch/` are left in place (Makefile line 91), which was the "nothing says so" half. A reset
      target, or a gate refusing a non-empty database, is a devops change.

### Not a test gap, but tracked with them

- **The dev stack's Postgres and the disposable test database both want port 55432.** Bringing the stack
  up takes the port the Makefile's `TRACKLEDGER_TEST_DATABASE_URL` points at, and the integration suite
  then connects to the stack's database under the wrong credentials and fails 280 tests with errors that
  say nothing about the cause. They need distinct default ports.
      **Verdict (WORK-040): DROPPED.** Not a test gap, and the port default is unchanged (both want 55432,
      Makefile line 16 and `compose.dev.yaml` line 104), so it still stands for devops. What is mitigated on
      the test side: a wrong password or database name is now reported as broken, not absent
      (`test_database_probe.py`), so it no longer surfaces as 280 unexplained errors.
- **A verified image is not a verified source tree.** One two-library gate run appeared to prove the fix
  worked when it had tested the previous image: `compose.dev.yaml` uses `trackledger-backend:dev`, which
  is not rebuilt by `up`. The conclusion was wrong in the safe direction that time — the run failed — but
  it could as easily have produced a false pass.
      **Verdict (WORK-040): DROPPED.** Not a test gap; a process lesson about rebuilding
      `trackledger-backend:dev`. Belongs with the devops engineer's dev workflow.

## Release 0.3.5 — docked player (WORK-002)

### P1

- [x] Local Chrome checks confirmed footer spacing and control hit targets at 320, 390, 768 and
      1440 pixels, plus drawer and queue interaction. The browser journey is outside CI.
      **Verdict (WORK-040): DROPPED.** Closed by a manual Chrome check, which stands as the record. Automating
      it needs a browser runner, which is a new dependency (REQ-038).
- [x] In a disposable copy of App.tsx, keying PlaybackProvider by page made the real navigation
      test fail the audio node identity assertion immediately on opening Catalogue.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `frontend/tests/playback/navigation.test.tsx` has the
      same-DOM-node-across-navigation test and a control that fails when the player sits inside the page
      switch.

### P2

- [ ] Sign-out clears the queue only observably up to the provider unmounting (a probe records it reaching 0);
      the queue is React state in the provider, so "gone after unmount" is structural rather than asserted.
      **Verdict (WORK-040): DROPPED.** Nothing more can be asserted from outside React. The queue is provider
      state, so "gone after unmount" is structural. What is observable, that the queue is empty by the time
      the provider unmounts, is asserted in `playback/session.test.tsx`.
- [ ] The `loading` status is reachable only through the pure reducer (`mediaState.test.ts`): through the UI
      a browser's `play()` with no data emits `waiting` straight after `play`, so a mounted test sees `buffering`.
      **Verdict (WORK-040): DROPPED.** Reducer-only by construction: through the UI a browser emits `waiting`
      straight after `play`, so the state cannot be reached. It is asserted at the reducer in
      `mediaState.test.ts`; adding a UI route to it would mean forcing an unreachable state.
- [x] Volume and mute changes passed in Chrome and in the mounted player test. WORK-006 covers dragging in jsdom and Chrome.
      **Verdict (WORK-040): ALREADY COVERED.** Checked: `frontend/tests/playback/player.test.tsx` (volume by
      keyboard, mute).

## Release 0.3.10 — sorting, columns, resets, badges (WORK-023, 032, 034, 035, 036)

### P1

- [ ] **Nothing automated shows a badge or a drawer row is not clipped or taller.** jsdom performs no layout, so
      the WORK-036 and WORK-034 criteria about clipping, wrapping and row height rest on browser measurements
      at 1440, 1024, 768 and 390 pixels. The suite proves the full label is in the DOM and that the shared theme
      is applied (`badge-labels.test.tsx`, with a control that fails without the theme). A real-browser
      journey (Playwright, TECHNICAL_ARCHITECTURE §11) is where a layout regression would be caught.
      **Verdict (WORK-040): CLOSED BY WORK-039.** Closed by WORK-039, not re-judged. The manual geometry check
      at 1440, 1024, 768 and 390 pixels is done; the automation half is dropped, citing REQ-038 (no browser
      runner).

### P2

- [ ] The theme's `Drawer` and `Modal` overrides (the footer offset, `src/theme.ts`) have no test. They were
      untested before the harness used the shared theme and still are; the harness now renders with them, so
      the existing 97 tests exercise them incidentally, but nothing asserts them. Pre-existing gap, recorded
      for the Product Manager.
      **Verdict (WORK-040): CLOSED BY WORK-039.** Closed by WORK-039, not re-judged: fully covered by
      `frontend/tests/components/theme-overrides.test.tsx`.
- [ ] A badge whose `meaning.label` is the empty string renders an empty pill: the pair card and the group
      drawer use `??`, which falls back for a missing or null label but not an empty one. Not covered, because
      the API never sends one today. If it ever should fall back, that is an implementation change first.
      **Verdict (WORK-040): DROPPED.** The API never sends an empty label, and a test would pin today's
      behaviour (an empty pill) as if it were wanted. If it should fall back, that is an implementation change
      first, as the entry says.
- [ ] `useTableSort` is tested only through the catalogue and jobs pages, not as a hook on its own.
      **Verdict (WORK-040): TEST WRITTEN.** `frontend/tests/components/table-sort-hook.test.tsx`: the starting
      column and direction, a new column starting descending, the active column flipping both ways,
      `toggleDirection`, and the reset callback firing on every change and never otherwise.
