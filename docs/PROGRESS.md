# TrackLedger development progress

**Current release:** 0.1.1 | **Specifications:** PRD v0.7, architecture v0.3
**Status:** Release 0.1 **complete, released and accepted**. Planning release 0.2 (catalogue)
**Last updated:** 2026-12-01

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
3. [`adr/`](adr/) — decisions taken, including deviations. **Read ADR-0005, 0007 and 0008 before touching
   anything to do with mounts or container users.**
4. [`../CONTRIBUTING.md`](../CONTRIBUTING.md) — the safety rules are not optional.
5. [`TEST_DEBT.md`](TEST_DEBT.md) — what is deliberately untested, now prioritised.
6. [`RELEASE_0.1_PLAN.md`](RELEASE_0.1_PLAN.md) — the plan 0.1 was built to. Historical; §7 below is the
   authoritative record of what was delivered.

**Scope discipline:** release 0.1 performs no music processing. Do not implement 0.2+ functionality without
an agreed plan.

---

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
   [ADR-0008](adr/0008-configurable-container-uid-gid.md).
8. **`/health` must never touch a dependency.** It is the container health check; failing it during a
   database outage turns a recoverable outage into a restart loop.
9. **Migrations import only SQLAlchemy, never `trackledger`.** A migration is history and must survive
   refactors. A test asserts this.
10. **The music probe never writes.** It reads kernel mount flags. A probe that writes to prove it cannot
    write succeeds precisely when the mount is misconfigured.

---

## 5. Architectural decisions

| ADR | Decision | Deviation? |
|---|---|---|
| [0001](adr/0001-toolchain-and-runtime-versions.md) | Python 3.13, Node 24 LTS, TypeScript 6.0.3, PostgreSQL 16 | No |
| [0002](adr/0002-apache-2-licence.md) | Apache-2.0 licence | No |
| [0003](adr/0003-database-credential-contract.md) | Discrete `DB_*` canonical, `DATABASE_URL` an override | **Yes** — owner approved |
| [0004](adr/0004-single-database-role-in-0-1.md) | Single application database role in 0.1 | **Yes** — owner approved |
| [0005](adr/0005-read-only-mount-verification.md) | Read-only mount verified via kernel flags, never by writing | No |
| [0006](adr/0006-synchronous-database-access.md) | Synchronous SQLAlchemy throughout | No |
| [0007](adr/0007-library-access-mode-detection.md) | Library access is a detected mode, not a fixed assumption | No |
| [0008](adr/0008-configurable-container-uid-gid.md) | Configurable container UID/GID (`PUID`/`PGID`) | No |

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
| ~~K3~~ | ~~Audio dependencies for 0.2–0.6 untested on Python 3.13~~ | **Resolved 2026-12-01** for 0.2: mutagen 1.48.1 and pillow 13.0.0 install and import on Python 3.13.1. Essentia (0.6) remains untested under K4 |
| K4 | Essentia (AGPL-3.0) and FFmpeg build licensing vs Apache-2.0 | Open. Neither is a dependency yet; assess before 0.3 and 0.6 |
| K5 | Owner's host paths, bind address and port | Resolved at deployment |
| K6 | **GHCR package visibility not confirmed.** An anonymous manifest request returns 404, which is what GHCR returns for a private package. The NAS pull succeeded, so either the packages are public and the probe is misleading, or Portainer holds registry credentials | **Open — needs the owner to check** `github.com/users/martynjsimpson/packages`. If private, either make them public or document registry authentication |
| K7 | `make verify` fails rather than skips when the test database URL is set but unreachable | Open, P1 in `TEST_DEBT.md` |
| K8 | Per-service least-privilege database roles deferred to 0.2 | Open, required for 0.2 ([ADR-0004](adr/0004-single-database-role-in-0-1.md)) |

---

## 9. Outstanding technical debt

| # | Debt | Due | Source |
|---|---|---|---|
| D1 | Per-service database roles. One role is shared, so **the API can execute DDL** | **0.2 — required** | [ADR-0004](adr/0004-single-database-role-in-0-1.md) |
| D2 | TypeScript pinned to 6.0.3 pending `typescript-eslint` support for 7 | When upstream ships | [ADR-0001](adr/0001-toolchain-and-runtime-versions.md) |
| D3 | Docker secrets instead of environment variables for the database password | Unscheduled | [ADR-0003](adr/0003-database-credential-contract.md) |
| D4 | `linux/arm64` image publication | Post-0.1 | Specification §3.1 |
| ~~D5~~ | ~~`TECHNICAL_ARCHITECTURE.md` §3.2 documents `DATABASE_URL` as required~~ | **Resolved 2026-12-01** — specification v0.3 now describes it as an optional override citing ADR-0003 | [ADR-0003](adr/0003-database-credential-contract.md) |
| D6 | Test debt, now prioritised | Ongoing | [`TEST_DEBT.md`](TEST_DEBT.md) |

---

## 10. Release history

| Version | Date | Notes |
|---|---|---|
| 0.1.0 | 2026-12-01 | Foundation release. Deployed and accepted on the owner's DS1621+ |
| 0.1.1 | 2026-12-01 | **Released.** Deployment fixes formalised (`PUID`/`PGID`), documentation completed, safety gate failure path verified, test debt triaged. No functional change to the application |

## 11. Specifications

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
