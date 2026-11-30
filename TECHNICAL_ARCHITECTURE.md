# TrackLedger — Technical Architecture

**Status:** Proposed baseline | Companion: `PRD.md` | Target: Docker Compose on a NAS

## 1. Architecture decisions

TrackLedger is a modular monolith with durable background workers. Prefer simplicity over distributed infrastructure. A Python backend is selected for mature audio tooling; React/TypeScript/Mantine for UI; PostgreSQL for catalogue, evidence, job queue and journal. Use FastAPI, SQLAlchemy 2 and Alembic, Pydantic contracts, Vite, and a typed generated OpenAPI client. Pin supported dependency versions after compatibility testing; do not assume current latest versions are compatible. No Redis or message broker required initially. No external AI dependency in the core path.

```mermaid
flowchart TD
  UI[React UI] --> API[FastAPI]
  API --> DB[(PostgreSQL)]
  RO[Discovery and analysis workers] --> DB
  RO --> LIB[Music mount read-only]
  META[Metadata worker] --> DB
  META --> EXT[Provider APIs]
  META --> ASSET[Managed asset store]
  EXEC[Optional execution worker] --> DB
  EXEC --> RW[Music mount read-write]
  EXEC --> VAULT[Backup and quarantine vault]
  RO --> ASSET
```

Only the optional executor can write to music. Logical worker pools may share the same Python image and codebase with distinct entrypoints. API never invokes a filesystem mutation directly. The read-only milestones must work with no executor service present.

## 2. Repository layout

```text
trackledger/
  README.md
  PRD.md
  TECHNICAL_ARCHITECTURE.md
  LICENSE
  SECURITY.md
  CONTRIBUTING.md
  docker-compose.yml   # production: published images, Git-backed Portainer stack
  compose.dev.yaml     # local development build overrides
  compose.write.yaml   # optional executor, introduced in 0.7
  .env.example
  backend/
    pyproject.toml
    alembic/
    trackledger/
      api/             # routers, auth, schemas
      domain/          # types, rules, state machines
      catalogue/       # scan, file revisions, tag parsing
      analysis/        # hashes, fingerprints, quality, similarity
      providers/       # adapters, caching, throttling
      planning/        # policies, projection, dependencies
      execution/       # safe operations, journal, recovery
      jobs/            # queue, leases, handlers, worker CLI
      persistence/     # ORM, repositories, migrations
      config.py
    tests/
  frontend/
    src/               # features, typed API client, shared UI
    tests/
  fixtures/            # synthetic/redistributable audio only
  docs/                # ADRs, runbooks, API usage
  .github/workflows/
```

Domain rules should be testable without HTTP or filesystem mutation. Interfaces around filesystem and providers permit deterministic failure injection. Avoid parallel implementations of matching logic in frontend and backend.

## 3. Deployment and storage

Illustrative production Compose skeleton for Portainer (image names, commands and environment variables are proposed implementation contracts, not an immediately runnable release). The future executor is shown for context only; omit it entirely from production stacks until 0.7, and distribute it as a separate opt-in stack override thereafter.

