# Test debt

Tests that are **not** written, recorded deliberately so they can be picked up later.

**Why this file exists.** From 2026-11-30 the owner's direction is to prioritise getting a working stack up
over test coverage. Gaps are logged here as one-liners rather than closed as they appear. This keeps the
omissions visible instead of letting them become invisible absences nobody remembers.

**How to use it.** When you write one of these, delete the line. When you knowingly skip a test, add one.
Keep entries to a single line. Group by work item.

**Scope limit.** This file is for *coverage* debt. It is not a place to defer a test that a safety
requirement depends on. Anything in the "Must not be deferred" section below stays mandatory regardless of
this direction, because the cost of being wrong is damage to the owner's library rather than a bug report.

---

## Must not be deferred

These are required before release 0.1 is accepted, whatever the coverage priority:

- [x] ~~W12: writes to the synthetic music fixture mount fail with `EROFS`, and fixture bytes are unchanged
      before and after a full stack run.~~ **Done** — `scripts/smoke-test.sh` §4 and §7, run by CI and by the
      release gate, which additionally probes `api` and `analysis` directly for `EROFS`.
- [x] ~~W12: no service in `docker-compose.yml` mounts the music library writable.~~ **Done** —
      `backend/tests/test_compose_safety.py`.
- [x] ~~W12: no `execution` worker service exists in the production Compose file.~~ **Done** — same file.
- [ ] W12: no API endpoint mutates the filesystem.
- [ ] W12: the database password appears in no API response, log line, or status payload.
- [ ] W12: containers run as a non-root user with capabilities dropped.
- [ ] W10: the release smoke gate fails, and publication is prevented, when any check fails. The gate is
      written and passes locally; its *failure* path has not been exercised.

---

## W2 — Configuration, logging, CLI

- [ ] `logging.py`: the `console` renderer's colour selection when attached to a TTY (lines 68, 76).
- [ ] `logging.py`: redaction depth limit actually caps recursion on a deeply nested structure.
- [ ] `config.py`: `settings_as_json` output shape is asserted only indirectly, through the CLI.
- [ ] `cli.py`: `__main__` entry path (line 181) is not exercised.

## W3 — Database, migrations, persistence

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

## W4 — Job queue, worker, heartbeat

These are the ones most worth coming back to. The queue's correctness claims are concurrency claims, and
concurrency bugs do not show up in single-threaded tests.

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

## Known gap: `make verify` needs the dev database running

Integration tests **error** rather than skip when `TRACKLEDGER_TEST_DATABASE_URL` is set but nothing is
listening — the skip guard only covers the variable being unset. Run `make dev-db` first. Worth fixing so the
guard checks reachability, not just configuration.

## W5 — API

**No automated tests were written for W5 at all.** Per the owner's direction of 2026-11-30, the API was
verified by running the real stack and exercising every endpoint by hand; those results are recorded in
`PROGRESS.md` §9. Everything below is therefore outstanding.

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

## W6 — Frontend

**No automated tests were written.** Verified by running the real stack and driving the page in a browser;
results in `PROGRESS.md` §9. `tsc --noEmit`, `eslint` and `vite build` all pass, so type and lint errors are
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

## W7/W8 — Containers and Compose

Verified manually against the running dev stack (results in `PROGRESS.md` §9), but **not automated**. These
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
