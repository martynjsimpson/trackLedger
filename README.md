# TrackLedger

Self-hosted, open-source music library reconciliation for large, imperfect collections.

TrackLedger helps the owner of a big, messy music library understand it, find duplicates, enrich its
metadata and organise it — without handing the files to a cloud service, and without a tool that quietly
rewrites them. The catalogue is the working source of truth; the filesystem stays the authority on what
physically exists.

Its core workflow is **discover → analyse → propose → review → approve → apply → verify**. Analysis never
modifies music files. You simulate the library you want, review it, and only then deliberately apply a frozen
change plan.

---

> ## ⚠️ Release 0.1 is a deployment proof, not a usable application
>
> **This release deliberately does no music processing at all.** It exists to prove that the full production
> stack builds, publishes, deploys and communicates correctly on real hardware, so that later releases are
> built on a pipeline that is already known to work.
>
> What 0.1 actually does: serves a "Coming Soon" page that reports genuine live system connectivity, runs a
> real database migration, runs background workers that report heartbeats, and executes a synthetic no-op
> background job you can trigger and watch.
>
> **Not implemented in 0.1:** library scanning, cataloguing, ID3 tag reading or writing, audio
> fingerprinting, duplicate detection, metadata providers, artwork retrieval, file organisation, any
> filesystem write capability, authentication, and any AI integration. See [Roadmap](#roadmap).
>
> **There is no authentication in 0.1.** Deploy it on a trusted private network or behind an authenticating
> reverse proxy. Do not expose it to the internet.

---

## Table of contents

- [Safety model](#safety-model)
- [Architecture](#architecture)
- [Deploying on a NAS with Portainer](#deploying-on-a-nas-with-portainer)
- [Environment variable reference](#environment-variable-reference)
- [System status page](#system-status-page)
- [Local development](#local-development)
- [Testing and verification](#testing-and-verification)
- [Building and publishing a release](#building-and-publishing-a-release)
- [Upgrading and rolling back](#upgrading-and-rolling-back)
- [Backup and restore](#backup-and-restore)
- [Troubleshooting](#troubleshooting)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [Licence](#licence)

---

## Safety model

TrackLedger is designed around the assumption that it will eventually be pointed at a library of 20,000+
irreplaceable files. Safety is architectural, not a setting.

- **The music library is mounted strictly read-only in release 0.1.** Every container mounts it `:ro`.
- **No container in this release can write to music.** There is no execution worker, and no code path that
  modifies, moves, renames or deletes a music file.
- **Effective access is detected and reported, not assumed.** The status page reads the kernel's own mount
  flags from `/proc/self/mountinfo` and reports the actual access mode. It never tests writability by
  attempting to write to your library — a probe that writes in order to prove it cannot write succeeds
  precisely when the mount is misconfigured, which is the one case that matters.
- **Tests never touch your library.** Automated tests use temporary directories and synthetic fixtures, and
  assert that writes to the fixture mount fail with `EROFS` and that fixture bytes are unchanged afterwards.
- **No secrets are exposed.** Credentials never appear in logs, health endpoints, the API or the frontend,
  and a test asserts this.
- **Least privilege.** Containers run as a non-root user with all Linux capabilities dropped,
  `no-new-privileges`, and a read-only root filesystem. Only the web port is published.

> **Read-only is a permanently supported mode, not a temporary limitation.** Discovery, analysis, metadata
> enrichment, reconciliation, planning and approval are all designed to work without write access, and will
> continue to. A read/write deployment becomes available as an *opt-in* in release 0.7, behind a separate
> Compose profile, an in-app enable flag and explicit per-batch confirmation — after backup and restore have
> been tested. Choosing never to grant write access remains a fully supported way to run TrackLedger.

## Architecture

A modular monolith with durable PostgreSQL-backed background workers. No Redis, no message broker, no
external AI dependency.

```
browser ──▶ web (nginx, SPA + /api proxy)
                 │
                 ▼
            api (FastAPI) ───────────────▶ db (PostgreSQL)
                                              ▲   ▲
            analysis worker ──────────────────┘   │
            metadata worker ──────────────────────┘

            migrate (one-shot, runs before the rest) ─▶ db
```

| Component | Technology |
|---|---|
| Frontend | React 19, TypeScript, Mantine, Vite |
| Backend | Python 3.13, FastAPI, SQLAlchemy 2, Alembic |
| Database | PostgreSQL 16 |
| Jobs | PostgreSQL-backed durable queue (`FOR UPDATE SKIP LOCKED`, leases, heartbeats) |
| Delivery | GitHub Actions → GitHub Container Registry → Portainer Git stack |

Both workers run the **same backend image** with different commands. Only the web service publishes a host
port; the database, API and workers are reachable only on the stack's private network.

Detailed design lives in [`PRD.md`](PRD.md) and [`TECHNICAL_ARCHITECTURE.md`](TECHNICAL_ARCHITECTURE.md).
Decisions that deviate from them are recorded in [`docs/adr/`](docs/adr/).

## Deploying on a NAS with Portainer

> Deployment documentation is completed in work item W11. This section will contain copy-and-paste-ready
> instructions for Portainer's Git repository stack mechanism, including host directory preparation, the
> exact Portainer form values, and first-run verification.
>
> Until release 0.1.0 is published to GHCR there is nothing to deploy. Follow
> [Local development](#local-development) instead.

## Environment variable reference

> The complete reference table is completed in work item W11, once the configuration code it documents
> exists. [`.env.example`](.env.example) is already authoritative and documents every variable with its
> requirement level, purpose and an illustrative value.

## System status page

Release 0.1's entire user interface is a "Coming Soon" page that reports genuine live system connectivity.

Every indicator is computed per request against the real system. There are no hard-coded states and no
simulated successes; "unknown" is a real, displayable outcome.

| Indicator | What is actually checked |
|---|---|
| Frontend | The page rendered, and its image version read from `/version.json` |
| Backend API | A live HTTP call from your browser through the web container's `/api` proxy |
| PostgreSQL | A real query, with server version and measured latency |
| Migrations | Alembic's current revision compared against the head bundled in the image |
| Workers | Per-pool heartbeat records, with their age compared to a staleness threshold |
| Synthetic job | A real job you enqueue, claimed and completed by a worker, polled through its lifecycle |
| Music mount | Exists, is readable, and carries the kernel's `ro` flag. Never written to |
| Persistent storage | A worker-performed write, fsync, read-back and delete probe in the assets mount |
| Version agreement | The web and API image versions match; a mismatch is surfaced as a warning |

Status is reported without absolute host paths, connection strings, credentials or environment dumps.

## Local development

### Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Docker | with Compose v2 | Docker Desktop, OrbStack or Colima all work |
| Python | 3.13 | Pinned in `.python-version`; [`uv`](https://docs.astral.sh/uv/) will provision it |
| Node.js | 24 LTS | Pinned in `.nvmrc`; `nvm use` or `fnm use` |
| uv | latest | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

> Node 25 and newer odd-numbered releases are outside the supported range of the test runner. Use Node 24.

### Running the stack

> Completed in work item W7. The local stack will be a single command against `compose.dev.yaml`, building
> images locally and mounting a synthetic read-only music fixture. Your real library is never used in
> development.

## Testing and verification

A single documented command runs every check that CI runs — lint, type checking, tests, migration validation,
production builds and Compose validation:

```bash
make verify
```

> Implemented in work item W10. Running it is a release gate, not just a convenience.

No test in this project ever reads or writes a real music library.

## Building and publishing a release

> Completed in work item W11. In outline: push a `vX.Y.Z` tag matching `VERSION`, and GitHub Actions runs the
> full verification suite, builds both production images for `linux/amd64`, boots **those exact images** with
> PostgreSQL to verify real startup, migrations, health, worker heartbeats, a synthetic job, persistence and
> read-only filesystem safety — and only then publishes the already-tested images to GHCR and creates the
> GitHub release.
>
> A successful image build is not treated as evidence that the application deploys. Images are never rebuilt
> between passing the smoke gate and being published.

## Upgrading and rolling back

> Completed in work item W11. Upgrades are always explicit: there is no automatic update mechanism and no
> Watchtower integration. Persistent data is preserved across upgrades and stack recreation.

## Backup and restore

> Completed in work item W11, covering PostgreSQL backup using supported database tooling rather than a live
> raw directory copy, asset storage backup, and a tested restore procedure.

## Troubleshooting

> Completed in work item W11.

## Roadmap

Releases are independently deployable. Only 0.1 exists today.

| Release | Scope | Status |
|---|---|---|
| **0.1** | **Foundation: production stack, CI/CD, deployment proof** | **In development** |
| 0.2 | Catalogue: auth, schema, read-only scanning, tags, dashboard, search | Not started |
| 0.3 | Analysis: exact, payload, fuzzy and acoustic duplicate candidates | Not started |
| 0.4 | Planning: policy simulation, action queue, projection, approvals | Not started |
| 0.5 | Metadata: provider adapters, candidates, per-field decisions | Not started |
| 0.6 | Enrichment: artwork, BPM and key analysis, quality hints | Not started |
| 0.7 | Execution: backup, quarantine, tag writes, moves, recovery, rollback | Not started |
| 0.8 | Maintenance: scheduled ingestion, exports, optional AI | Not started |

The first six releases require no write access to your library. Writes are enabled only in 0.7, only after
backup and recovery have been tested, and only with an explicit opt-in.

Current progress, decisions and known issues: [`docs/PROGRESS.md`](docs/PROGRESS.md).

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for development setup, branch and commit conventions, and the
definition of done. Security issues: [`SECURITY.md`](SECURITY.md).

## Licence

[Apache-2.0](LICENSE). See [`NOTICE`](NOTICE).

Metadata, artwork and other content retrieved from third-party providers is **not** covered by this licence
and remains subject to each provider's own terms.

TrackLedger is a working name. It has not been checked for trademark conflicts.