```yaml
services:
  db:
    image: postgres:16
    environment:
      POSTGRES_DB: trackledger
      POSTGRES_USER: trackledger
      POSTGRES_PASSWORD: ${DB_PASSWORD:?set DB_PASSWORD}
    volumes:
      - ${DB_DATA_PATH:?set DB_DATA_PATH}:/var/lib/postgresql/data
    healthcheck:
      test: [CMD-SHELL, 'pg_isready -U trackledger']
      interval: 10s
      timeout: 5s
      retries: 5
    restart: unless-stopped
  api:
    image: ghcr.io/${GHCR_OWNER:?set GHCR_OWNER}/trackledger-backend:${TRACKLEDGER_VERSION:?set TRACKLEDGER_VERSION}
    command: [trackledger, api]
    environment:
      DATABASE_URL: ${DATABASE_URL:?set DATABASE_URL}
    volumes:
      - ${MUSIC_PATH:?set MUSIC_PATH}:/music:ro
      - ${ASSETS_PATH:?set ASSETS_PATH}:/assets:ro
    depends_on:
      db: {condition: service_healthy}
    restart: unless-stopped
  analysis:
    image: ghcr.io/${GHCR_OWNER:?set GHCR_OWNER}/trackledger-backend:${TRACKLEDGER_VERSION:?set TRACKLEDGER_VERSION}
    command: [trackledger, worker, --pool, analysis]
    environment:
      DATABASE_URL: ${DATABASE_URL:?set DATABASE_URL}
    volumes:
      - ${MUSIC_PATH:?set MUSIC_PATH}:/music:ro
      - ${ASSETS_PATH:?set ASSETS_PATH}:/assets:rw
    depends_on:
      db: {condition: service_healthy}
    restart: unless-stopped
  metadata:
    image: ghcr.io/${GHCR_OWNER:?set GHCR_OWNER}/trackledger-backend:${TRACKLEDGER_VERSION:?set TRACKLEDGER_VERSION}
    command: [trackledger, worker, --pool, metadata]
    environment:
      DATABASE_URL: ${DATABASE_URL:?set DATABASE_URL}
    volumes:
      - ${ASSETS_PATH:?set ASSETS_PATH}:/assets:rw
    depends_on:
      db: {condition: service_healthy}
    restart: unless-stopped
  web:
    image: ghcr.io/${GHCR_OWNER:?set GHCR_OWNER}/trackledger-web:${TRACKLEDGER_VERSION:?set TRACKLEDGER_VERSION}
    ports:
      - '${BIND_ADDRESS:?set BIND_ADDRESS}:${WEB_PORT:-8080}:8080'
    restart: unless-stopped
  executor:
    profiles: [write]
    image: ghcr.io/${GHCR_OWNER:?set GHCR_OWNER}/trackledger-backend:${TRACKLEDGER_VERSION:?set TRACKLEDGER_VERSION}
    command: [trackledger, worker, --pool, execution]
    environment:
      DATABASE_URL: ${DATABASE_URL:?set DATABASE_URL}
    volumes:
      - ${MUSIC_PATH:?set MUSIC_PATH}:/music:rw
      - ${VAULT_PATH:?set VAULT_PATH}:/vault:rw
      - ${ASSETS_PATH:?set ASSETS_PATH}:/assets:ro
    depends_on:
      db: {condition: service_healthy}
    restart: unless-stopped
```

Web container serves static SPA and proxies `/api` to backend on internal network. Use one migration task before workers become ready, with a schema-version readiness gate. In actual deployment use separate least-privilege database roles/credentials per service, non-root UID/GID matching NAS ACLs, dropped capabilities, no Docker socket, read-only root filesystems where compatible, writable temp mounts and resource limits. Database port is not published. Require an explicit BIND_ADDRESS: use the NAS LAN IP for direct browser access or a suitable reverse-proxy topology; loopback is appropriate only for a proxy running on the NAS host. Document TLS and authentication. Separate executor network from provider egress where practical. Do not mount the vault inside the scanned tree. Validate source/vault mount identity and capacity before enabling execution; avoid accidental empty bind mounts. Omission of the executor from the default production stack is the primary deployment gate; an optional Compose profile is a secondary gate, plus in-app execution enable flag and explicit batch confirmation. Use secrets files or supported secret mechanism for deployment; `.env` is local-only and gitignored.

Synology target: x86-64 DS1621+, conservative initial local analysis concurrency 1–2, metadata concurrency governed by provider limits, single executor. Tune by measured CPU, I/O and memory; no assumed throughput. Use direct NAS bind mounts, not SMB from a client. Keep DB and vault on persistent storage; snapshots are optional additional protection, not a substitute for recoverable application backups.

### 3.1 Release distribution and Portainer deployment

The preferred production workflow is local development → GitHub repository → GitHub Actions → published OCI images in GHCR → Portainer stack deployment on the NAS. GitHub Actions builds images; Portainer pulls and runs them. Portainer manages the Git checkout itself; no manual checkout, compiler, Node/Python build environment or `build:` directives on the NAS are required. The supplied myMoney `ci.yml` and `release.yml` establish the reference convention: pushes to main validate code; pushes of version tags build and locally load the production image, exercise its actual startup and health endpoint, then push the tested image and create a GitHub release. TrackLedger adapts that pattern to a multi-container PostgreSQL stack.

