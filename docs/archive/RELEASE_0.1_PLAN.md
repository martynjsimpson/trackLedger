# Release 0.1 — Foundation: Implementation Plan

**Status:** Proposed, awaiting owner review
**Scope:** Release 0.1 (Foundation / deployment proof) only. No 0.2+ functionality.
**Author:** Lead engineer (Claude)
**Date:** 2026-11-30

---

## 1. Environment survey (verified, not assumed)

Everything in this section was executed on this machine. Nothing here is inferred.

| Item | Result |
|---|---|
| Working directory | `/Users/martynsimpson/Dev/trackLedger` — contains only `PRD.md`, `TECHNICAL_ARCHITECTURE.md`. Not a git repository. |
| Remote repository | `martynjsimpson/trackLedger` — **empty** (`isEmpty: true`), public, no default branch, no commits, no tags, no releases, no licence. Nothing to preserve. |
| git | 2.39.5; `user.name` / `user.email` already configured globally. |
| gh CLI | 2.81.0, authenticated as `martynjsimpson`, scopes `gist, read:org, repo, workflow`. |
| Host platform | macOS 15.7.9, Apple Silicon (**arm64**). |
| Docker | Engine 29.8.1, daemon running, `linux/aarch64` native. Compose v5.5.1. Buildx v0.37.1 with `linux/amd64` emulation available. |
| Python available | 3.11, 3.14, 3.15 via Homebrew; `uv` 0.5.9 and `pyenv` present. `uv` can provision 3.13 (verified: installed CPython 3.13.1). |
| Node available | v25.9.0, npm 11.12.1. |
| Disk | 74 GiB free. |

### 1.1 Dependency compatibility — verified by execution

**Backend** — resolved and installed into a Python 3.13.1 virtualenv, all modules imported successfully:

```
fastapi 0.165.0 · sqlalchemy 2.1.9 · alembic 1.20.1 · psycopg 3.3.9 (binary)
pydantic 2.14.4 · pydantic-settings 2.16.3 · structlog 26.1.0 · uvicorn 0.55.0
pytest 9.2.0 · pytest-asyncio 1.5.0 · ruff 0.17.6 · mypy 2.4.1
```

The same set also resolves cleanly for Python 3.14 and 3.15, so the 3.13 choice is for conservatism, not necessity.

**Frontend** — installed, type-checked, built and tested successfully (React 19.3.1, Mantine 9.8.3, Vite 8.4.0, vitest 5.1.2, eslint 10.16.0, TypeScript 6.0.3). `tsc --noEmit` exit 0; `vite build` produced a bundle; `vitest run` passed.

**Base images** — all confirmed to publish `linux/amd64` **and** `linux/arm64` manifests: `python:3.13-slim-trixie`, `node:24-alpine`, `nginx:1.29-alpine`, `postgres:16`.

### 1.2 Design assumptions de-risked by experiment

Three assumptions that the architecture depends on were tested directly rather than assumed:

1. **Read-only mount detection without writing.** A container with `-v host:/music:ro` reports
   `ro,nosuid,nodev,relatime` for `/music` in `/proc/self/mountinfo`, and `rw,...` for an `:rw` bind of the
   same host directory. A write attempt to the `:ro` mount failed with `errno 30 (Read-only file system)`.
   → The production read-only check can be a **pure read of kernel mount flags**, requiring **zero write
   attempts against the real music library**. The EROFS assertion is reserved for CI against synthetic fixtures.
2. **Migration gating in Compose.** `depends_on: {migrate: {condition: service_completed_successfully}}`
   behaved correctly: the one-shot migration container ran to completion before the dependent service started.
3. **Unprivileged, read-only web container.** `nginx:1.29-alpine` ran as `uid=101`, with `read_only: true`,
   `cap_drop: [ALL]`, `no-new-privileges`, a `tmpfs` for `/tmp`, listening on 8080, serving content and passing
   a busybox-`wget` healthcheck.

