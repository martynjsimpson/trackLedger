# TrackLedger development progress

**Current release:** 0.2.4 | **Specifications:** PRD v0.7, architecture v0.3
**Status:** Release 0.1 accepted. Release 0.2 (catalogue) **feature-complete against the PRD, awaiting
NAS acceptance** — 0.2.4 is the closeout release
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
11. **A gate that skips when its precondition is absent tests nothing.** The smoke gate skipped the
    catalogue section when no library was configured, which is exactly the state a fresh deployment is in —
    so 0.2.0 and 0.2.1 both shipped unable to scan anything. Absent preconditions that *should* have been
    created by the deployment are failures, not skips. See
    [ADR-0011](adr/0011-library-provisioned-from-configuration.md).
12. **Real tag text is not storable text, and one bad file must not cost the scan.** A `PRIV` frame with
    a UTF-16 payload gives mutagen a frame *key* containing NUL, which PostgreSQL refuses; a sixty-value
    genre overruns `varchar(256)`. Both raise `DataError`, which is not `OSError`, so before 0.2.3 they
    escaped the per-file handler and discarded the uncommitted batch. Every file is now written inside its
    own savepoint. See [ADR-0012](adr/0012-real-world-text-is-not-storable-text.md).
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
    [ADR-0013](adr/0013-issue-counts-are-about-audio.md).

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
| [0001](adr/0001-toolchain-and-runtime-versions.md) | Python 3.13, Node 24 LTS, TypeScript 6.0.3, PostgreSQL 16 | No |
| [0002](adr/0002-apache-2-licence.md) | Apache-2.0 licence | No |
| [0003](adr/0003-database-credential-contract.md) | Discrete `DB_*` canonical, `DATABASE_URL` an override | **Yes** — owner approved |
| [0004](adr/0004-single-database-role-in-0-1.md) | Single application database role in 0.1 | **Yes** — owner approved |
| [0005](adr/0005-read-only-mount-verification.md) | Read-only mount verified via kernel flags, never by writing | No |
| [0006](adr/0006-synchronous-database-access.md) | Synchronous SQLAlchemy throughout | No |
| [0007](adr/0007-library-access-mode-detection.md) | Library access is a detected mode, not a fixed assumption | No |
| [0008](adr/0008-configurable-container-uid-gid.md) | Configurable container UID/GID (`PUID`/`PGID`) | No |
| [0009](adr/0009-no-ffmpeg-in-release-0-2.md) | No FFmpeg in release 0.2 | **Yes** — owner approved |
| [0010](adr/0010-technical-properties-on-the-revision.md) | Technical properties on the revision, not a separate analysis table | Minor — see the ADR |
| [0011](adr/0011-library-provisioned-from-configuration.md) | The library is provisioned from configuration by the migration task | No |
| [0012](adr/0012-real-world-text-is-not-storable-text.md) | Real-world tag text is cleaned and fitted; each file is isolated in a savepoint | No |
| [0013](adr/0013-issue-counts-are-about-audio.md) | Issue counts are about audio; files that are not audio get their own tile and filter | No |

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
| ~~K3~~ | ~~Audio dependencies untested on Python 3.13~~ | **Resolved for 0.2**: mutagen 1.48.1 and pillow 13.0.0 verified in production use. Essentia (0.6) remains untested under K4 |
| K9 | **0.2 performance is unmeasured.** No 50,000-file benchmark has been run | Open. Measure at V13 on the owner's hardware |
| K4 | Essentia (AGPL-3.0) and FFmpeg build licensing vs Apache-2.0 | Open. Neither is a dependency yet; assess before 0.3 and 0.6 |
| K5 | Owner's host paths, bind address and port | Resolved at deployment |
| K6 | **GHCR package visibility not confirmed.** An anonymous manifest request returns 404, which is what GHCR returns for a private package. The NAS pull succeeded, so either the packages are public and the probe is misleading, or Portainer holds registry credentials | **Open — needs the owner to check** `github.com/users/martynjsimpson/packages`. If private, either make them public or document registry authentication |
| K7 | `make verify` fails rather than skips when the test database URL is set but unreachable | Open, P1 in `TEST_DEBT.md` |
| ~~K8~~ | ~~Per-service least-privilege database roles~~ | **Resolved in 0.2** |

---

## 9. Outstanding technical debt

| # | Debt | Due | Source |
|---|---|---|---|
| ~~D1~~ | ~~Per-service database roles~~ | **Resolved in 0.2 (V1)** — three roles, enforced by PostgreSQL | [ADR-0004](adr/0004-single-database-role-in-0-1.md) |
| D2 | TypeScript pinned to 6.0.3 pending `typescript-eslint` support for 7 | When upstream ships | [ADR-0001](adr/0001-toolchain-and-runtime-versions.md) |
| D3 | Docker secrets instead of environment variables for the database password | Unscheduled | [ADR-0003](adr/0003-database-credential-contract.md) |
| D4 | `linux/arm64` image publication | Post-0.1 | Specification §3.1 |
| ~~D5~~ | ~~`TECHNICAL_ARCHITECTURE.md` §3.2 documents `DATABASE_URL` as required~~ | **Resolved 2026-12-01** — specification v0.3 now describes it as an optional override citing ADR-0003 | [ADR-0003](adr/0003-database-credential-contract.md) |
| D6 | Test debt, now prioritised | Ongoing | [`TEST_DEBT.md`](TEST_DEBT.md) |

---

## 10. Release history

| Version | Date | Notes |
|---|---|---|
| 0.2.3 | 2026-12-01 | **Released.** First real-library fixes. A `PRIV` frame carrying a UTF-16 payload produces a mutagen frame key containing NUL, which PostgreSQL refuses; that `DataError` escaped the scanner's per-file handler and stopped the owner's 20,000-file scan at 50 catalogued files, discarding the uncommitted batch. Tag text is now cleaned and fitted to its column, every file is written inside its own savepoint, a failed scan no longer claims complete coverage, and job and scan failures are returned by the API and shown in the interface |
| 0.2.2 | 2026-12-01 | **Released.** Library provisioning fix. 0.2.0 and 0.2.1 contained no code path that created the `library` row, so a fresh deployment came up with nothing to scan and no way to create it — there is no setup UI. `trackledger migrate` now provisions it from configuration and reconciles it on every later run. The smoke gate's "no library configured" **skip**, which is why this shipped twice, is now a hard failure |
| 0.1.0 | 2026-12-01 | Foundation release. Deployed and accepted on the owner's DS1621+ |
| 0.2.1 | 2026-12-01 | Release-pipeline fix: the persistence gate still called the status endpoint without authenticating, which 0.2 requires. The gate caught it and refused to publish, so v0.2.0 was tagged but never released |
| 0.2.0 | 2026-12-01 | *Tagged but not published* — see 0.2.1. Catalogue release. Database role separation, single-owner authentication, read-only scanning, tags, technical properties, artwork and thumbnails, issue-driven Overview, searchable catalogue, dark-only UI |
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