- CI on pull requests and main: run tests, lint, migrations and container smoke tests without publishing production tags. Use least-privilege workflow permissions; untrusted PRs never receive publishing credentials.
- `.github/workflows/release.yml`: trigger on pushed `v*` tags, validate stable `vX.Y.Z` format (prereleases require an explicit separate policy), check out the tagged commit, and run required CI gates. Use Buildx and GitHub Actions build caching. Authenticate to GHCR with the repository-scoped `GITHUB_TOKEN`, `packages: write` and `contents: write` (for release creation). Use lowercase registry paths. Build both production images for `linux/amd64` with `push: false`, `load: true`; assign full semantic version, major.minor and major tags plus commit SHA. Mutable aliases are updated only for successful releases and must not regress on older maintenance releases; `latest` is optional. Never silently overwrite a full released version.
- Mandatory pre-publication smoke gate: start the exact locally built backend and web images using the production Compose topology, real entrypoints, PostgreSQL, disposable persistent volumes and a synthetic read-only music mount. Use a CI-only override for local image resolution (`pull_policy: never` for application images); do not rebuild or pull replacements. Exercise real Alembic migration startup, API readiness/health, web-to-API routing and worker heartbeat plus a synthetic no-op job in 0.1 (add a small catalogue job from 0.2). Use a bounded configurable timeout; fail promptly if required long-running containers exit or a migration job fails. Verify the fixture bytes remain unchanged. Always collect Compose logs and tear down disposable resources, including on failure. Do not publish application images if any gate fails.
- Push the exact tested local image IDs under the generated tags (no second build); verify registry digests for both images. Create the GitHub release with generated release notes only after both images have been published and verified. Include deployment instructions, digests and SBOMs. A partial registry push is not a successful release; fail and recover without changing previously released version content. Pin workflow actions to reviewed commit SHAs. The two-image publication is not atomic; Portainer must use matching explicit versions.
- Target `linux/amd64` from 0.1; add `linux/arm64` only after dependency and runtime testing. Public image visibility is an explicit package setup step; document private registry authentication if needed. No personal credentials or NAS paths in images or GitHub secrets beyond publishing requirements.
- Use the same backend image with distinct commands for API, analysis, metadata, migrations and, later, execution. Only executor receives writable library access. Both backend and web must use the same release version. Use explicit version tags or digests in production rather than relying on `latest`.
- Supply root `docker-compose.yml` as the canonical production configuration for Git-backed Portainer deployment (stack editor remains a fallback). In Portainer, select Stacks → Add stack → Git repository; enter the repository URL, select a published release Git tag (e.g. `refs/tags/v0.1.0`), set Compose path to `docker-compose.yml`, and configure environment variables. `TRACKLEDGER_VERSION` must match the selected Git release (without the `v` prefix). Disable automatic GitOps updates by default. Document secure credential handling and URL-encoding of database credentials. Do not require a local `.env` file on the NAS; `.env.example` is a template for local development. Use absolute NAS bind paths; validate mount existence and permissions. Persistent database/assets/vault storage must survive stack redeployment and stack removal/recreation. Use absolute host bind mounts outside Portainer’s managed Git checkout; never store state in a relative repository path. Document the actual Portainer version and supported Compose features when tested.
- Upgrade procedure: pause execution, allow jobs to checkpoint, back up database and required assets, review migration compatibility, change the Git repository reference and matching `TRACKLEDGER_VERSION` in Portainer, pull fresh images and redeploy, verify health/schema and resume jobs. No unattended updates by default. Rollback uses previous matching images only when schema-compatible; otherwise restore the matching database backup and reconcile filesystem journal before enabling writes. Never remove persistent volumes during routine upgrades.
- Release acceptance: fresh stack starts using registry images only, API and web become healthy after migrations, a database test marker (0.1), then catalogue data (0.2+), persists through container and stack recreation using the same host paths, non-default web host port works, synthetic jobs recover (0.1), then analysis jobs recover (0.2+), default music mount is read-only, and a versioned upgrade is tested using disposable fixtures. A real Portainer/NAS smoke test is required before declaring that environment supported; CI Compose smoke tests alone do not prove Portainer compatibility.

### Reference stack conventions (whooweswho / Fairway Ledger)

The supplied `docker-compose.yml` and `publish-image.yml` are a second deployment reference, not dependencies. They demonstrate pre-built GHCR images, `restart: unless-stopped`, health-gated service dependencies, runtime environment configuration, persistent Docker named volumes and a pre-publication verification command. Adopt these operational conventions, but retain TrackLedger's FastAPI/Alembic and plain PostgreSQL architecture; do not introduce Supabase, Kong, Next.js or their environment variables.

- Provide one documented local verification command (or equivalent root task) covering lint, type checking, tests and production builds, and invoke it as a release gate. Retain the myMoney exact-image runtime smoke gate as well.
- Publish commit-SHA tags in addition to semantic versions. Unlike the reference's main-branch `latest` publishing and Watchtower pickup, production upgrades remain explicit, with matching Git and image versions. No dependency on Watchtower.
- Keep published host ports configurable at runtime, including the web port (which the reference hard-codes). Frontend uses relative `/api` routes so deployment hostnames and ports are not compiled into the bundle. No rebuild for Portainer environment changes.
- Retain absolute bind mounts as the documented NAS default for database and assets, rather than copying the reference's stack-scoped named volumes. Named volumes may be documented as an alternative with explicit lifecycle, backup and stable external naming; never assume a deleted volume survives stack removal. Music always uses the configured direct NAS bind mount.
- Use service DNS names and Compose-managed container names rather than fixed `container_name` values, avoiding collisions across installations. Add health checks for API and web and worker heartbeat/readiness; gate startup on database health and successful migrations, not merely container startup.
- Keep the production Compose file self-contained with published images; no repository-relative writable data or required build-time deployment secrets. Document installation and environment variables in README, following the reference stack's documentation convention.

