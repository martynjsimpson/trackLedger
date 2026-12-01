# TrackLedger development progress

**Current release:** 0.1.0 — Foundation / deployment proof
**Status:** In development — work items W1–W5 complete, W6 next
**Last updated:** 2026-11-30

> This document is the durable record of project state. It is maintained so that a developer or agent
> arriving with no knowledge of previous conversations can resume work from it alone. Keep it current as each
> work item closes: completed work, outstanding tasks, architectural decisions, known issues, and **actual**
> test results.
>
> Rule for this file: record what was *verified by execution*, and mark anything unverified as unverified.
> Do not record an expected result as an observed one.

---

## 1. Where to start if you are new here

1. Read [`PRD.md`](../PRD.md) — behavioural requirements. Authoritative.
2. Read [`TECHNICAL_ARCHITECTURE.md`](../TECHNICAL_ARCHITECTURE.md) — implementation baseline. Authoritative.
3. Read [`RELEASE_0.1_PLAN.md`](RELEASE_0.1_PLAN.md) — the agreed plan for this release, with the work item
   breakdown (W1–W13) and acceptance criteria referenced throughout this document.
4. Read [`adr/`](adr/) — decisions taken, including deviations from the specifications.
5. Read [`../CONTRIBUTING.md`](../CONTRIBUTING.md) — **the safety rules are not optional.**
6. Check §3 below for the current work item, and §6 for known issues.

**Scope discipline:** release 0.1 is an infrastructure and deployment milestone. It performs no music
processing of any kind. Do not implement release 0.2+ functionality, even where it looks trivial. The
exclusion list is in §7.

---

## 2. Release 0.1 work items

| # | Work item | Status |
|---|---|---|
| W1 | Repository foundation and version control | ✅ **Complete** |
| W2 | Backend skeleton, configuration and logging | ✅ **Complete** |
| W3 | Database models, migrations, persistence | ✅ **Complete** |
| W4 | Durable job queue, worker and heartbeat | ✅ **Complete** |
| W5 | API: health, readiness, system status, job control | ✅ **Complete** |
| W6 | Frontend: Coming Soon page with genuine system status | ⬜ Next |
| W7 | Containers and local development stack | ⬜ Not started |
| W8 | Production Compose and Portainer contract | ⬜ Not started |
| W9 | CI workflow | ⬜ Not started |
| W10 | Release workflow and `make verify` | ⬜ Not started |
| W11 | Documentation | ⬜ Not started |
| W12 | Safety and security tests | ⬜ Not started |
| W13 | NAS acceptance — **human gate, owner only** | ⬜ Not started |

Full acceptance criteria for each: [`RELEASE_0.1_PLAN.md`](RELEASE_0.1_PLAN.md) §4.

---

## 3. Current state

### W1 — Repository foundation ✅ Complete

Delivered:

- Git repository initialised on `main`. **Remote connected but nothing pushed** — the owner's approval is
  required before the initial push.