---

## 2. Genuine issues found in the specifications

These are the only material problems found. Each has a proposed resolution; items marked **[APPROVAL]**
are deviations from the agreed architecture and should not be implemented without your agreement.

### 2.1 `DATABASE_URL` duplicates the database password **[APPROVAL]**

The Portainer environment contract (`TECHNICAL_ARCHITECTURE.md` §3.2) lists both `DB_PASSWORD` and
`DATABASE_URL`. That means the password exists in two Portainer variables that must be kept in step, and the
document itself flags that the user must URL-encode credentials inside the URL — a well-known source of
silent authentication failures with special characters.

**Proposal:** make discrete variables canonical (`DB_USER`, `DB_PASSWORD`, `DB_NAME`, with internal host `db`
fixed). The backend assembles the DSN itself with correct percent-encoding. `DATABASE_URL` remains supported
as an explicit override for anyone who needs it. Password then lives in exactly one variable.

### 2.2 Per-service least-privilege database roles **[APPROVAL]**

§3 calls for "separate least-privilege database roles/credentials per service". Doing this properly needs an
init script, role/grant management and a migration-time ownership model — and in 0.1 the only tables are a
deployment marker, a heartbeat table and a job queue.

**Proposal:** 0.1 ships a single application role, recorded as an ADR with an explicit follow-up to split
roles in 0.2 when the catalogue schema and auth arrive (that is when the API/worker privilege split becomes
meaningful). This is a deliberate, documented simplification, not an oversight.

### 2.3 Proving "persistent application storage is writable" when the API mounts it read-only

§3 mounts `ASSETS_PATH` as `:ro` on `api` and `:rw` on the workers, which is correct least-privilege. But the
assignment asks the status page to report persistent application storage accessibility — and the API cannot
demonstrate writability for a mount it holds read-only.

**Resolution (no deviation):** the **worker** performs the assets write probe (create, fsync, read back,
delete, inside a dedicated `.trackledger/` subdirectory) and records the outcome with its heartbeat. The API
reports the worker's recorded result plus its own read probe. The status page therefore shows a genuine
writability result, measured by the process that actually needs write access.

### 2.4 Compose feature support on the NAS is unverified

`service_completed_successfully` and long-form `create_host_path: false` are verified on Compose v5.5.1 here,
but the Compose version behind Portainer on DSM is unknown and is the single biggest deployment unknown.

**Resolution:** use the gating, but make `api` and the workers independently resilient — they wait for the
expected schema version at startup and report "migration pending" rather than crash-looping, so the stack
converges even if a dependency condition is ignored. I need your Portainer and Docker versions (see §7).

### 2.5 TypeScript 7 cannot be used with type-aware linting

Latest TypeScript is 7.0.2, but the only stable `typescript-eslint` (8.74.0) declares
`typescript >=4.8.4 <6.1.0`, and no stable release supports TS 7 yet.

**Decision (routine, no approval needed):** pin **TypeScript 6.0.3**, the newest version with supported
type-aware linting. Recorded as an ADR with a note to revisit when `typescript-eslint` ships TS 7 support.

### 2.6 Local Node version is outside vitest's supported range

Node v25.9.0 is installed; vitest 5 declares `^22.12.0 || ^24.0.0 || >=26.0.0`. It ran correctly in testing,
but it is an unsupported configuration.

**Decision:** standardise on **Node 24 LTS** in CI and the build container, with a committed `.nvmrc`. I will
ask you to install Node 24 locally, or you can rely on CI for frontend checks.

### 2.7 Cannot locally verify the amd64 production images natively

This machine is arm64; the production target is `linux/amd64`. Local verification will use natively built
images via `compose.dev.yaml`. The exact-image amd64 smoke test runs on amd64 GitHub runners. I can also run
an emulated amd64 smoke test locally on request — it works, but slowly. I will not describe an emulated
result as equivalent to the native one.