### 3.2 Portainer environment contract

| Variable | Purpose / example |
|---|---|
| `GHCR_OWNER` | Registry namespace, e.g. `martynjsimpson` |
| `TRACKLEDGER_VERSION` | Published image tag, e.g. `0.1.0` |
| `MUSIC_PATH` | Absolute NAS music directory, e.g. `/volume1/music` |
| `DB_DATA_PATH` | Dedicated PostgreSQL data directory, e.g. `/volume1/docker/trackledger/postgres` |
| `ASSETS_PATH` | Persistent artwork/cache directory, e.g. `/volume1/docker/trackledger/assets` |
| `VAULT_PATH` | Separate persistent rollback/quarantine directory (0.7+) |
| `DB_PASSWORD` | Deployment-specific database password |
| `DATABASE_URL` | Internal connection URL using hostname `db` and appropriate credentials; never a published host port |
| `BIND_ADDRESS` | Explicit NAS LAN IP or appropriate proxy-facing bind address |
| `WEB_PORT` | Published host port, default `8080`; internal web port remains `8080` |

Pre-create and validate host directories, permissions, capacity and non-overlap with the music tree; prefer long-form bind mounts with `create_host_path: false` where supported by the tested Portainer/Compose version. Back up PostgreSQL using supported database backup procedures, not a live raw directory copy. Preserve the same paths on updates; do not change PostgreSQL major version without a migration plan. All published host ports must be environment-configurable. API, database and workers need no published ports; keep internal service ports stable and use service DNS names. Any future optional published port must be explicitly enabled and configurable. Examples are illustrative, not actual NAS paths. Portainer environment variables are configuration, not a dedicated secret vault; restrict administrator access and prefer supported secret files where practical.

Local development uses `compose.dev.yaml` with build overrides and developer-specific settings; production configuration must remain independently usable without those overrides.

## 4. Data model and invariants

Use UUIDs for stable identities, optional short display IDs, UTC timestamps, explicit schema versions. Store paths relative to library root; preserve original spelling, with separate normalized collision keys. JSONB for variable source evidence and raw tag descriptors; indexed typed columns for frequently queried fields. Binary assets in managed content-addressed storage (SHA-256), not duplicated in rows. No user-file bytes in logs. Store raw ID3 blocks or byte-range captures where feasible, preserving unknown frames; parsed JSON alone is not lossless.

| Entity | Principal fields / relationships |
|---|---|
| library | id, root key, mount identity, config, scan exclusions |
| scan_run | id, library, mode, coverage, status, counts, start/end |
| file | id, library, relative path, current_revision_id, state (present/missing/quarantined/unsupported), last_seen_run; unique active path per library |
| file_revision | id, file_id, stat identity, size, mtime_ns, full SHA-256, payload hash + algorithm version, parse status; immutable observation |
| file_tags | revision_id, normalized artist/title/album/version etc., raw frame list with multiplicity and asset references, ID3 variants |
| audio_analysis | revision_id, algorithm/version, duration, bitrate, codec, sample rate, channels, fingerprint, key/BPM, quality flags, status |
| recording | id, canonical user-approved fields, identity status; may be unresolved |
| recording_file | recording_id, file_id, evidence, decision status; not assigned as confirmed from weak similarity |
| release / release_track | source namespace and IDs, release identity, edition, artwork, disc/track position, recording relationship; support same recording on many releases |
| asset | hash, size, MIME, dimensions, storage key, provenance/license notes |
| file_artwork | revision_id, asset_id, picture type, order, descriptor |
| metadata_candidate | target revision or recording, provider, source IDs, raw response reference, extracted fields, match features, score version, expiry |
| field_decision | target, field, candidate/manual value, provenance, lock, revision, decision status |
| duplicate_edge | ordered pair of revision IDs, method/version, evidence, classification, score, decision; unique pair/method/version |
| duplicate_group / member | derived review group, generation, members, keeper decisions; group is not proof of equivalence |
| policy | versioned config, scope, thresholds, ranking, template; immutable once used |
| action | id, type, target file, expected revision, canonical parameters, proposed before/after, provenance, idempotency key, status |
| action_dependency | predecessor/successor IDs; validated acyclic |
| batch / batch_action | frozen manifest, approval snapshot, confirmation, execution state, ordered actions |
| operation_journal | operation ID, action ID, step, expected/actual hashes, temp/backup paths, result, timestamp; append-only |
| backup / quarantine_entry | original file/path, hash, vault location, verified state, retention and restore status |
| job / job_item | pool, kind, payload, state, lease token/expiry, attempts, priority, progress, not_before, error |
| provider_cache / provider_throttle | provider, normalized request key, response reference/status, expiry; coordinated next permitted request time |
| audit_event | actor, event, target, timestamp, correlation ID, sanitized detail |