- Apache-2.0 `LICENSE` (canonical text, fetched verbatim) and `NOTICE`.
- `.gitignore`, root `.dockerignore`, `.editorconfig`.
- `VERSION` (`0.1.0`), `.python-version` (`3.13`), `.nvmrc` (`24`).
- `.env.example` — complete variable template, no real credentials.
- `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `fixtures/README.md`.
- `docs/adr/` with ADRs 0001–0005 and a template; `docs/RELEASE_0.1_PLAN.md`; this file.

**Verified by execution:**

- Ignore rules behave correctly, checked with `git add --dry-run`: `.env.example` and `fixtures/music/*.mp3`
  are addable; a stray root `test.mp3` and a `music/` directory are refused.
- No email address or real LAN IP appears in any committed document (grep over all public docs). The only
  addresses present are the specification's own illustrative examples.

**Found and fixed during W1:** the initial `.gitignore` used an unanchored `music/` pattern, which matched
`fixtures/music`. Because git cannot re-include files beneath an excluded directory, the `!fixtures/**`
negation was silently ineffective and synthetic fixtures could not have been committed. Anchored to
`/music/`. This is why the rules are now verified by test rather than by reading.

### W2 — Backend skeleton, configuration and logging ✅ Complete

On branch `feat/w2-backend-skeleton`. Delivered:

- `backend/pyproject.toml` with committed `uv.lock`; ruff, mypy (strict) and pytest configuration.
- `trackledger/config.py` — environment-only configuration, fail-fast validation, DSN assembly per
  [ADR-0003](adr/0003-database-credential-contract.md).
- `trackledger/redaction.py` — two-layer secret redaction.
- `trackledger/logging.py` — structured UTC logging, stdlib loggers routed through structlog.
- `trackledger/cli.py` — command dispatcher with `config-check`.
- `backend/README.md`, and [ADR-0006](adr/0006-synchronous-database-access.md).

**Verified by execution** (see §9 for the recorded results): ruff, ruff format, mypy strict and pytest all
clean, 97 tests passing at 97% branch coverage, and the CLI exercised by hand for all three exit paths.

Two design points worth knowing before touching this code:

1. **Redaction is centralised deliberately.** The realistic way a credential reaches a log is not a careless
   `logger.info(password)` — it is a `psycopg` connection error embedding the whole DSN, raised by the
   driver and logged by SQLAlchemy, never passing through this project's logger at all. That is why the
   stdlib root logger is routed through structlog and why redaction is the last processor before rendering.
   A test asserts exactly this path (`test_redacts_output_from_foreign_stdlib_loggers`).
2. **No stub subcommands.** `api`, `worker` and `migrate` do not exist yet, and a test asserts they do not.
   They are added by W5, W4 and W3 respectively, when they do something.

### W3 — Database models, migrations, persistence ✅ Complete

Four tables, one migration, the schema-version readiness gate, and the `migrate` CLI subcommand.
All acceptance criteria verified against real PostgreSQL 16.16 (see §9).

| Module | Purpose |
|---|---|
| `persistence/base.py` | Declarative base, constraint naming convention, `UtcDateTime` |
| `persistence/models.py` | `deployment_marker`, `worker_heartbeat`, `job`, `job_event` |
| `persistence/engine.py` | Engine, session scope, `ping`, `server_version` |
| `persistence/schema.py` | `expected_head`, `current_revision`, `migration_status` |
| `persistence/markers.py` | Installation identity — the persistence proof |
| `migrate.py` | Wait-for-database, apply, report status |
| `migrations/` | Alembic env and revision `0001`, **inside the package** |

Things worth knowing before changing this code:

1. **Alembic lives inside the package** (`trackledger/migrations/`), not at `backend/alembic/`, so it ships
   in the wheel and is present in the container whatever the working directory. The CLI resolves it relative
   to the module.
2. **Migrations import only SQLAlchemy, never `trackledger`.** A `render_item` hook renders the custom
   `UtcDateTime` as `sa.DateTime(timezone=True)`. A migration is history: it must keep working after the
   module it was generated against is refactored away. A test asserts this.
3. **`env.py` honours an explicitly configured URL** before falling back to application configuration. This
   lets migrations be driven against a specific database without a full application configuration.
4. **Pool and state are text with `CHECK` constraints, not native enums**, so release 0.7 can add an
   `execution` pool and the `paused` states in a one-line migration.
5. **`migrate` refuses to run when the database is at an unknown revision.** That means a rollback to an
   older image against a newer schema, where `upgrade head` would succeed having done nothing while the
   application queried columns it believes exist. Exit code 4.

### W4 — Durable job queue, worker and heartbeat ✅ Complete

| Module | Purpose |
|---|---|
| `jobs/queue.py` | Claim, lease fencing, checkpoint, complete, fail, retry, reap, cancel, heartbeat |
| `jobs/worker.py` | Worker loop, schema gate, heartbeat, maintenance, graceful shutdown |
| `jobs/handlers.py` | `synthetic_noop` and the handler registry |
| `jobs/probes.py` | Assets write probe and music mount access-mode detection |

Things worth knowing before changing this code:

1. **Lease fencing is the load-bearing property.** Every worker write — checkpoint, renewal, completion,
   failure — is conditional on its lease token still being current. A worker can lose its lease without
   knowing, another worker retries and finishes the job, and an unfenced write would overwrite the retry's
   result. Failure here is silent, not visible.
2. **`_fenced_update` takes an explicit mapping, not `**kwargs`.** It previously took keyword arguments, so a
   caller clearing `lease_token` collided with the function's own parameter of that name. mypy caught it.
   Do not revert that signature.
3. **Transactions never span a job's work.** Claim commits, the handler runs outside any transaction, each
   checkpoint is its own short transaction. `TECHNICAL_ARCHITECTURE.md` §5 forbids otherwise.
4. **The worker waits for the schema rather than exiting.** This is the mitigation for known issue K1: the
   stack converges even if the NAS's Portainer ignores the Compose dependency condition.
5. **The assets write probe lives in the worker, not the API.** The API mounts assets read-only by design,
   so it cannot demonstrate writability. The worker records the result with its heartbeat.
6. **The music probe never writes.** It reports a detected access mode from kernel mount flags
   ([ADR-0007](adr/0007-library-access-mode-detection.md)). A test asserts it creates and modifies nothing.

### W5 — API: health, readiness, system status, job control ✅ Complete

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/health` | Liveness; touches no dependency |
| `GET /api/v1/ready` | 503 until database reachable **and** schema current |
| `GET /api/v1/system/status` | Every probe, computed per request |
| `POST /api/v1/system/jobs/synthetic` | Enqueue the synthetic no-op job |
| `GET /api/v1/jobs/{id}` | State plus full lifecycle history |
| `GET /api/v1/jobs` | Recent jobs |
| `GET /api/v1/version` | Backend image version |

Things worth knowing before changing this code:

1. **Dependencies must stay in `api/deps.py` at module level.** The package uses
   `from __future__ import annotations`, so FastAPI resolves annotations against the *module* namespace. A
   dependency alias defined inside a function is invisible, and FastAPI silently degrades the parameter to a
   query parameter. This actually happened: every `POST /system/jobs/synthetic` failed with
   "query.session: Field required" until it was moved. The file carries a comment saying so.
2. **`/health` must never touch a dependency.** It is the container health check. A liveness probe that
   fails during a database outage turns a recoverable outage into a restart loop.
3. **Status checks report failure, never raise it.** A 500 from the status endpoint tells an operator
   nothing. `unknown` ranks above `ok` in aggregation, deliberately.
4. **Release policy lives in `api/status.py`, detection in `jobs/probes.py`.** `REQUIRED_MUSIC_ACCESS` is
   the only thing that changes when a writable deployment becomes legitimate
   ([ADR-0007](adr/0007-library-access-mode-detection.md)).
5. **No tests.** See [`TEST_DEBT.md`](TEST_DEBT.md) for the full list of untested paths.

### W6 — Frontend: Coming Soon page with genuine system status — next

Not started. Scope and acceptance criteria: [`RELEASE_0.1_PLAN.md`](RELEASE_0.1_PLAN.md) §4, W6.

Consumes `GET /api/v1/system/status` and the job endpoints. Must use relative `/api` paths only, so no
hostname or port is compiled into the bundle. Status indicators must not rely on colour alone, and must be
able to render `unknown` as a distinct state rather than collapsing it into a pass or a failure.

---

## 4. Architectural decisions

| ADR | Decision | Deviation? |
|---|---|---|
| [0001](adr/0001-toolchain-and-runtime-versions.md) | Python 3.13, Node 24 LTS, TypeScript 6.0.3, PostgreSQL 16 | No |
| [0002](adr/0002-apache-2-licence.md) | Apache-2.0 licence | No |
| [0003](adr/0003-database-credential-contract.md) | Discrete `DB_*` variables canonical, `DATABASE_URL` an override | **Yes** — owner approved |
| [0004](adr/0004-single-database-role-in-0-1.md) | Single application database role in 0.1 | **Yes** — owner approved |
| [0005](adr/0005-read-only-mount-verification.md) | Read-only mount verified via kernel mount flags, never by writing | No |
| [0006](adr/0006-synchronous-database-access.md) | Synchronous SQLAlchemy throughout | No |
| [0007](adr/0007-library-access-mode-detection.md) | Library access is a detected mode, not a fixed assumption | No |

### Owner decisions, confirmed 2026-11-30

| Decision | Outcome |
|---|---|
| Licence | Apache-2.0 |
| GHCR package visibility | **Public** — no registry credentials needed on the NAS; requires one manual package-visibility step after the first release |
| Database credential contract | Discrete variables canonical ([ADR-0003](adr/0003-database-credential-contract.md)) |
| Database roles | Single role in 0.1 ([ADR-0004](adr/0004-single-database-role-in-0-1.md)) |

### Owner direction, 2026-11-30 — library access mode

Received mid-development and incorporated. **No 0.1 scope change.**

Release 0.1 must still deploy with the music library strictly read-only, and that remains a mandatory
acceptance criterion. But the application must **not** be architected on the assumption that the library is
always read-only:

- A read/write deployment becomes an opt-in in a future release, for controlled execution of approved actions.
- **Read-only remains a permanently supported operational mode.** Discovery, analysis, enrichment,
  reconciliation, planning and approval must all work without write access, permanently. No feature may
  *require* write access to function.
- The application should eventually detect and report effective library access, and refuse execution when
  write access is unavailable.

Consequence for the design, recorded in [ADR-0007](adr/0007-library-access-mode-detection.md): the music
mount check reports a detected access mode (`read_only` / `read_write` / `unknown`) with the release-scoped
policy applied separately, rather than a boolean pass/fail that would encode read-only as a system invariant.
The detection mechanism from [ADR-0005](adr/0005-read-only-mount-verification.md) is unchanged and is what the
eventual capability needs.

Still not implemented in 0.1, and not to be: write access, execution, any policy engine or enable flag.

### Target environment, as reported by the owner

| | |
|---|---|
| NAS | Synology DS1621+ (x86-64) |
| Orchestration | Portainer Community Edition 2.45.3 LTS |
| Deployment mechanism | Portainer Git repository stack, root `docker-compose.yml` |
| Target platform | `linux/amd64` |

---

## 5. Verified environment facts

Established by execution on 2026-11-30. See
[`RELEASE_0.1_PLAN.md`](RELEASE_0.1_PLAN.md) §1 for the full survey.

### Development machine

macOS 15.7.9, **arm64**. Docker Engine 29.8.1 (`linux/aarch64` native, `linux/amd64` via emulation), Compose
v5.5.1, Buildx v0.37.1. git 2.39.5. `gh` 2.81.0 authenticated as `martynjsimpson`. `uv` 0.5.9. Node v25.9.0
installed — **note: outside vitest's supported range; use Node 24.**

### Dependency versions, installed and exercised

Backend on Python 3.13.1: fastapi 0.165.0, sqlalchemy 2.1.9, alembic 1.20.1, psycopg 3.3.9, pydantic 2.14.4,
pydantic-settings 2.16.3, structlog 26.1.0, uvicorn 0.55.0, pytest 9.2.0, ruff 0.17.6, mypy 2.4.1.

Frontend: react 19.3.1, @mantine/core 9.8.3, vite 8.4.0, typescript 6.0.3, typescript-eslint 8.74.0,
eslint 10.16.0, vitest 5.1.2. `tsc --noEmit` exit 0, `vite build` succeeded, `vitest run` passed.

Base images, all with `linux/amd64` + `linux/arm64`: `python:3.13-slim-trixie`, `node:24-alpine`,
`nginx:1.29-alpine`, `postgres:16`.

### Design assumptions tested before being relied upon

| Assumption | Result |
|---|---|
| A `:ro` bind mount reports `ro` in `/proc/self/mountinfo` | **Confirmed.** `ro,nosuid,nodev,relatime` vs `rw,...` for a `:rw` bind of the same host directory. Write to the `:ro` mount failed with `errno 30 (EROFS)`. |
| `depends_on: {condition: service_completed_successfully}` gates on a one-shot container | **Confirmed** on Compose v5.5.1. Not yet verified on the NAS. |
| `nginx:1.29-alpine` runs unprivileged with a read-only root filesystem | **Confirmed.** `uid=101`, `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges`, tmpfs `/tmp`, serving and health-checking on port 8080 via busybox `wget`. |

---

## 5a. Testing approach from 2026-11-30

**Owner direction:** do not over-focus on test coverage for now; the priority is getting a working stack up.
Missing tests are recorded as one-liners in [`TEST_DEBT.md`](TEST_DEBT.md) to return to later.

Applied from W4 onward. Two things this does *not* change:

- The safety tests listed under "Must not be deferred" in [`TEST_DEBT.md`](TEST_DEBT.md) remain mandatory
  before release 0.1 is accepted — read-only mount enforcement, no writable music mount in Compose, no
  execution worker, no secret exposure. Their failure cost is damage to a 20,000-file library, not a bug
  report.
- Results recorded in §9 remain **executed** results only. Writing fewer tests does not mean reporting
  unverified ones.

The largest known gap is concurrency testing of the job queue: two workers racing for one job, and a killed
worker's job being retried. Single-threaded tests cannot demonstrate either.

## 6. Known issues and open questions

| # | Issue | Impact | Status |
|---|---|---|---|
| K1 | Compose feature support behind Portainer 2.45.3 on DSM is unverified — specifically `service_completed_successfully` and `create_host_path: false` | Could prevent the production stack starting cleanly | **Open.** Mitigation designed: API and workers wait for the expected schema version at startup and report "migration pending" rather than crash-looping, so the stack converges even if the dependency condition is ignored. Resolve in W8; confirm in W13. |
| K2 | The amd64 production images cannot be natively verified on the arm64 development machine | Local verification is not equivalent to the release gate | **Accepted.** Local verification uses natively built images; the exact-image amd64 smoke test runs on amd64 CI runners (W10). Emulated amd64 results will not be presented as native results. |
| K3 | Audio dependencies for releases 0.2–0.6 (Mutagen, Chromaprint, possibly Essentia) are untested on Python 3.13 | Could force an interpreter change later | **Open.** Not required for 0.1. Address in 0.2 planning. See [ADR-0001](adr/0001-toolchain-and-runtime-versions.md). |
| K4 | Essentia is AGPL-3.0 and FFmpeg's licence depends on build configuration; both are incompatible or conditionally incompatible with Apache-2.0 distribution | Could constrain audio analysis library choice | **Open.** Neither is a dependency of 0.1. Assess before 0.3 and 0.6. See [ADR-0002](adr/0002-apache-2-licence.md). |
| K5 | Owner's intended host paths, LAN bind address and published web port are not yet known | Needed only to deploy | **Open.** Required at W13. A non-default port is itself an acceptance criterion. |

---

## 7. Explicitly out of scope for release 0.1

Not implemented, and **no speculative abstractions built in anticipation**:

library scanning or cataloguing · ID3 metadata reading or writing · audio fingerprinting or analysis ·
duplicate detection · external metadata providers (MusicBrainz, AcoustID, Cover Art Archive) · artwork
retrieval · file organisation, movement, renaming or deletion · policy simulation · action queue · AI or LLM
integration · authentication (release 0.2) · any production filesystem write capability · any execution worker

---

## 8. Outstanding technical debt

Carried deliberately, with the release that must address it.

| # | Debt | Due | Source |
|---|---|---|---|
| D1 | Per-service least-privilege database roles. In 0.1 a single role is shared by migrations, API and workers, so **the API can execute DDL**. | **0.2** — required, not aspirational | [ADR-0004](adr/0004-single-database-role-in-0-1.md) |
| D2 | TypeScript pinned to 6.0.3 because no stable `typescript-eslint` supports TypeScript 7 | Revisit when upstream support ships | [ADR-0001](adr/0001-toolchain-and-runtime-versions.md) |
| D3 | Docker secrets, or another supported secret mechanism, in place of environment variables for the database password | Not scheduled; depends on Portainer capability | [ADR-0003](adr/0003-database-credential-contract.md) §Option C |
| D4 | `linux/arm64` image publication, after dependency and runtime testing | Post-0.1, per `TECHNICAL_ARCHITECTURE.md` §3.1 | Specification |
| D5 | `TECHNICAL_ARCHITECTURE.md` §3.2 still documents `DATABASE_URL` as required; superseded by ADR-0003 | At the next specification revision | [ADR-0003](adr/0003-database-credential-contract.md) |

---

## 9. Test results

No application code exists yet, so there is no test suite to report. This section records **actual executed
results** from each work item as it completes, and must not be filled in with expectations.

| Work item | Suite | Result | Date |
|---|---|---|---|
| W1 | Ignore-rule verification (`git add --dry-run`) | ✅ Passed — fixtures addable, stray audio and `music/` refused | 2026-11-30 |
| W1 | Secret and private-data scan of committed documents | ✅ Passed — no email addresses or real LAN IPs | 2026-11-30 |
| W2 | `ruff check` and `ruff format --check` | ✅ Passed — clean, 13 files | 2026-11-30 |
| W2 | `mypy` strict | ✅ Passed — no issues in 12 source files | 2026-11-30 |
| W2 | `pytest` | ✅ **97 passed**, 0 failed. Branch coverage 97% (config 98%, logging 94%, redaction 100%, cli 96%) | 2026-11-30 |
| W2 | CLI exercised by hand | ✅ `--version` prints 0.1.0; `config-check` with no credentials exits 2 naming `DB_PASSWORD`; with an awkward password exits 0 with the password absent and host/port/database still shown | 2026-11-30 |
| W3 | `ruff check` / `ruff format --check` | ✅ Passed — clean | 2026-11-30 |
| W3 | `mypy` strict | ✅ Passed — no issues in 25 source files | 2026-11-30 |
| W3 | `pytest` (unit + integration) | ✅ **209 passed**, 0 failed. Branch coverage 93%. 36 integration tests ran against real PostgreSQL 16.16 | 2026-11-30 |
| W3 | `alembic upgrade head` on empty database | ✅ Creates `deployment_marker`, `job`, `job_event`, `worker_heartbeat` + `alembic_version` | 2026-11-30 |
| W3 | `alembic check` (model/migration drift) | ✅ "No new upgrade operations detected" | 2026-11-30 |
| W3 | `downgrade base` → `upgrade head` | ✅ Repeatable; schema fully removed then rebuilt | 2026-11-30 |
| W3 | `trackledger migrate` | ✅ Exit 0; re-run idempotent with **same** installation id and created_at | 2026-11-30 |
| W3 | `trackledger migrate --status` | ✅ Exit 6 `not_initialised` on empty DB; exit 0 `up_to_date` after | 2026-11-30 |
| W3 | Singleton marker constraint | ✅ Second row refused by `uq_deployment_marker_singleton` | 2026-11-30 |
| W3 | Integration tests with no database | ✅ Skip with an actionable message naming `make dev-db` | 2026-11-30 |
| W4 | `ruff` / `ruff format` / `mypy` strict | ✅ Passed — clean, 31 source files | 2026-11-30 |
| W4 | `pytest` | ✅ **241 passed**, 0 failed. Coverage 85% | 2026-11-30 |
| W4 | Worker as a real OS process | ✅ Waited for schema, claimed, completed a synthetic job in 0.95s, exited cleanly on `SIGTERM` with its heartbeat row removed | 2026-11-30 |
| W4 | Stale lease token on completion | ✅ Rejected; job left in `running`, result discarded | 2026-11-30 |
| W4 | Expired lease | ✅ Requeued with backoff; failed once attempts exhausted | 2026-11-30 |
| W4 | Music probe writes nothing | ✅ Directory contents byte-identical before and after | 2026-11-30 |
| W5 | `ruff` / `mypy` strict | ✅ Passed — clean, 36 source files | 2026-11-30 |
| W5 | `pytest` (pre-existing suite) | ✅ **242 passed** — no new tests written for W5 by direction | 2026-11-30 |
| W5 | Real stack: API + 2 workers + PostgreSQL | ✅ `/health` alive; `/ready` 200 `revision=0001` | 2026-11-30 |
| W5 | `/system/status` against the live stack | ✅ database ok (2.7 ms), migrations ok, workers ok (both pools, 1.2 s heartbeat age), installation ok, assets ok via worker write probe, music_mount **unknown** — correct on macOS, which has no `/proc/self/mountinfo` | 2026-11-30 |
| W5 | Synthetic job through the API | ✅ `queued` → `running` 0/4 → 2/4 → 3/4 → `succeeded` 4/4; events `enqueued`/`claimed`/`succeeded` | 2026-11-30 |
| W5 | Error handling | ✅ 404 unknown job with structured body + correlation ID; 422 for `steps=9999`; 422 for `pool=execution` | 2026-11-30 |
| W5 | Credential leak check | ✅ `devpass` appears 0 times in API and worker logs, and the status response redacts the DSN | 2026-11-30 |

### Notable test coverage in W2

Worth knowing these exist, because they encode requirements rather than implementation detail:

| Test | What it protects |
|---|---|
| `test_redacts_output_from_foreign_stdlib_loggers` | A DSN logged by SQLAlchemy, never touching our logger — the realistic credential leak path |
| `test_redacts_secrets_inside_exception_tracebacks` | A password surviving in an expanded traceback |
| `test_redact_url_works_without_the_password_being_registered` | Structural redaction of a `DATABASE_URL` override this process never registered |
| `test_replaces_longer_secrets_first` | An overlapping shorter secret leaving a partial value behind |
| `test_round_trips_every_awkward_character` | The percent-encoding that ADR-0003 exists for |
| `test_rejects_lease_shorter_than_heartbeat_interval` | A configuration that would retry jobs while they are still running |
| `test_lists_only_the_release_0_1_worker_pools` | An `execution` pool appearing before release 0.7 |
| `test_does_not_yet_expose_unimplemented_commands` | Stub subcommands creeping in |

### Notable test coverage in W3

| Test | What it protects |
|---|---|
| `test_refuses_when_the_database_is_ahead` | Migrating on top of a newer schema, where `upgrade head` succeeds having done nothing |
| `test_is_idempotent_and_preserves_the_original_identity` | The marker minting a new id on restart, which would make it prove nothing |
| `test_no_drift_between_models_and_migrations` | A model change shipped without a migration |
| `test_migrations_do_not_import_application_code` | A migration breaking when the module it referenced is refactored |
| `test_history_has_exactly_one_head` | A branched history making `upgrade head` ambiguous |
| `test_rejects_a_half_set_lease` | Broken lease fencing, which would let a stale worker commit results |
| `test_defines_only_the_four_expected_tables` | Release 0.2 catalogue schema creeping in |
| `test_rejects_an_unknown_pool` | An `execution` pool appearing before release 0.7 |
| `test_claim_index_is_actually_partial` | The claim index silently spanning all job history |
| `test_naive_datetimes_are_refused_by_the_column_type` | Timestamps meaning different instants depending on who wrote them |

---

## 10. Release 0.1 acceptance criteria

Tracked verbatim against `PRD.md` §8.1 and the owner's assignment. **None may be marked met on expectation.**

| Criterion | Status |
|---|---|
| Local repository correctly connected to the existing GitHub repository | ⬜ Remote configured; **push awaiting owner approval** |
| Codebase appropriately structured and documented | ⬜ In progress — backend foundation done (W2) |
| All required automated tests pass | ⬜ Partial — 209 backend tests passing (93% coverage), including 36 against real PostgreSQL; no API or frontend suites yet |
| Local development stack operates successfully | ⬜ W7 |
| CI runs successfully in GitHub Actions | ⬜ W9 |
| Versioned release workflow succeeds | ⬜ W10 |
| Production images available in GHCR | ⬜ W10 |
| Production stack deploys via Portainer Git repository deployment | ⬜ W13 |
| Frontend reports genuine system connectivity | ⬜ W6 |
| Backend, database and workers communicate successfully | ⬜ W5, W7 |
| Synthetic background job completes successfully | ⬜ W4, W5 |
| Database migrations execute correctly | ✅ Verified locally against PostgreSQL 16.16 — **not yet verified on the NAS** (W13) |
| Persistent data survives container replacement and stack recreation | ⬜ W8, W13 |
| Non-default host ports and storage paths work | ⬜ W8, W13 |
| Music directory remains strictly read-only | ⬜ W12, W13 |
| No release 0.2 or later functionality implemented | ✅ Holding — nothing implemented yet |
| **Owner has successfully deployed and validated on the actual Synology NAS** | ⬜ **Human gate — owner confirmation only** |

The final criterion is the owner's to confirm. It must not be claimed on the basis of CI results, local
testing, or anything else. CI success is not evidence of NAS deployability.