### 2.8 Minor notes (no action needed)

- GHCR requires lowercase paths while the repo is `trackLedger`; images will be hardcoded lowercase
  (`ghcr.io/martynjsimpson/trackledger-backend` / `-web`) rather than derived from `github.repository`.
- The one-shot `migrate` service must use `restart: "no"`, not `unless-stopped`, or it will loop forever.
- `BIND_ADDRESS` is required with no default, per spec. Documented with `0.0.0.0` as the all-interfaces value.

---

## 3. Architecture for 0.1

Six services, matching the agreed topology. **No executor service exists in this release.**

```
browser ──▶ web (nginx:8080, SPA + /api proxy)
                 │
                 ▼
            api (FastAPI/uvicorn:8000) ──────▶ db (postgres:16)
                                                  ▲   ▲
            analysis worker ──────────────────────┘   │
            metadata worker ──────────────────────────┘

            migrate (one-shot, alembic upgrade head) ─▶ db
```

| Service | Image | Music mount | Assets mount | Published port |
|---|---|---|---|---|
| `db` | `postgres:16` | — | — | none |
| `migrate` | backend | — | — | none |
| `api` | backend | `/music:ro` | `/assets:ro` | none |
| `analysis` | backend | `/music:ro` | `/assets:rw` | none |
| `metadata` | backend | — | `/assets:rw` | none |
| `web` | web | — | — | `${BIND_ADDRESS}:${WEB_PORT:-8080}:8080` |

Both workers run the same backend image with `trackledger worker --pool <name>`. All containers run non-root,
`cap_drop: [ALL]`, `no-new-privileges`, read-only root filesystem with explicit tmpfs where needed.

### 3.1 Minimal schema (0.1 only)

Four tables, one Alembic migration. Deliberately nothing resembling the catalogue schema.

- `deployment_marker` — id, created_at, version, notes. Proves persistence across container and stack recreation.
- `worker_heartbeat` — worker id, pool, hostname, last_seen_at, started_at, version, probe results (JSONB).
- `job` — id, kind, pool, state, payload, progress, attempts, lease_token, lease_expires_at, not_before,
  priority, error, timestamps. Durable queue per §5 of the architecture.
- `job_event` — append-only lifecycle log per job, so the UI can show a real lifecycle rather than a final state.

### 3.2 Status probes — all genuine runtime checks

Every indicator is computed per request. There are no hard-coded states, and "unknown" is a real,
displayable outcome.

| Indicator | How it is actually determined |
|---|---|
| Frontend availability | The page rendered; web image version read from `/version.json`. |
| Backend API connectivity | Live HTTP call from the browser through the nginx `/api` proxy. |
| PostgreSQL connectivity | `SELECT 1` plus server version, measured latency. |
| Migration status | Alembic current revision compared to the head bundled in the image. |
| Worker availability / heartbeat | Per-pool heartbeat rows with computed staleness age against a threshold. |
| Synthetic background job | A real job enqueued, claimed, checkpointed and completed by a worker; UI polls its lifecycle. |
| Music directory | Exists, readable, entry count, and the effective access mode (`read_only` / `read_write` / `unknown`) read from `/proc/self/mountinfo`. No writes attempted. Release 0.1 policy requires `read_only`. See ADR-0007. |
| Persistent app storage | Worker-recorded write/fsync/read-back/delete probe result, plus API read probe. |
| Version agreement | Web image version vs API image version; mismatch is surfaced as a warning. |

No absolute host paths, connection strings, credentials, or environment dumps appear in any response, log or
page. A test asserts the database password never appears in any API response or log line.

---

## 4. Work items

Each is independently testable with explicit acceptance criteria. Sequential unless noted.