File IDs persist across app-managed moves. External rename detection uses unique strong identity evidence and must not merge ambiguous copies. New bytes at same path create a new revision and invalidate pending actions. Size/mtime are fast incremental hints, not proof; offer full verification scans and mandatory strong checks before writes. Missing files only inferred after complete successful coverage of relevant subtree. Database constraints, optimistic revision checks and transactions enforce one active execution reservation per file, unique idempotency keys and valid state transitions. Recordings are not forced one-to-one with releases.

## 5. Job orchestration

PostgreSQL queue using short transactions with `SELECT ... FOR UPDATE SKIP LOCKED`; atomic claim increments attempt and assigns lease token/expiry. Workers heartbeat and checkpoint per file/item. Never hold transaction locks during external requests or audio analysis. Completion requires matching lease token; stale workers cannot commit results. Expired analysis jobs are eligible for bounded retry; expired execution jobs enter recovery/reconciliation rather than blind replay. Use advisory locks or explicit reservations for scans and writes where appropriate. Lease fencing alone cannot prevent stale filesystem writes; executor also holds an OS-level exclusive lock on a persistent vault lock file for its lifetime, and only one executor is supported initially.

Job states: queued, running, pause_requested, paused, cancel_requested, cancelled, succeeded, failed. Pause/cancel cooperatively at safe item boundaries; execution never interrupted mid-critical step intentionally. Root job aggregates item counts, skipped/errors and retryable failures. Use bounded batches, priority and `not_before` for exponential backoff with jitter. On restart reconcile leases and journals. Do not pre-enqueue millions of pairwise comparisons. Deduplicate work by (kind, input revision, algorithm version, configuration hash). Retain recent job detail and aggregate history; configurable cleanup does not remove decisions or required journal records.

## 6. Scan and analysis pipeline

1. Walk allowed tree without following symlinks; record coverage and errors; identify unsupported files. Use bounded producer/consumer queues and stable path keys.
2. Stat/open safely, stream SHA-256; verify file identity and size/mtime before and after reads. If changed, discard observation and retry later. Parse via Mutagen and FFprobe (argument arrays, timeout, bounded output, no shell). Capture raw ID3 metadata, embedded artwork and technical fields; parsing failures remain visible.
3. Extract encoded MP3 audio frame sequence, excluding recognised metadata blocks (ID3v1/v2, APE, etc.) with an explicitly versioned algorithm. Validate against diverse fixtures including VBR headers, padding and malformed files. Fail closed if payload boundaries uncertain. Do not claim decoded-audio equivalence from encoded-payload hash; do not hash arbitrary FFmpeg re-encoded output and call it original payload.
4. Commit immutable revision only when stable; reuse results on unchanged revision and version. Stage expensive analysis separately.
5. Generate Chromaprint fingerprints locally (`fpcalc` or binding), record algorithm version, analyzed duration and whether truncated. For local duplicate matching use full/segmented analysis as needed; AcoustID lookup fingerprints may have different duration requirements. Index candidate buckets from fingerprint landmarks or suitable similarity index; verify aligned similarity and duration before classification. Do not compare fingerprint strings via ordinary string distance.
6. Compute optional BPM/key and quality hints in separate resource-limited tasks. Candidate libraries: Essentia or alternatives (evaluate license/build footprint before selection), FFmpeg spectral/clipping metrics. Do not promise key accuracy, BPM certainty or transcode detection.

Local matching tiers: byte-identical, encoded-payload-identical, probable same recording, related/ambiguous, text-only candidate. Exact hashes are strong identity evidence, not permission to remove files with different contextual value. Normalize text with Unicode normalization and casefold, preserve original strings and version/remix tokens; RapidFuzz for ranked text candidates. Block by normalized tokens, duration bands and fingerprint candidates; cap/flag oversized blocks, avoid O(n²) full-library work. Separate evidence score from calibrated probability. Version score features/weights and evaluate on labelled fixture pairs. Do not transitively merge fuzzy edges; exact equivalence groups can use union-find, fuzzy groups are review neighborhoods with explicit pair decisions. Keeper ranking transparent, deterministic tie-breaker, user-overridable; prevent removal of sole survivors across overlapping groups.

