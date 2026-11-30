# TrackLedger development progress

**Current release:** 0.1.0 — Foundation / deployment proof
**Status:** In development — work item W1 complete, W2 next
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
| W2 | Backend skeleton, configuration and logging | ⬜ Next |
| W3 | Database models, migrations, persistence | ⬜ Not started |
| W4 | Durable job queue, worker and heartbeat | ⬜ Not started |
| W5 | API: health, readiness, system status, job control | ⬜ Not started |
| W6 | Frontend: Coming Soon page with genuine system status | ⬜ Not started |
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

### W2 — Backend skeleton — next

Not started. Scope and acceptance criteria: [`RELEASE_0.1_PLAN.md`](RELEASE_0.1_PLAN.md) §4, W2.

Must deliver the DSN assembly and redaction behaviour specified in
[ADR-0003](adr/0003-database-credential-contract.md), with the tests that ADR's Verification section names.

---

## 4. Architectural decisions

| ADR | Decision | Deviation? |
|---|---|---|
| [0001](adr/0001-toolchain-and-runtime-versions.md) | Python 3.13, Node 24 LTS, TypeScript 6.0.3, PostgreSQL 16 | No |
| [0002](adr/0002-apache-2-licence.md) | Apache-2.0 licence | No |
| [0003](adr/0003-database-credential-contract.md) | Discrete `DB_*` variables canonical, `DATABASE_URL` an override | **Yes** — owner approved |
| [0004](adr/0004-single-database-role-in-0-1.md) | Single application database role in 0.1 | **Yes** — owner approved |
| [0005](adr/0005-read-only-mount-verification.md) | Read-only mount verified via kernel mount flags, never by writing | No |

### Owner decisions, confirmed 2026-11-30

| Decision | Outcome |
|---|---|
| Licence | Apache-2.0 |
| GHCR package visibility | **Public** — no registry credentials needed on the NAS; requires one manual package-visibility step after the first release |
| Database credential contract | Discrete variables canonical ([ADR-0003](adr/0003-database-credential-contract.md)) |
| Database roles | Single role in 0.1 ([ADR-0004](adr/0004-single-database-role-in-0-1.md)) |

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

---

## 10. Release 0.1 acceptance criteria

Tracked verbatim against `PRD.md` §8.1 and the owner's assignment. **None may be marked met on expectation.**

| Criterion | Status |
|---|---|
| Local repository correctly connected to the existing GitHub repository | ⬜ Remote configured; **push awaiting owner approval** |
| Codebase appropriately structured and documented | ⬜ In progress |
| All required automated tests pass | ⬜ No suite yet |
| Local development stack operates successfully | ⬜ W7 |
| CI runs successfully in GitHub Actions | ⬜ W9 |
| Versioned release workflow succeeds | ⬜ W10 |
| Production images available in GHCR | ⬜ W10 |
| Production stack deploys via Portainer Git repository deployment | ⬜ W13 |
| Frontend reports genuine system connectivity | ⬜ W6 |
| Backend, database and workers communicate successfully | ⬜ W5, W7 |
| Synthetic background job completes successfully | ⬜ W4, W5 |
| Database migrations execute correctly | ⬜ W3 |
| Persistent data survives container replacement and stack recreation | ⬜ W8, W13 |
| Non-default host ports and storage paths work | ⬜ W8, W13 |
| Music directory remains strictly read-only | ⬜ W12, W13 |
| No release 0.2 or later functionality implemented | ✅ Holding — nothing implemented yet |
| **Owner has successfully deployed and validated on the actual Synology NAS** | ⬜ **Human gate — owner confirmation only** |

The final criterion is the owner's to confirm. It must not be claimed on the basis of CI results, local
testing, or anything else. CI success is not evidence of NAS deployability.