### W1 — Repository foundation and version control
Initialise git on `main`; connect the existing empty remote; `.gitignore`, `.dockerignore`, `.editorconfig`,
`LICENSE`, `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `.env.example`, root `VERSION`, `docs/` with
ADR-0001 (language/tool versions) and `docs/PROGRESS.md`.
**AC:** remote connected without force-push or history rewrite; `git log` shows logical commits; `.env.example`
contains no real credentials; `VERSION` is the single source of truth for the release version.

### W2 — Backend skeleton, configuration and logging
`backend/pyproject.toml` with committed `uv.lock`; `trackledger` package; `config.py` (pydantic-settings);
structlog JSON logging with correlation IDs and secret redaction; `trackledger` CLI with `api`, `worker`,
`migrate` subcommands.
**AC:** `ruff` and `mypy` clean; missing required configuration fails fast with an actionable message; unit
tests prove the DSN password is redacted from logs and from exception text; `trackledger --help` works.

### W3 — Database models, migrations, persistence
SQLAlchemy 2 models for the four tables; Alembic wired to runtime config; one real migration.
**AC:** `alembic upgrade head` succeeds on an empty database; `downgrade base` then `upgrade head` succeeds;
`alembic check` reports no drift between models and migrations; integration tests run against real PostgreSQL.

### W4 — Durable job queue, worker and heartbeat
Claim via `SELECT ... FOR UPDATE SKIP LOCKED` with lease token and expiry; heartbeat; checkpointing; bounded
retry with jitter; cooperative cancellation at safe boundaries. One handler: `synthetic_noop` (bounded sleep
with progress checkpoints; touches no filesystem and no music). Worker CLI with `--pool`.
**AC:** integration tests prove two concurrent workers never double-claim the same job; a killed worker's job
is retried after lease expiry and completes; a completion presented with a stale lease token is rejected;
heartbeat freshness is observable; cancellation takes effect at a safe boundary.

### W5 — API: health, readiness, system status, job control
`GET /api/v1/health` (liveness, no DB), `GET /api/v1/ready` (DB + schema gate, 503 when not ready),
`GET /api/v1/system/status` (all probes in §3.2), `POST /api/v1/system/jobs/synthetic`, `GET /api/v1/jobs/{id}`.
Structured errors with correlation IDs. No filesystem-mutation endpoints exist.
**AC:** unit and integration tests cover healthy, degraded and failing paths for every probe; `/status`
degrades rather than returning 500 when the database is down; `/ready` returns 503 when migrations are
pending; a leak test asserts no secret appears in any response or log; worker-absent state is reported
truthfully.

### W6 — Frontend: Coming Soon page with genuine system status
Vite + React 19 + TypeScript 6 + Mantine 9; TanStack Query polling with backoff; light/dark; relative `/api`
calls only; non-colour-only status indicators; synthetic job trigger with live lifecycle display; version
agreement warning.
**AC:** `tsc` and `eslint` clean; vitest unit tests cover healthy/degraded/unknown/error status rendering;
production build emits a static bundle with no compiled-in hostname or port; keyboard reachable with text
labels alongside colour.

### W7 — Containers and local development stack
`backend/Dockerfile` (multi-stage uv build, non-root, read-only-rootfs friendly); `frontend/Dockerfile`
(Node 24 build → unprivileged `nginx:1.29-alpine` on 8080 with `/api` proxy); `.dockerignore` files;
`compose.dev.yaml` with build overrides and a synthetic read-only fixture mount.
**AC:** `docker compose -f compose.dev.yaml up --wait` brings every service healthy locally; migrations run
exactly once; the status page reports all checks genuinely passing; containers report a non-zero UID; no
published ports besides web (and the dev-only database port).

### W8 — Production Compose and Portainer contract
Root `docker-compose.yml`: GHCR images only, no `build:`, health-gated dependencies, one-shot migration with
`restart: "no"`, absolute bind mounts with `create_host_path: false`, music strictly `:ro`, only the web port
published, restart policies per spec.
**AC:** `docker compose config` validates against a sample environment; non-default `WEB_PORT` and
`BIND_ADDRESS` work; non-default storage paths work; data survives `down` followed by `up` on the same host
paths; a test parses the Compose file and asserts no service mounts music read-write and no executor service
exists.

### W9 — CI workflow
`.github/workflows/ci.yml` on pull requests and pushes to `main`: backend lint/type/test with a PostgreSQL
service; frontend lint/type/test/build; migration up/down/check; Compose validation; dependency and security
checks (`pip-audit`, `npm audit`); dev-stack container smoke test. Least-privilege `permissions`, concurrency
cancellation, third-party actions pinned to commit SHAs.
**AC:** CI passes on the branch; each gate demonstrably fails when its subject is broken; no publishing
credentials are available to pull-request runs.

### W10 — Release workflow and `make verify`
`.github/workflows/release.yml` on `v*` tags: validate stable `vX.Y.Z` and that it matches `VERSION`; run CI
gates; buildx build both images for `linux/amd64` with `push: false, load: true`; run the mandatory
exact-image smoke gate using the production Compose topology with a CI override (`pull_policy: never`) —
real migrations, health, web→API routing, worker heartbeat, synthetic job, persistence across container
replacement, and read-only fixture byte-integrity; always collect logs and tear down; then push **the same
images without rebuilding** with `X.Y.Z`, `X.Y`, `X` and `sha-<short>` tags; verify registry digests for both;
generate SBOMs from the tested local images; create the GitHub release with generated notes, digests, SBOMs
and deployment instructions. Plus a documented `make verify` running the equivalent local checks.
**AC:** a failing smoke gate prevents publication; no rebuild occurs between smoke test and push; `make verify`
runs the same checks locally and is wired in as a release gate.

### W11 — Documentation
README covering purpose and current limitations, local development, running, testing, `make verify`, building
and publishing a release, Portainer Git-stack deployment (copy-and-paste ready), a complete environment
variable reference (required/default/purpose/example), changing the published port, NAS music and storage
paths, health and status interpretation, troubleshooting, upgrade and rollback, and backup/restore for
PostgreSQL and assets. ADRs and a runbook under `docs/`. Implemented vs roadmap clearly separated.
**AC:** the environment reference matches the code exactly; no real credentials or actual NAS paths committed;
deployment instructions are followable without reference to this conversation.

### W12 — Safety and security tests
Automated proof that: the synthetic music fixture is read-only (EROFS) and its bytes are unchanged before and
after a full stack run; no service in the production Compose file mounts music writable; no execution worker
exists; no API endpoint mutates the filesystem; secrets never appear in responses or logs; containers run
non-root with dropped capabilities.
**AC:** these tests run in both CI and the release smoke gate; they fail if a writable music mount is
introduced. The real music library is never used in any test.

### W13 — NAS acceptance (human gate — yours, not mine)
Guide deployment through Portainer's Git repository stack, verify every 0.1 acceptance criterion on the actual
NAS, and record the results in `docs/PROGRESS.md`. **Release 0.1 is not complete until you confirm this.**

### Sequence

```
W1 → W2 → W3 → W4 → W5 → W6 → W7 → W8 → (W9 ∥ W12) → W10 → W11 → W13
```

`docs/PROGRESS.md` is updated as each work item closes, recording completed work, outstanding tasks,
architectural decisions, known issues and actual test results — so another agent can resume without this
conversation.

---

## 5. Version control conventions

- Default branch `main`. Work on `feat/…`, `fix/…`, `chore/…`, `docs/…`, `ci/…` branches; merge via pull
  request so CI gates every change.
- Conventional Commits (`feat:`, `fix:`, `chore:`, `docs:`, `ci:`, `test:`, `build:`, `refactor:`).
- SemVer. Root `VERSION` is the single source of truth; CI asserts the pushed tag matches it. Release tags are
  `vX.Y.Z`; prereleases are out of scope until an explicit policy exists.
- Image tags: `X.Y.Z`, `X.Y`, `X`, `sha-<short>`. Production deployments pin an explicit version, never `latest`.
- No force-pushes, no history rewriting, no visibility changes. Nothing is pushed to the remote until you approve.

---

## 6. Explicitly out of scope for 0.1

Not implemented, and no speculative abstractions built for them: library scanning or cataloguing, ID3 reading
or writing, audio fingerprinting or analysis, duplicate detection, external metadata providers, artwork
retrieval, file organisation/movement/deletion, AI or LLM integration, authentication (0.2), any production
filesystem write capability, and any execution worker.

---

## 7. Owner decisions

### 7.1 Confirmed 2026-11-30

| # | Decision | Outcome |
|---|---|---|
| 1 | Project licence | **Apache-2.0** — matches the PRD recommendation; compatible with all verified dependencies. |
| 2 | GHCR package visibility | **Public** — Portainer pulls with no registry credentials on the NAS. Requires one manual package-visibility step after the first release. |
| 3 | Database credential contract (deviation §2.1) | **Approved.** `DB_USER` / `DB_PASSWORD` / `DB_NAME` are canonical; the backend assembles the DSN with correct percent-encoding. `DATABASE_URL` is honoured as an explicit override. To be recorded as an ADR. |
| 4 | Database roles (deviation §2.2) | **Approved.** A single application role in 0.1, with per-service least-privilege roles deferred to 0.2. To be recorded as an ADR with an explicit follow-up. |

### 7.2 Still outstanding

**Needed before W8 (production Compose) is finalised — not blocking W1–W7**

- **Portainer version** and **Docker / Compose version** on the DS1621+. Portainer → Settings shows its
  version; `docker version` over SSH, or the Container Manager / Docker package version in DSM. This
  determines whether `service_completed_successfully` and `create_host_path: false` can be relied upon, or
  whether the startup-convergence fallback in §2.4 has to carry the load alone.

**Needed only at deployment time (W13)**

- Intended absolute host paths for PostgreSQL data, assets and the music library.
- The NAS LAN IP, or the bind address appropriate to your reverse-proxy topology.
- The published web port to use — a non-default port is itself an acceptance criterion.

---

## 7.3 Owner clarification, 2026-11-30 — library access mode

Received after this plan was approved, and incorporated.

Release 0.1 must still deploy with the music library strictly read-only, and that remains a mandatory
acceptance criterion. What changed is the *modelling*: the application must not be architected on the
assumption that the library is always read-only. A read/write deployment becomes an opt-in in a future
release, **read-only remains a permanently supported mode**, and the application should eventually detect and
report effective library access and refuse execution when write access is unavailable.

No 0.1 scope changes. No write access or execution functionality is implemented. The effect on this plan:

- The music mount check reports a detected access mode (`read_only` / `read_write` / `unknown`) rather than a
  boolean pass/fail, with the release-scoped policy applied separately. Recorded as
  [ADR-0007](../adr/0007-library-access-mode-detection.md).
- The detection mechanism already chosen in [ADR-0005](../adr/0005-read-only-mount-verification.md) is unchanged,
  and is in fact what the eventual "detect and report effective library access" capability needs. A
  write-probe design would have had to be discarded once writable mounts became legitimate.
- Schema choices that keep this cheap were already made for other reasons and are now also justified by this:
  the `job` table stores pool and state as text columns with `CHECK` constraints rather than native
  PostgreSQL enums, so adding an `execution` pool, or the `paused` states execution needs, is a one-line
  migration.
- Documentation no longer states read-only as a permanent property of the system. README, SECURITY.md and
  CONTRIBUTING.md were corrected.

---

## 8. What I will not claim

- No test will be reported as passing unless it has actually been executed and I have seen it pass.
- CI success will not be presented as proof of NAS deployability.
- Emulated amd64 results will not be presented as native amd64 results.
- Release 0.1 will not be described as accepted until you confirm a successful deployment on your NAS.