## 7. Providers and enrichment

Adapter contract: `search(hints)`, `lookup(id)`, optional `identify(fingerprint, duration)`, `fetch_artwork(release_id)`; return typed candidates with provider, request key, source IDs, timestamp, extracted values, source response reference and terms notes. Capability flags prevent unsupported operations. Provider errors map to transient, throttled, permanent, auth or no-match.

Initial providers: MusicBrainz recording/release search and lookup, AcoustID identification, Cover Art Archive release cover lookup. Use existing IDs and local duplicate evidence to reduce calls; cache recording and release results separately. MusicBrainz public service historically limits clients to roughly one request/second; verify current policy at integration, use identifiable User-Agent/contact, central shared throttle across workers. AcoustID and artwork have independent policies; verify current quotas/keys. Do not assume multiple API results equal multiple matched tracks. At one request/second, 20k distinct single requests alone require ~5.6 hours, so schedule resumable lookup work. No quota evasion through extra workers or keys. Honor Retry-After; bounded retry with jitter; cache misses with shorter TTL; respect licensing/caching restrictions and attribution. Provider outages never block local scans. Optional additional providers need explicit enablement and documented terms.

Reconciliation: match recording first, release second, evaluate version markers, duration, artist credits, title, IDs and existing context. Keep distinct candidate fields, competing alternatives, uncertainty and reasons. Manual locks outrank subsequent automated candidates. No release certainty from fingerprint alone. Field policies permit fill blanks/normalize/replace with verified source. Artwork candidates require release evidence, MIME and dimension validation; no arbitrary URL fetches (allowlisted provider hosts, redirect validation, private-network blocking, byte/pixel limits). External content and tags are untrusted input. Optional LLM adapter accepts minimal text and returns schema-validated search hints; no audio, credentials, arbitrary tools or write access; default disabled.

## 8. Planning and projected state

Action types: `SET_TAG_FIELDS`, `SET_ARTWORK`, `MOVE_FILE`, `QUARANTINE_FILE`, `RESTORE_FILE`, `RESTORE_REVISION`. Each has versioned typed parameters, source revision/hash, target path when applicable, preconditions, evidence, before/after, policy version, dependencies and idempotency key. Do not allow arbitrary commands. Action lifecycle: proposed → approved/rejected; approved → proposed (revoke) or stale; approved → queued (explicit batch confirmation); queued → executing → verified/failed/blocked/recovery_required. Rollback is a separate linked action, not erasure of history. Approval applies to exact parameters and revision; edits require reapproval.

Projection is a pure read model applying selected actions in dependency order to observed catalogue snapshots. Keep observed state unchanged. Return conflicts explicitly: incompatible tags, colliding destinations, move cycles, keeper removed, stale source, missing backup. Never resolve collisions silently. Simulate policy before generating actions; use stable keys from canonical parameters and revision to avoid duplicates. Use real counts and unique files for estimates; quarantine is relocation, not guaranteed freed space. Provide observed/approved/all-proposed views, with unresolved conflicts flagged; avoid counting mutually incompatible actions as successful projected outcomes.

Batch freeze captures immutable action IDs, parameters, policy and revisions plus manifest hash. Confirmation binds to manifest hash and authenticated session. Validate DAG and dependencies; coalesce compatible tag/art changes into one write per file at execution while retaining individual audit attribution. Move after tag write, quarantine only after retained-file and merge prerequisites verified. Track expected output revision through dependencies instead of mistakenly invalidating downstream actions after planned tag writes. Block dependent actions on failure; independent actions may continue only under explicit batch policy (default stop on unexpected error). No auto-execution from approval or analysis jobs.

## 9. Filesystem executor and recovery protocol

Threat model includes accidental stale files, malicious filenames/symlinks, collisions, NAS failures, abrupt container termination and concurrent external tagging. Require an exclusive maintenance window for actual writes; filesystem checks cannot completely eliminate races with uncontrolled external writers. Refuse unsupported symlink/hardlink cases by default (hardlinks may couple files unexpectedly). Use anchored directory descriptors/no-follow operations and path containment, not string-prefix validation. Validate both source and destination components; reject traversal, absolute paths, reserved names, overlong components, case/Unicode collisions. Do not use untrusted shell commands. Restrict executor to configured roots. No clobber on destination creation (atomic no-replace primitives where supported; validate platform capability; fail closed otherwise).

Per operation:

1. Reserve file and destination; confirm batch, dependencies and root identity; open source safely and verify full hash against expected revision; check capacity and permissions.
2. Persist intent and expected hashes/paths in durable journal before filesystem mutation. For tag/artwork changes, copy original bytes into vault, verify hash, fsync file/directory and mark backup durable. Keep sufficient space for backup plus temp output. Quarantine manifest and moves also record original state; backup policy must cover non-reversible operations.
3. Write temporary sibling on same filesystem, preserve relevant permissions, apply only approved tag changes with Mutagen. Verify all expected fields, unrelated frames including opaque data where supported, artwork and unchanged encoded-audio hash; reject lossy round-trips. Fsync temp and journal prepared output hash. Revalidate original identity/hash immediately before replacement. Atomic same-directory replace for intended tag update only, never overwrite unrelated destination. Directory fsync after rename where supported.
4. Moves/quarantine: same filesystem use no-replace rename; cross-device copy to temp destination, fsync, verify bytes, publish no-replace and journal destination durable, then remove original only after source revalidation. Maintain recoverable copy throughout. Keep vault manifest with file ID, old path, hashes and operation ID. Do not remove empty directories automatically in MVP.
5. Verify actual result, persist journal and new observed revision/state in database transaction; downstream operations consume this verified revision. If post-write verification fails, stop and enter recovery.

Journal steps: intent, backup_verified (when required), output_prepared, destination_committed, source_removed (when applicable), verified, db_finalized. Operation-specific branches may skip irrelevant steps. On crash between filesystem and DB commits, inspect source/destination/temp/backup and compare expected hashes; finalize already completed step, retry only if safe, or mark recovery_required. Never assume a missing DB completion means mutation did not happen. Ambiguous state stops further writes to affected files; surface recovery details to owner. No global atomicity across filesystem and DB. Verify fsync/rename behavior on actual NAS filesystem; if durability/no-replace guarantees unavailable, disable affected operation types.

Rollback: generate explicit inverse batch in reverse dependency order; require current expected hashes, vacant original path and verified backup; restore exact original bytes for tag writes, reverse moves, restore quarantine; block conflicts rather than overwriting subsequent edits. Track rollback eligibility and expiry. Default retain backups/quarantine indefinitely until owner-managed retention policy; MVP does not permanently purge source or quarantine. Document database/vault backup consistency and test restore; NAS snapshots recommended but optional.

## 10. API and UI contracts

Versioned JSON REST under `/api/v1`; OpenAPI generated client; cursor pagination and indexed filtering/sorting with allowlisted fields; use structured errors (`code`, `message`, `details`, `correlation_id`), optimistic concurrency revision tokens and idempotency keys for mutation requests. Job progress via polling initially; SSE optional. No reliance on browser connections for jobs.

| Endpoint family | Purpose |
|---|---|
| `/auth/session`, `/health`, `/ready` | authentication and health (minimal unauthenticated detail) |
| `/libraries`, `/scans`, `/jobs/{id}` | configuration, start scan, status, pause/resume/cancel/retry |
| `/files`, `/files/{id}`, `/files/{id}/audio` | catalogue, revisions, tags, authorized audio range preview |
| `/stats?view=observed` | dashboard and projected counts |
| `/duplicate-groups`, `/duplicate-groups/{id}/decisions` | review, keep/split/distinct decisions |
| `/metadata/candidates`, `/metadata/decisions` | lookup results and field decisions |
| `/artwork`, `/analysis` | assets, analysis status and requests |
| `/policies`, `/simulations` | immutable policy versions, what-if jobs/results |
| `/actions`, `/actions/decisions` | list and approve/reject exact selected actions |
| `/batches`, `/batches/{id}/confirm` | freeze manifest and explicitly submit execution |
| `/batches/{id}/rollback-plan`, `/history` | recovery and audit |
| `/exports`, `/settings` | CSV/JSON and configuration |

State-changing endpoints require auth and CSRF defense for cookie sessions; use secure HttpOnly SameSite cookies, password hashing (Argon2id), login rate limits, no default password, origin validation, no permissive CORS. Prevent ID/path-based unauthorized reads. Browser renders metadata as text, no raw HTML; guard CSV formula injection. Stream media only from catalogued paths with authorization and range limits. API can read library but cannot write. Bulk approval accepts explicit IDs or frozen server-side selection with count and revision snapshot, not a mutable filter silently re-evaluated at execution.

UI uses Mantine components, TanStack Query or equivalent, server-side pagination/virtualization, dark/light modes; no duplicate business rules in UI. Display evidence, statuses and observed/proposed distinction. Job polling should back off when inactive. Confirmation dialogs show exact counts, potential conflicts, backup requirements and manifest revision.

## 11. Testing, operations and security

- Unit: normalization, version parsing, hash extraction, pair classification, rule ranking, projections, state transitions, path sanitization and provider response parsing.
- Integration: PostgreSQL migrations/constraints/queue concurrency, mock HTTP provider quotas, cache expiry, retries, interrupted scans, partial coverage, external file changes, immutable observations.
- Audio fixtures: synthetic tones plus redistributable samples, tags/unknown frames, VBR, malformed audio, same audio/different tags, re-encoded samples, altered edits and misleading titles. Do not commit copyrighted collection audio.
- Executor failure injection: kill after every journal boundary and between filesystem and DB commit; disk-full, permission failure, stale inputs, symlink races, cross-device move, collisions, changed destination, missing backup, rollback conflicts. Test actual no-clobber and byte-exact restore. Verify unchanged source audio on tag edits.
- E2E: Playwright setup→scan→review→simulation→approve (no writes)→explicit execute on disposable fixture→verify→restore. Test default Compose profile cannot write music. CI never mounts real library.
- Performance: seed 50k catalogue rows, benchmark common filters/projections, EXPLAIN indexes; measure actual NAS scan/fingerprint throughput with configurable concurrency. Track peak memory and job throughput without inventing SLA.
- CI: lint/format (Ruff, ESLint), type checking, pytest, frontend tests, migration tests, container builds, dependency/security scanning, SBOM and license inventory. Pin dependencies and images for releases. Review third-party licenses including FFmpeg build options and Essentia (potential copyleft implications) before distribution.

Structured logs with correlation/job/action IDs, sanitized paths/errors, no secrets or full provider payloads. Health endpoints for readiness, queue age, failure counts and worker heartbeat; local metrics optional. Runbooks for stuck jobs, expired leases, stale approvals, recovery-required batches, database/vault restore and provider outage. Database backups and assets/vault manifests should be coordinated; document retention and recovery point. No telemetry by default.

## 12. Agent implementation instructions and initial backlog

Treat PRD as behavioural requirements and this document as proposed implementation baseline. Record material deviations as ADRs; do not silently broaden scope. Build one milestone at a time, maintain working Compose stack, add migrations/tests with each feature, and stop before enabling filesystem writes. Never test against the owner's real music mount with write access. Use synthetic fixtures and report actual test outcomes. Do not add AI or provider integration to the first milestone.

Release 0.1 is a deployment proof, not a catalogue MVP. Implement the full production topology (web, API, PostgreSQL, migration task, analysis and metadata worker roles as placeholders; no executor), actual image release pipeline, minimal Alembic migration, Coming Soon page with version and non-sensitive connectivity status, API readiness with database query, worker heartbeat and durable synthetic no-op job. Verify the read-only music mount without scanning it. Test persistent marker across stack recreation, non-default published port, private internal services, restart recovery and actual Git-backed Portainer deployment on the NAS. Restrict diagnostics to the owner/trusted private network. No catalogue, external provider integration or audio processing is necessary. Owner acceptance of the deployed 0.1 stack is the gate to 0.2.

Suggested first issues, in order (issue 1 and the foundation probes above constitute 0.1; issues 2–8 constitute 0.2):

1. Scaffold repository, dependency locks, development and Portainer production Compose, GitHub Actions CI and GHCR release workflow, README and configuration validation; choose supported Python/Node versions and record ADR.
2. PostgreSQL schema/migrations for library, scan, file/revision, tags, assets and jobs; seed fixtures; implement auth and health.
3. Durable queue with claim/heartbeat/checkpoint/retry and worker CLI; test restart and duplicate claims.
4. Read-only discovery with path containment, coverage, incremental scans and error tracking.
5. Audio/tag parser, streaming full hash, raw ID3 capture, artwork descriptors; version algorithms; malformed fixtures.
6. Catalogue API, filters, pagination, file detail and dashboard aggregates; typed UI client.
7. React/Mantine shell, catalogue, dashboard, scan/job controls and visible errors; E2E read-only tests.
8. Deploy 0.2 on representative copy then real NAS read-only; document throughput, gaps and user feedback before 0.3.

Definition of done: acceptance criteria pass, migration reproducible, tests and lint/type checks pass, docs/config updated, no secrets or music committed, no unapproved writes. For 0.7 require separate explicit owner go/no-go after backup/restore and fault-injection tests. Do not implement permanent deletion in initial roadmap.

## 13. Decisions still to validate

Working name and recommended license not cleared; check before public launch. Exact package versions, payload extraction algorithm, fingerprint candidate index/thresholds, audio analysis library licensing, provider policies and NAS filesystem semantics require implementation spikes. The illustrative Compose skeleton is not tested and uses proposed published image names and intentionally omits migration command details. Single-owner and single-executor are deliberate MVP constraints. Any future automatic execution policy, multi-user access or additional audio format requires separate threat model and acceptance criteria.
