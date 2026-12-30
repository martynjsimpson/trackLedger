# TrackLedger — Technical Architecture

**Document version:** v0.6 | **Status:** Proposed baseline (0.3.5 playback, waveforms and media streaming) | Companion: `PRD.md` | Target: Docker Compose on a NAS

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
  MEDIA[Media worker] --> DB
  MEDIA --> LIB
  EXEC[Optional execution worker] --> DB
  EXEC --> RW[Music mount read-write]
  EXEC --> VAULT[Application rollback backup vault]
  RW --> Q[Reserved in-library quarantine subtree]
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
      media/           # library file resolution, streaming, peak envelopes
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

Illustrative production Compose skeleton for Portainer (image names, commands and environment variables are proposed implementation contracts, not an immediately runnable release). The skeleton is schematic, not the authoritative release configuration: ADR-0003 governs the database credential contract and ADR-0004 requires role separation from 0.2. The future executor is shown for context only; omit it entirely from production stacks until 0.7, and distribute it as a separate opt-in stack override thereafter.

```yaml
services:
  db:
    image: postgres:16
    environment:
      POSTGRES_DB: ${DB_NAME:-trackledger}
      POSTGRES_USER: ${DB_USER:-trackledger}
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
    user: "${PUID:-10001}:${PGID:-10001}"
    command: [api]
    environment:
      DB_HOST: db
      DB_NAME: ${DB_NAME:-trackledger}
      DB_USER: ${DB_USER:-trackledger}
      DB_PASSWORD: ${DB_PASSWORD:?set DB_PASSWORD}
      DATABASE_URL: ${DATABASE_URL:-}
    volumes:
      - ${MUSIC_PATH:?set MUSIC_PATH}:/music:ro
      - ${ASSETS_PATH:?set ASSETS_PATH}:/assets:ro
    depends_on:
      db: {condition: service_healthy}
    restart: unless-stopped
  analysis:
    image: ghcr.io/${GHCR_OWNER:?set GHCR_OWNER}/trackledger-backend:${TRACKLEDGER_VERSION:?set TRACKLEDGER_VERSION}
    user: "${PUID:-10001}:${PGID:-10001}"
    command: [worker, --pool, analysis]
    environment:
      DB_HOST: db
      DB_NAME: ${DB_NAME:-trackledger}
      DB_USER: ${DB_USER:-trackledger}
      DB_PASSWORD: ${DB_PASSWORD:?set DB_PASSWORD}
      DATABASE_URL: ${DATABASE_URL:-}
    volumes:
      - ${MUSIC_PATH:?set MUSIC_PATH}:/music:ro
      - ${ASSETS_PATH:?set ASSETS_PATH}:/assets:rw
    depends_on:
      db: {condition: service_healthy}
    restart: unless-stopped
  media:
    image: ghcr.io/${GHCR_OWNER:?set GHCR_OWNER}/trackledger-backend:${TRACKLEDGER_VERSION:?set TRACKLEDGER_VERSION}
    user: "${PUID:-10001}:${PGID:-10001}"
    command: [worker, --pool, media]
    environment:
      DB_HOST: db
      DB_NAME: ${DB_NAME:-trackledger}
      DB_USER: ${DB_USER:-trackledger}
      DB_PASSWORD: ${DB_PASSWORD:?set DB_PASSWORD}
      DATABASE_URL: ${DATABASE_URL:-}
    volumes:
      - ${MUSIC_PATH:?set MUSIC_PATH}:/music:ro
      - ${ASSETS_PATH:?set ASSETS_PATH}:/assets:ro
    depends_on:
      db: {condition: service_healthy}
    restart: unless-stopped
  metadata:
    image: ghcr.io/${GHCR_OWNER:?set GHCR_OWNER}/trackledger-backend:${TRACKLEDGER_VERSION:?set TRACKLEDGER_VERSION}
    user: "${PUID:-10001}:${PGID:-10001}"
    command: [worker, --pool, metadata]
    environment:
      DB_HOST: db
      DB_NAME: ${DB_NAME:-trackledger}
      DB_USER: ${DB_USER:-trackledger}
      DB_PASSWORD: ${DB_PASSWORD:?set DB_PASSWORD}
      DATABASE_URL: ${DATABASE_URL:-}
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
    user: "${PUID:-10001}:${PGID:-10001}"
    command: [worker, --pool, execution]
    environment:
      DB_HOST: db
      DB_NAME: ${DB_NAME:-trackledger}
      DB_USER: ${DB_USER:-trackledger}
      DB_PASSWORD: ${DB_PASSWORD:?set DB_PASSWORD}
      DATABASE_URL: ${DATABASE_URL:-}
    volumes:
      - ${MUSIC_PATH:?set MUSIC_PATH}:/music:rw
      - ${VAULT_PATH:?set VAULT_PATH}:/vault:rw
      - ${ASSETS_PATH:?set ASSETS_PATH}:/assets:ro
    depends_on:
      db: {condition: service_healthy}
    restart: unless-stopped
```

Web container serves static SPA and proxies `/api` to backend on internal network. Use one migration task before workers become ready, with a schema-version readiness gate. In actual deployment use the approved single database role exception in 0.1 only (ADR-0004); from 0.2 require separate least-privilege database roles/credentials for migrations, API and workers. Document upgrade/bootstrap of roles without destroying existing data. Use non-root UID/GID matching NAS ACLs, dropped capabilities, no Docker socket, read-only root filesystems where compatible, writable temp mounts and resource limits. Database port is not published. Require an explicit BIND_ADDRESS: use the NAS LAN IP for direct browser access or a suitable reverse-proxy topology; loopback is appropriate only for a proxy running on the NAS host. Document TLS and authentication. Only the metadata worker makes outbound requests; the API and the other workers need none. It has no music mount. Separate executor network from provider egress where practical. Keep the application rollback backup vault outside the music tree; quarantine is a reserved subdirectory within the existing music mount and requires no additional mount. Validate source, quarantine and backup vault identity and capacity before enabling execution; avoid accidental empty bind mounts. Omission of the executor from the default production stack is the primary deployment gate; an optional Compose profile is a secondary gate, plus in-app execution enable flag and explicit batch confirmation. Use secrets files or supported secret mechanism for deployment; `.env` is local-only and gitignored.

Synology target: x86-64 DS1621+, one analysis worker that runs one job at a time, metadata concurrency governed by provider limits, single executor. Tune by measured CPU, I/O and memory; no assumed throughput. Use direct NAS bind mounts, not SMB from a client. Keep DB and vault on persistent storage; snapshots are optional additional protection, not a substitute for recoverable application backups.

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
| `VAULT_PATH` | Separate persistent application rollback backup directory only (0.7+); never used as the quarantine destination |
| `DB_NAME` | Database name, default `trackledger` |
| `DB_USER` | Single application role in 0.1, default `trackledger`; 0.2 role-specific credentials replace shared runtime access |
| `DB_PASSWORD` | Deployment-specific database password; required in 0.1 |
| `DATABASE_URL` | Optional explicit DSN override, per ADR-0003; otherwise assemble from discrete variables with percent-encoding. Role-specific connections from 0.2; never a published host port |
| `PUID` / `PGID` | Backend runtime numeric user/group IDs, default `10001`/`10001`; configurable to match host ACLs |
| Owner username/password variables (0.2) | Required deployment-configured credentials for single-owner authentication; no defaults. Exact names documented by implementation |
| `BIND_ADDRESS` | Explicit NAS LAN IP or appropriate proxy-facing bind address |
| `WEB_PORT` | Published host port, default `8080`; internal web port remains `8080` |

Pre-create and validate host directories, permissions, capacity and non-overlap with the music tree; prefer long-form bind mounts with `create_host_path: false` where supported by the tested Portainer/Compose version. Back up PostgreSQL using supported database backup procedures, not a live raw directory copy. Preserve the same paths on updates; do not change PostgreSQL major version without a migration plan. All published host ports must be environment-configurable. API, database and workers need no published ports; keep internal service ports stable and use service DNS names. Any future optional published port must be explicitly enabled and configurable. Examples are illustrative, not actual NAS paths. Portainer environment variables are configuration, not a dedicated secret vault; restrict administrator access and prefer supported secret files where practical.

Backend runtime identity is shared across API, analysis, media and metadata workers and migration service using the shared Compose backend fragment. Validate non-root IDs, music readability and assets permissions; document preparation of the dedicated assets directory for the selected identity. Do not change ownership or ACLs of the music library automatically. PostgreSQL and web container identities remain independent. Test both default and overridden backend identities.

Local development uses `compose.dev.yaml` with build overrides and developer-specific settings; production configuration must remain independently usable without those overrides.

## 4. Data model and invariants

Expose one library in the 0.2 UI while retaining the library entity and library-scoped catalogue keys. Use UUIDs for stable identities, optional short display IDs, UTC timestamps, explicit schema versions. Store paths relative to library root; preserve original spelling, with separate normalized collision keys. JSONB for variable source evidence and native metadata descriptors; indexed typed columns for frequently queried fields. Binary assets in managed content-addressed storage (SHA-256), not duplicated in rows. No user-file bytes in logs. Store raw native metadata blocks or byte-range captures where feasible, preserving unknown entries; parsed JSON alone is not lossless, and the limits of what the parser captured are recorded rather than implied.

**The catalogue data model is format-neutral.** Identity, hashing, revisions, scan lifecycle, search, grouping and the asset store know nothing about which formats exist. Everything format-specific is confined to a reader behind one shared observation contract, and which formats are supported is declared in exactly one place. From 0.2.5 that is MP3, FLAC and M4A; adding a format means adding a reader and a registry entry, not changing the schema.

**Container and audio codec are separate observed fields**, because an extension establishes neither. `.m4a` carries lossy AAC or lossless ALAC, and that distinction is the point of supporting the format. Each revision records container, codec family, a detailed codec descriptor as read, a lossless/lossy/unknown classification, bit depth where the codec makes it meaningful, and **how its bitrate was obtained** — a container-declared bitrate may describe the decoded stream rather than what is stored, so the value is useless without its provenance. See [ADR-0015](adr/0015-bitrate-is-not-comparable-across-codecs.md).

**Each revision records the version of the reader that produced it, and reader versions are per format.** An incremental scan reuses an observation only when size, mtime *and* the stored reader version match what that file's format currently requires, which is what allows a newly supported format to be reprocessed without the file having changed and without invalidating observations of formats whose reader did not change. Because the same content hash at the same path is one observation by design, a newer reading of unchanged bytes refreshes that revision and replaces its derived rows rather than inserting a duplicate. See [ADR-0014](adr/0014-per-format-reader-versions.md).

**Files are classified by kind as well as by state.** State says whether the file is there; kind says whether the catalogue could ever read it — supported audio, unsupported audio, ancillary or other. Kind is judged from the extension during traversal, so it records what a file claims to be, while parse status records what it turned out to be. The pair "supported format, state unsupported" identifies a file inventoried before its format was readable, and is what makes promotion observable.

| Entity | Principal fields / relationships |
|---|---|
| library | id, root key, mount identity, config, scan exclusions |
| scan_run | id, library, mode, coverage, status, counts, start/end |
| file | id, library, relative path, current_revision_id, state (present/missing/quarantined/unsupported), kind (audio_supported/audio_unsupported/ancillary/other), last_seen_run; unique active path per library |
| file_revision | id, file_id, stat identity, size, mtime_ns, full SHA-256, payload hash + algorithm version, parse status, container, audio codec, lossless classification, bit depth, bitrate and its source, reader version; one observation per content hash per path |
| file_tags | revision_id, normalized artist/title/album/version etc., native entry list with original spelling, case, order, multiplicity and asset references, and which native metadata vocabulary was present (ID3 version, Vorbis comment, MP4 atoms) |
| audio_analysis | one reading of each kind for one revision: tempo, key, bandwidth, clipping or where the high sound stops; outcome measured, unknown, failed or unavailable; value, level, method and version; and the encoded audio it was taken from, so the same audio is measured once. See [ADR-0104](adr/0104-every-measurement-of-the-audio-is-one-kind-of-record-kept-for-the-audio.md) |
| file_peaks | one current peak envelope per revision: status, generation, algorithm/version, configuration hash, the bucketed min/max payload as `BYTEA`, bucket count, sample rate, channels, sample count, decoded duration, truncation and the generation cost. A **display artefact, not evidence** — never grouped, never counted by `analysis_run`, and never interchangeable with an acoustic fingerprint. Cascades from the revision. See [ADR-0023](adr/0023-peak-envelopes-are-a-per-revision-cached-artefact.md) |
| recording | id, canonical user-approved fields, identity status; may be unresolved |
| recording_file | recording_id, file_id, evidence, decision status; not assigned as confirmed from weak similarity |
| release / release_track | source namespace and IDs, release identity, edition, artwork, disc/track position, recording relationship; support same recording on many releases |
| asset | hash, size, MIME, dimensions, storage key, provenance/license notes |
| file_artwork | revision_id, asset_id, picture type where the format provides one, order, descriptor, native source structure |
| metadata_lookup_item | the files one lookup still has to answer; a row is removed when its file is done, so a restart resumes and an outage leaves files waiting |
| metadata_result | one current result per file: matched, ambiguous or unmatched, the reason, how identifying by sound went if it was tried, and the facts it used (revision, artist and title in the file, approvals, rules version). Out of date is judged when read. See [ADR-0058](adr/0058-a-result-is-out-of-date-by-the-facts-it-used.md) |
| metadata_candidate | belongs to a result: provider, recording ID, title, version, artist credit, duration, ISRCs, releases seen, how it was found, whether its sound matches too, when it was fetched, and the comparison with the file. Does not expire. See [ADR-0056](adr/0056-provider-answers-expire-and-a-files-result-does-not.md) |
| metadata_decision | the owner's answers about a file's metadata: match accepted or none right, candidate rejected, field typed or locked, release chosen, front cover used, kept or removed. A log with one active answer per question, holding its own copy of accepted values and the revision answered about. See [ADR-0059](adr/0059-the-owners-metadata-answers-are-a-log-about-the-file.md) |
| metadata_album | the release suggested for a track's accepted recording, or why there is none, with the alternatives. Replaced by each search; never an answer. See [ADR-0066](adr/0066-the-earliest-official-artist-album-wins-and-an-unclear-date-goes-to-review.md) |
| metadata_accept_preview / metadata_accept_preview_item | the frozen membership of one bulk acceptance of matches or of albums, with what was skipped. See [ADR-0063](adr/0063-matches-can-be-accepted-in-bulk-and-only-respelled-that-way.md) |
| file_evidence | one current row per (revision, mechanism): status, value, **comparison domain**, algorithm, version, configuration hash, measurements and limitations. Cascades from the revision. A mechanism's value is indexed for equality **if and only if that mechanism has a grouping relation**, and such a value is constrained to a length an index can hold; a fingerprint is neither, because it is compared by alignment and coverage rather than equality. See [ADR-0025](adr/0025-equality-indexes-cover-only-grouped-mechanisms.md) |
| evidence_block | blocking keys per revision, by kind; what keeps candidate generation sub-quadratic |
| duplicate_edge | canonically ordered pair of revision IDs, method/version, configuration hash, evidence, classification, score; unique pair/method. **Non-transitive mechanisms only** |
| duplicate_group / member | an equality group and its members. Identity is a **derived** key — `relation:domain:value` — never a generated id, so decisions survive regrouping. One group and N members, never N² pairs |
| keeper_recommendation | per group key: outcome, recommended file, reason code and the full ranking trace it was computed from |
| review_decision / pair_decision | durable owner intent, scoped to the revision decided against; revoked with a timestamp, never deleted |
| inheritance_suggestion | target, source, field, proposed value, conflicts, rationale and whether the owner accepted it |
| declined_value | a value the owner refused from any copy of a track: field, value or image hash, and the audio it was refused for. A revocable log. See [ADR-0091](adr/0091-a-declined-value-is-remembered-for-the-audio-not-the-copy.md) |
| analysis_run | mode, mechanisms, status, coverage, per-outcome counters including caps that fired |
| library_operation | exclusive reservation per library, fenced by the owning job's lease |
| policy | one row per version of each rule-set kind (duplicate eligibility, keeper ranking, metadata preference, path naming, credit format): version, rules, content hash, origin. Append-only. Only the path-naming and credit-format kinds are appended by the owner's request; the others only by the migration task. See [ADR-0030](adr/0030-rule-sets-are-append-only-versions.md) |
| simulation_run | one execution of the rule sets: status, the versions used, counts, and what was held with its reasons |
| metadata_problem | what the last simulation found wrong with a track's tags, or with a proposed value: field, kind, reason, value. Replaced by each run. See [ADR-0070](adr/0070-tag-problems-are-found-by-the-simulation-and-missing-values-stay-live.md) |
| track_artist | which artist each credited name in a track's tags belongs to, and how it is written there. Worked out by each simulation from accepted matches; never an answer. See [ADR-0076](adr/0076-an-artist-is-the-providers-id-on-an-accepted-match-never-a-name.md) |
| artist_mapping | the owner's choice of one name for one artist, and which spellings to change or keep. A log with one active row per artist. See [ADR-0077](adr/0077-a-mapping-gives-one-artist-a-name-and-merges-nobody.md) |
| metadata_rule | a rule the owner saved: name, folder or whole library, and what it does (accept strong matches, accept clear albums, keep a field's values). One row per version, one active. See [ADR-0081](adr/0081-a-rule-is-asked-for-by-name-and-accepts-only-certain-matches.md) |
| metadata_rule_answer | what an active rule accepts for a track. Derived by the worker, never the owner's word. See [ADR-0080](adr/0080-a-rules-answers-are-kept-apart-and-give-way-to-the-owners.md) |
| metadata_manual_search | one search by hand for one track, and what it found. See [ADR-0083](adr/0083-a-search-by-hand-waits-in-the-same-queue.md) |
| action | a proposal: type, target file, expected revision, canonical parameters, proposed before/after, evidence class, reasons, evidence fingerprint, status. The id and idempotency key are **derived** from those inputs and the content is never updated. See [ADR-0029](adr/0029-proposal-identity-is-derived.md) |
| action_policy | the rule-set versions a proposal was produced under |
| action_dependency | predecessor/successor IDs; validated acyclic. The predecessor must be decided, and if approved completed, first |
| action_move | what a planned move rests on: the time of its preview, the reserved places then, and its destination and folders in the form used to compare names. Replaced when the same move is planned again. See [ADR-0094](adr/0094-a-planned-move-is-identified-by-its-file-and-its-two-paths.md) |
| action_decision | the owner's approvals and rejections: one active per action, revoked with a timestamp, never deleted. Separate from `action.status`, which says only whether the proposal is current. See [ADR-0033](adr/0033-owner-decisions-are-a-log-beside-the-proposal.md) |
| decision_preview / decision_preview_item | the frozen membership of one bulk decision, with each exception and skip reason; kept once confirmed. Not an execution batch. See [ADR-0034](adr/0034-bulk-decisions-act-on-a-stored-preview.md) |
| path_preview / path_preview_item / path_preview_clash | the newest library-wide path preview: the template and approved state it used, one row per track with present and projected path and outcome, and each clash with its files. A report, not a proposal. See [ADR-0051](adr/0051-a-path-preview-is-computed-once-and-stored.md) |
| batch / batch_action | one open batch per library: an ordered copy of each operation with its source hashes, dependencies and the approval relied on, sealed by a manifest hash; confirmation and closing times. Draft, confirmed, discarded and withdrawn are read from those times. No execution state exists until 0.7. See [ADR-0042](adr/0042-a-batch-is-a-frozen-copy-with-a-manifest-hash.md) |
| operation_journal | operation ID, action ID, step, expected/actual hashes, temp/backup paths, result, timestamp; append-only |
| backup / quarantine_entry | original file/path, hash, backup vault location or in-library quarantine relative path, verified state and restore status |
| job / job_item | pool, kind, payload, state, lease token/expiry, attempts, priority, progress, not_before, error |
| provider_consent | whether the owner has turned a provider on, and when. Written only by the owner's request. See [ADR-0055](adr/0055-provider-consent-is-stored-and-only-the-owner-writes-it.md) |
| provider_cache / provider_throttle | provider, request, found or empty, extracted answer, fetched and expiry times; the earliest time of the next request, and when and why the provider last refused the credentials |
| release_cover | what the Cover Art Archive gave for one release: found with its asset, not found until a date, or failed with a reason. See [ADR-0099](adr/0099-a-covers-outcome-is-kept-once-per-release.md) |
| audit_event | actor, event, target, timestamp, correlation ID, sanitized detail |

File IDs persist across app-managed moves. External rename detection uses unique strong identity evidence and must not merge ambiguous copies. New bytes at same path create a new revision and invalidate pending actions. Size/mtime are fast incremental hints, not proof; offer full verification scans and mandatory strong checks before writes. Missing files only inferred after complete successful coverage of relevant subtree. Database constraints, optimistic revision checks and transactions enforce one active execution reservation per file, unique idempotency keys and valid state transitions. Recordings are not forced one-to-one with releases.

## 5. Job orchestration

PostgreSQL queue using short transactions with `SELECT ... FOR UPDATE SKIP LOCKED`; atomic claim increments attempt and assigns lease token/expiry. Workers heartbeat and checkpoint per file/item. Never hold transaction locks during external requests or audio analysis. Completion requires matching lease token; stale workers cannot commit results. Expired analysis jobs are eligible for bounded retry; expired execution jobs enter recovery/reconciliation rather than blind replay. Use advisory locks or explicit reservations for scans and writes where appropriate. Lease fencing alone cannot prevent stale filesystem writes; executor also holds an OS-level exclusive lock on a persistent vault lock file for its lifetime, and only one executor is supported initially.

**The API limits each database statement to 30 seconds; workers and migrations have no limit.** A worker's set-wide statements grow with the library, no caller is waiting on them, and a job can be cancelled between them. The limit is a connection startup option rather than a `SET`, because the first rollback undoes a `SET`. Error text leaves the API only through `redaction.public_error`.

**Pools separate workloads by latency profile, not only by resource.** `analysis` and `metadata` exist from 0.1; `media` is added in 0.3.5 and `execution` remains absent until 0.7. A peak envelope is requested interactively by someone who has just pressed play, while a duplicate analysis sweeps 45,000 files for hours holding the single library reservation — so they cannot share a pool and a concurrency knob without the interactive request becoming indefinite. A media job reads one file read-only and produces a display artefact; it therefore does **not** take the library operation reservation, and a concurrent revision replacement is fenced by a generation counter on the cached row rather than by excluding the scan. See [ADR-0023](adr/0023-peak-envelopes-are-a-per-revision-cached-artefact.md).

**A metadata lookup is one resumable job in the `metadata` pool.** One runs at a time for a library. It takes no library operation reservation, so scans and analyses run beside it. It works through a stored list of files and removes each when done; an outage ends the attempt and leaves the rest on the list.

Job states: queued, running, pause_requested, paused, cancel_requested, cancelled, succeeded, failed. Pause/cancel cooperatively at safe item boundaries; execution never interrupted mid-critical step intentionally. Root job aggregates item counts, skipped/errors and retryable failures. Use bounded batches, priority and `not_before` for exponential backoff with jitter. On restart reconcile leases and journals. Do not pre-enqueue millions of pairwise comparisons. Deduplicate work by (kind, input revision, algorithm version, configuration hash). Retain recent job detail and aggregate history; configurable cleanup does not remove decisions or required journal records.

## 6. Scan and analysis pipeline

From 0.2, scans require explicit owner initiation. No automatic scan on startup or deployment. Default incremental scans reuse unchanged observations using stat hints **and** the per-format reader version, so an unchanged file is re-read when its format's reader has changed or its format has become supported; full verification explicitly re-reads and rehashes accessible files regardless of stat hints. Persist scan mode, checkpoint and coverage, prevent overlapping conflicting scans for a library, and apply missing-file reconciliation only to successfully covered paths. Keep resource limits configurable with conservative defaults. The 0.2 scope is steps 1, 2 and 4 below; encoded-payload extraction and fingerprinting begin in 0.3, calculated enrichment in 0.6.

1. Walk allowed tree without following symlinks; prune the reserved quarantine subtree (default `_quarantine`) and configured directory exclusions before enumeration, even if the quarantine directory has not yet been created. Retain exclusions for previous quarantine locations still containing quarantined files; excluded paths are not evidence of missing files. Validate paths against root escape, symlink aliases and root selection. Record coverage and errors; classify each entry by kind from its extension, case-insensitively, as supported audio, unsupported audio, ancillary or other. Scan outcome counters reconcile with files seen: every entry lands in exactly one of added, updated, unchanged, unsupported, re-read or failed. Use bounded producer/consumer queues and stable path keys.
2. Stat/open safely, stream SHA-256; verify file identity and size/mtime before and after reads. If changed, discard observation and retry later. Parse via Mutagen, with FFprobe reserved for the release that first needs it (argument arrays, timeout, bounded output, no shell; see [ADR-0009](adr/0009-no-ffmpeg-in-release-0-2.md)). Dispatch to a per-format reader chosen from the extension: the extension decides which reader is asked, and the reader decides what the file actually is, so a supported extension over an unparseable stream is a recorded malformed outcome and claims no container, codec or audio properties. Capture native metadata — ID3 frames, Vorbis comments in their original case with repeats preserved, MP4 atoms including freeform ones — plus embedded artwork and measured technical fields; parsing failures remain visible, and native fields, blocks or atoms the reader cannot represent are recorded as present-but-not-captured. Map native values into shared searchable fields without discarding originals or flattening conflicts. Persist original observations separately from searchable normalized fields. Store embedded artwork by content SHA-256 with per-revision associations, preserving original bytes, declared MIME, and the native picture type, description and order where the format provides them; identical bytes are one asset across files and across formats. Where a format carries no picture type — an MP4 `covr` atom carries image bytes and nothing else — record its absence rather than asserting a front cover. Generate bounded thumbnails with safe decoding and atomic asset publication; record failures, validate dimensions and size, and avoid repeated storage of identical images. Workers write application assets only; API serves authorized thumbnails from read-only assets.
3. Extract the encoded audio frame sequence **per container and codec**, excluding that format's recognised metadata structures — ID3v1/v2 and APE for MP3, metadata blocks for FLAC, non-audio atoms for MP4 — with an explicitly versioned, format-specific algorithm. A payload hash is comparable only with another produced by the same algorithm version for the same codec; equal hashes from different algorithms are not evidence of anything. Validate against diverse fixtures including VBR headers, padding and malformed files. Fail closed if payload boundaries uncertain. Do not claim decoded-audio equivalence from encoded-payload hash; do not hash arbitrary FFmpeg re-encoded output and call it original payload.
4. Commit immutable revision only when stable; reuse results on unchanged revision and version. Stage expensive analysis separately.
5. Generate Chromaprint fingerprints locally (`fpcalc` or binding), record algorithm version, analyzed duration and whether truncated. For local duplicate matching use full/segmented analysis as needed; AcoustID lookup fingerprints may have different duration requirements. Index candidate buckets from fingerprint landmarks or suitable similarity index; verify aligned similarity and duration before classification. Do not compare fingerprint strings via ordinary string distance.
6. Compute optional BPM/key and quality hints in a separate, owner-started job. **BPM and key are built in 0.6.1**: FFmpeg decodes the middle six minutes once; our own code measures tempo ([ADR-0102](adr/0102-tempo-is-measured-by-our-own-code-and-half-and-double-are-always-shown.md)) and libKeyFinder the key ([ADR-0101](adr/0101-key-comes-from-libkeyfinder-built-by-us-and-run-as-a-separate-program.md)). The job holds no reservation and gives way to other work ([ADR-0105](adr/0105-measuring-holds-no-reservation-and-gives-way-to-other-work.md)). **Quality signs are built in 0.6.2** by the same job, in the same decode when both are wanted: bandwidth, clipping and, for lossless files, where the high sound stops, without ever suggesting a lossy source ([ADR-0107](adr/0107-trackledger-never-says-a-lossless-file-came-from-a-lossy-source.md)). They are never scored and never affect a recommendation ([ADR-0108](adr/0108-signs-of-poor-audio-are-shown-and-never-scored-or-used-to-choose-a-copy.md)). Do not promise key accuracy, BPM certainty or transcode detection.

**Implemented in 0.3, with the semantics settled.** Steps 3 and 5 above are built; the hash domains are in [ADR-0017](adr/0017-encoded-payload-hash-domains.md), the grouping model in [ADR-0018](adr/0018-equality-groups-and-fuzzy-pairs.md), the reservation in [ADR-0019](adr/0019-one-library-operation-at-a-time.md), the quality rules in [ADR-0020](adr/0020-cross-codec-quality-is-held-for-review.md) and the acoustic thresholds in [ADR-0021](adr/0021-fingerprint-thresholds-and-coverage.md). Four things are worth stating here because they are not obvious from the tier list. **Decoded comparison runs for lossless codecs only**, because for lossy audio it can only confirm what payload equality already established or find nothing. **A payload or decoded digest carries a comparison domain** — algorithm, version and codec, or sample format, rate and channels — which forms part of the group key, so incomparable digests cannot be grouped by construction. **Acoustic coverage is measured against the longer fingerprint**, or a short edit matching the opening of a long mix would read as a full-track match. And **a pair already in an equality group does not also become a candidate**, because one relationship with several kinds of evidence is one question, not several. One consequence is worth stating because getting it wrong stopped a real library from completing a run: **equality indexes cover only the mechanisms that have a grouping relation**, which are byte, payload and decoded. A fingerprint is a vector of thousands of sub-fingerprints, it exceeds what a btree entry can hold for any track longer than about half a minute, and nothing would read such an index anyway — because fingerprints are compared by alignment and coverage. The indexable mechanisms' values are additionally constrained to a length an index can hold, so an unindexable value is a rejected write rather than a failure at the end of a long run. See [ADR-0025](adr/0025-equality-indexes-cover-only-grouped-mechanisms.md).

**Peak envelopes sit outside this pipeline, and that is deliberate.** From 0.3.5 a min/max amplitude envelope over time buckets is generated from decoded audio for one file at a time, on demand, when something asks to display it — never by a scan, never by an analysis run and never as a library-wide sweep. It is cached per revision with its own algorithm version, invalidated lazily at read time when the revision or the version moves, and collapsed to a single generation per revision by an atomic pending row. It is produced by the same bounded-subprocess FFmpeg pattern as decoded comparison, with no downmix, no resampling and no normalisation, because an envelope that has been averaged or normalised cannot be compared between two copies. It is not evidence, it is not a fingerprint, and nothing may group by it. See [ADR-0023](adr/0023-peak-envelopes-are-a-per-revision-cached-artefact.md).

Local matching tiers: byte-identical, encoded-payload-identical, decoded-identical, probable same recording, related/ambiguous, text-only candidate. Exact hashes are strong identity evidence, not permission to remove files with different contextual value. Normalize text with Unicode normalization and casefold, preserve original strings and version/remix tokens; RapidFuzz for ranked text candidates. Block by normalized tokens, duration bands and fingerprint candidates; cap/flag oversized blocks, avoid O(n²) full-library work. Separate evidence score from calibrated probability. Version score features/weights and evaluate on labelled fixture pairs. Do not transitively merge fuzzy edges; exact equivalence groups can use union-find, fuzzy groups are review neighborhoods with explicit pair decisions. Keeper ranking transparent, valid/playable audio first, then actual quality evidence, then reliable metadata, artwork, preferred location and deterministic tie-breaker; user-overridable; prevent removal of sole survivors across overlapping groups. Quality comparison is codec-aware: bitrate compares only within comparable encodings, a lossless codec is not evidence of lossless provenance, and cross-codec cases that cannot be settled on evidence are held for review rather than decided by a number. There is no composite cross-codec quality score.

## 7. Providers and enrichment

Adapter contract, as built in 0.5.0: search by text, look up by recording ID, look up by ISRC. From 0.5.2 also page through a recording's releases and read one release's track list. Each returns typed records and one outcome: found, no match, transient, throttled, permanent or authentication. From 0.5.6 AcoustID shares the sending half of the contract and answers a fingerprint with recording IDs. From 0.6.0 the Cover Art Archive shares the sending half too and answers a release ID with one image.

Initial providers: MusicBrainz recording/release search and lookup, AcoustID identification, Cover Art Archive release cover lookup. Use existing IDs and local duplicate evidence to reduce calls; cache answers by request. MusicBrainz is in use from 0.5.0 and AcoustID, optionally, from 0.5.6; their terms, and what is sent to each, are in [PROVIDERS.md](PROVIDERS.md). MusicBrainz allows one request a second per address and AcoustID about three a second per user, each held by its own shared throttle across workers ([ADR-0054](adr/0054-the-request-limit-is-one-database-row.md)). The Cover Art Archive is used, optionally, from 0.6.0, at just under one release a second. Do not assume multiple API results equal multiple matched tracks. At one request/second, 20k distinct single requests alone require ~5.6 hours, so schedule resumable lookup work. No quota evasion through extra workers or keys. Honor Retry-After; bounded retry with jitter; cache misses with shorter TTL; respect licensing/caching restrictions and attribution. Provider outages never block local scans. Optional additional providers need explicit enablement and documented terms.

Lookups are off until the owner turns the provider on ([ADR-0055](adr/0055-provider-consent-is-stored-and-only-the-owner-writes-it.md)). Requests go over HTTPS to one fixed host, follow no redirect (covers excepted, below), and never carry a path, a filename or audio ([ADR-0053](adr/0053-providers-are-called-with-the-standard-library.md)). The artist and title sent are the approved ones, chosen through the enrichment selection of [ADR-0039](adr/0039-the-simulator-reads-only-observed-state.md). A match is judged on artist, title, version and duration, never on the provider's score ([ADR-0057](adr/0057-a-match-is-judged-by-comparison-never-by-the-provider-score.md)). 0.5.0 finds and explains matches. From 0.5.1 the owner answers them: an accepted match or a typed value becomes a proposal at the next simulation, a locked field is never proposed for, and nothing is written to a file ([ADR-0059](adr/0059-the-owners-metadata-answers-are-a-log-about-the-file.md), [ADR-0061](adr/0061-a-typed-value-or-a-lock-settles-a-field.md)). Only artist and title come from a match ([ADR-0062](adr/0062-accepting-a-match-fills-blanks-unless-told-to-replace.md)).

**Albums, from 0.5.2.** The recording is settled first and the release second. An existing album is kept, and an album offered by a copy comes before a search. For an accepted recording with neither, the complete release list, usually already stored with the match, is read and the earliest official artist album suggested, then the earliest single or EP ([ADR-0064](adr/0064-an-album-is-looked-for-only-where-the-recording-is-settled-and-none-is-present.md), [ADR-0065](adr/0065-a-release-list-counts-only-when-it-is-known-to-be-complete.md), [ADR-0066](adr/0066-the-earliest-official-artist-album-wins-and-an-unclear-date-goes-to-review.md)). One edition supplies album, album artist, year, track and disc number ([ADR-0067](adr/0067-one-edition-supplies-the-track-number-and-year.md)). The owner accepts the release, which becomes one proposal ([ADR-0068](adr/0068-a-chosen-release-is-one-answer-and-one-proposal.md)). Anything unclear is reviewed or stays blank.

**Tag problems, from 0.5.3.** Each simulation reports stand-in, malformed and contradicted values, and names spelled more than one way. A value is reported only on evidence, never for being unusual ([ADR-0071](adr/0071-a-tag-is-called-wrong-only-on-evidence-and-never-for-being-unusual.md)), and spellings are never merged ([ADR-0072](adr/0072-spelling-differences-are-reported-across-the-library-and-never-merged.md)). No provider is needed.

**Credits, from 0.5.3.** Featured artists become one `(feat. Name)` in the title, followed by the version in parentheses. A guest needs a written marker or an accepted match's credit; joint credits and band names are left alone and anything unclear is reviewed ([ADR-0073](adr/0073-only-a-written-marker-or-an-accepted-match-makes-a-guest.md)). Artist and title form one proposal, made after every other value is settled ([ADR-0074](adr/0074-tidying-comes-last-and-proposes-artist-and-title-together.md)). The owner can turn it off ([ADR-0075](adr/0075-the-credit-convention-is-its-own-rule-set-on-by-default.md)).

**Artists, from 0.5.4.** An artist is a provider's ID on an accepted match, never a name ([ADR-0076](adr/0076-an-artist-is-the-providers-id-on-an-accepted-match-never-a-name.md)). The owner chooses one name per artist and which spellings to change ([ADR-0077](adr/0077-a-mapping-gives-one-artist-a-name-and-merges-nobody.md)); unmatched tracks are covered only by a spelling the owner ticks ([ADR-0079](adr/0079-an-unmatched-track-joins-an-artist-only-by-the-owners-word.md)). Names go through the same rewrite as credits ([ADR-0078](adr/0078-chosen-names-go-through-the-one-artist-and-title-rewrite.md)).

**Bulk review and rules, from 0.5.5.** Matches are reviewed by state, strength ([ADR-0082](adr/0082-the-strength-of-a-match-is-one-of-three-named-reasons.md)), source, field, problem, folder and recording, and accepted from a stored preview. A saved rule can accept strong matches found later ([ADR-0081](adr/0081-a-rule-is-asked-for-by-name-and-accepts-only-certain-matches.md)). An effective match or release is the owner's answer if there is one, else a rule's ([ADR-0080](adr/0080-a-rules-answers-are-kept-apart-and-give-way-to-the-owners.md)); every reader must use that one definition. A search by hand joins the running lookup ([ADR-0083](adr/0083-a-search-by-hand-waits-in-the-same-queue.md)).

**Identifying by sound, from 0.5.6.** Where identifiers and text leave no single match, or the owner asks for one track, the metadata worker re-encodes the fingerprint the analysis stored and asks AcoustID ([ADR-0086](adr/0086-the-acoustid-fingerprint-is-made-from-the-stored-one.md), [ADR-0087](adr/0087-sound-is-the-last-step-of-a-lookup-and-never-stops-it.md)). It needs two keys from the owner ([ADR-0089](adr/0089-the-owner-supplies-both-acoustid-keys.md)) and has its own switch. The recording IDs it returns are looked up in MusicBrainz and judged like any other, and sound alone never makes a match ([ADR-0088](adr/0088-sound-alone-never-settles-a-match.md)). A refused key stops AcoustID for that run and is shown to the owner ([ADR-0090](adr/0090-a-refused-key-stops-the-provider-for-the-run-and-is-remembered.md)).

**Covers, from 0.6.0.** For a track whose release is settled, the metadata worker can ask the Cover Art Archive for that release's front cover, once per release and never for another edition ([ADR-0096](adr/0096-a-cover-comes-only-from-the-exact-chosen-release.md)). It has its own switch. The 500-pixel image is kept as received ([ADR-0097](adr/0097-the-500-pixel-cover-is-used-as-it-was-received.md)). Redirects are followed only within the archive, over HTTPS, each one checked ([ADR-0098](adr/0098-a-cover-request-follows-redirects-only-inside-the-archive.md)); size, pixels and time are bounded and only a JPEG or PNG that decodes is stored, in the same content-addressed store as embedded pictures. The outcome is kept per release ([ADR-0099](adr/0099-a-covers-outcome-is-kept-once-per-release.md)). The owner uses, keeps or removes a front cover, and only that answer makes a proposal ([ADR-0100](adr/0100-an-answer-about-a-cover-settles-the-artwork-and-ends-with-its-release.md)). The metadata worker already has the assets directory and still has no music mount.

Reconciliation (later releases): Musical results must survive independently of TrackLedger via standard ID3 frames and embedded artwork; verify with independent readback. evaluate version markers, duration, artist credits, title, IDs and existing context. Keep distinct candidate fields, competing alternatives, uncertainty and reasons. Manual locks outrank subsequent automated candidates. No release certainty from fingerprint alone. Field policies permit fill blanks/normalize/replace with verified source. Artwork candidates require release evidence, MIME and dimension validation; no arbitrary URL fetches (allowlisted provider hosts, redirect validation, private-network blocking, byte/pixel limits). External content and tags are untrusted input. Optional LLM adapter accepts minimal text and returns schema-validated search hints; no audio, credentials, arbitrary tools or write access; default disabled.

## 8. Planning and projected state

Action types: `SET_TAG_FIELDS`, `SET_ARTWORK`, `MOVE_FILE`, `QUARANTINE_FILE`, `RESTORE_FILE`, `RESTORE_REVISION`. Each has versioned typed parameters, source revision/hash, target path when applicable, preconditions, evidence, before/after, policy version, dependencies and idempotency key. Do not allow arbitrary commands. Action lifecycle: proposed → approved/rejected; approved → proposed (revoke) or stale; approved → queued (explicit batch confirmation); queued → executing → verified/failed/blocked/recovery_required. Rollback is a separate linked action, not erasure of history. Approval applies to exact parameters and revision; edits require reapproval. The first two steps of this lifecycle are stored as two facts: whether the proposal is current, on `action`, and what the owner decided, in `action_decision` ([ADR-0033](adr/0033-owner-decisions-are-a-log-beside-the-proposal.md)). Two proposals that contradict each other can never both be approved ([ADR-0035](adr/0035-contradictory-proposals-cannot-both-be-approved.md)).

Projection is a pure read model applying selected actions in dependency order to observed catalogue snapshots. Keep observed state unchanged. Return conflicts explicitly, computed from the current proposals rather than stored: incompatible tags, colliding destinations, move cycles, keeper removed, stale source, missing backup. Never resolve collisions silently. Simulate policy before generating actions; use stable keys from canonical parameters and revision to avoid duplicates. Use real counts and unique files for impact estimates; storage usage is informational only and no storage savings projection is required. Organisation templates use approved projected tags and must not target excluded or reserved paths. Provide observed/approved/all-proposed views, with unresolved conflicts flagged; avoid counting mutually incompatible actions as successful projected outcomes. Both projected states are computed when read and never stored; a proposal that is out of date, or in an unresolved conflict, changes neither ([ADR-0037](adr/0037-projected-state-is-computed-when-read.md)). An approval undermined by a changed file, set of copies, review decision or rule stops counting at once and is settled by simulating again ([ADR-0038](adr/0038-invalid-approvals-are-found-when-read.md)). Duplicate analysis and the simulator read observed state only; enrichment selection and path previews read the approved state ([ADR-0039](adr/0039-the-simulator-reads-only-observed-state.md)).

**From 0.4 a simulation persists proposals and nothing more.** It reads the catalogue and existing evidence, never a file, and produces `QUARANTINE_FILE`, `SET_TAG_FIELDS` and `SET_ARTWORK` proposals. The simulation never proposes a move, whatever the path-naming rule set says ([ADR-0052](adr/0052-moves-are-planned-from-a-preview-and-give-way-to-removals.md)). In storage, `draft` precedes `proposed` and is never shown; `stale` applies to a proposal nobody approved as well as to an approval that was invalidated, with the reason recorded. A run becomes current as a whole or not at all ([ADR-0032](adr/0032-a-simulation-reserves-the-library-and-publishes-whole.md)). Owner decisions outrank the rules, and what the evidence cannot settle is held and counted rather than guessed ([ADR-0031](adr/0031-removal-is-settled-over-identical-audio-and-otherwise-held.md)). The check that a decision leaves a copy covers the same set of identical audio ([ADR-0109](adr/0109-a-smaller-group-may-rely-on-a-kept-copy-with-the-same-audio.md)), and the newest decision made by hand about a copy is the one in force ([ADR-0110](adr/0110-the-newest-decision-by-hand-about-a-copy-counts-in-every-group.md)).

Batch freeze captures immutable action IDs, parameters, policy and revisions plus manifest hash. Confirmation binds to manifest hash and authenticated session. Validate DAG and dependencies; coalesce compatible tag/art changes into one write per file at execution while retaining individual audit attribution. Move after tag write, quarantine only after retained-file and merge prerequisites verified. Track expected output revision through dependencies instead of mistakenly invalidating downstream actions after planned tag writes. Block dependent actions on failure; independent actions may continue only under explicit batch policy (default stop on unexpected error). No auto-execution from approval or analysis jobs.

**From 0.4.3 a batch can be assembled and confirmed, and nothing carries it out.** Assembly takes every approved proposal that is valid and waits on nothing; a conflict touching an approval blocks it ([ADR-0041](adr/0041-a-conflict-touching-an-approval-blocks-the-batch.md)). Later decisions, scans and simulations never alter a batch: what no longer holds is worked out when read and prevents confirmation ([ADR-0043](adr/0043-a-batch-that-no-longer-matches-cannot-be-confirmed.md)). One batch is open at a time and can always be closed ([ADR-0044](adr/0044-one-open-batch-per-library.md)). Confirmation does not move an action to `queued`; that step, and starting a batch, arrive with the executor as a separate request ([ADR-0045](adr/0045-only-an-owner-request-can-confirm-a-batch.md)).

**From 0.4.4 the Overview says where the work stands and what to do next.** Every count is the total of the filter its page opens with, in its own unit, and each current proposal that is not rejected is at exactly one stage ([ADR-0046](adr/0046-a-workspace-count-is-the-total-of-the-list-it-opens.md)). From 0.6.3 it lists the stages of the clean-up in order, and the one next step is read from that list; no request depends on either ([ADR-0111](adr/0111-the-clean-up-is-one-ordered-list-of-stages.md)). Four stages can be skipped, which is remembered with the library ([ADR-0112](adr/0112-a-skipped-stage-is-remembered-with-the-library.md)). Verified progress is unavailable until there is an executor ([ADR-0048](adr/0048-verified-progress-is-unavailable-until-something-can-be-carried-out.md)).

**From 0.4.5 the owner can save a naming template and preview the library under it, and nothing is proposed or moved.** A template is a version of the path-naming rule set and saving one affects no approval ([ADR-0049](adr/0049-the-naming-template-is-an-owner-saved-rule-version.md)). A projected path depends only on the template and that file's approved tags and extension; names that could not coexist in one folder, ignoring case and Unicode form and counting files that stay put, are reported and block, never renamed ([ADR-0050](adr/0050-a-projected-path-depends-only-on-its-own-file.md)). A preview is stored whole and says what it used ([ADR-0051](adr/0051-a-path-preview-is-computed-once-and-stored.md)). Planning moves came in 0.5.8.

**From 0.5.8 the owner can plan and approve moves, and nothing is moved.** A worker job turns a stored preview, or the part of it a search matches, into one proposal per file, for an exact count and only if nothing the preview rests on has changed ([ADR-0052](adr/0052-moves-are-planned-from-a-preview-and-give-way-to-removals.md)). Files that cannot move are left where they are, and only with the owner's agreement. The same path planned again is the same proposal ([ADR-0094](adr/0094-a-planned-move-is-identified-by-its-file-and-its-two-paths.md)). A move stops counting, with its reason, when its file, tag approvals, template, reserved places or destination change, or while its file may be removed ([ADR-0093](adr/0093-what-is-in-a-moves-way-is-worked-out-when-read.md)). Moves are listed and counted apart from other proposals ([ADR-0095](adr/0095-moves-are-counted-and-listed-apart.md)). In a batch they come last, each after whatever clears its destination. Left to 0.7: how to carry out a change of capitals or accents only, checking the disk for files the catalogue does not list, whether artwork and lyrics files follow their tracks, and what happens to emptied folders. Until then such companions stay and nothing removes a folder.

**Proposals rest either on copies or on an answer about one file.** Those from an accepted match or a typed value name the changed file as their own counterpart and carry no group keys, so a reader of `evidence` must not assume a second file or a group. Their identity rests on that file and answer alone ([ADR-0060](adr/0060-an-answer-makes-its-own-proposal-and-disturbs-no-other.md)). A tidied credit rests on neither: it names the file as its own counterpart and has the facet `credit`, which covers artist, title and album artist. Conflicts are found per facet, so the evaluator must never propose `credit` beside any other proposal for a field they share.

**Every proposed tag value fits its file.** `planning/portable.py` maps each field to a standard tag per format and says what that tag can hold. A value that does not fit is held, not proposed ([ADR-0084](adr/0084-a-value-is-proposed-only-if-the-files-own-format-can-hold-it.md)).

**Measured values, from 0.6.1.** A simulation also proposes a measured tempo or key for a field that is blank and that nothing else answers for ([ADR-0103](adr/0103-a-measured-value-only-fills-a-blank-and-gives-way-to-every-other-source.md)). Those marked to check are never approved in bulk ([ADR-0106](adr/0106-a-measured-value-to-check-is-approved-one-at-a-time.md)).

## 9. Filesystem executor and recovery protocol

Threat model includes accidental stale files, malicious filenames/symlinks, collisions, NAS failures, abrupt container termination and concurrent external tagging. Require an exclusive maintenance window for actual writes; filesystem checks cannot completely eliminate races with uncontrolled external writers. Refuse unsupported symlink/hardlink cases by default (hardlinks may couple files unexpectedly). Use anchored directory descriptors/no-follow operations and path containment, not string-prefix validation. Validate both source and destination components; reject traversal, absolute paths, reserved names, overlong components, case/Unicode collisions. Do not use untrusted shell commands. Restrict executor to configured roots. No clobber on destination creation (atomic no-replace primitives where supported; validate platform capability; fail closed otherwise).

Quarantine and access controls (0.7 execution; exclusion support from 0.2): store the configurable root-relative quarantine path in persistent settings; default `_quarantine`. Resolve it inside `/music` with containment and no-follow checks. No separate quarantine mount or redeployment is required. Reserve the subtree for quarantine/restore only; exclude it from active scanning, duplicate matching, metadata/artwork/audio enrichment, statistics and organisation. Keep earlier quarantine paths excluded while occupied; revalidate affected plans on configuration changes. Quarantine inspection and restoration use a separate query path and reconcile externally removed entries separately from active missing files. Expose path, accessibility, count, informational usage and exportable recovery manifest in the quarantine view. Keep application rollback backups in the existing vault, distinct from quarantine.

**Writing is format-specific, and is gated per format.** From 0.7 the executor writes through a native writer for the file's own format — ID3v2 for MP3, Vorbis comments for FLAC, MP4 atoms for M4A — never by converting metadata into another format's vocabulary and never by changing the container or codec. Each writer declares what it can and cannot represent; a change the writer cannot express is refused rather than approximated. Every write preserves the audio payload byte-for-byte and preserves native metadata it was not asked to touch, including entries the reader recorded as present-but-not-captured, and is verified by reading the file back with an independent reader for that format. An uncertain or lossy round trip blocks the operation. A format with no verified writer is read-only indefinitely, whatever its read support. None of this is implemented before its scheduled milestone, and nothing in 0.2.5 writes to a music file. A successful write creates a new revision, so the executor must also carry the owner's metadata answers for that file over to it ([ADR-0059](adr/0059-the-owners-metadata-answers-are-a-log-about-the-file.md)). It uses the map in `planning/portable.py`, not one of its own.

Read-only operation remains supported indefinitely. Only the optional executor may receive a writable music mount starting in 0.7. Report actual mount mode, effective permissions and executor availability in Settings and a compact status indicator; unknown access fails closed. Persist an independent execution lock (enabled by default) and approved plans across redeployments. Backend must reject execution unless unlocked, writable, explicitly confirmed and preflight-valid; recheck permissions and lock before each mutation and pause safely if conditions change. Probe permissions without modifying real music. A writable mount alone does not establish permission for every target.

Capacity preflight estimates conservative peak additional bytes per affected filesystem, accounting for operation ordering, concurrent writes, temporary output, artwork growth, rollback copies and cross-filesystem copying. Same-filesystem renames do not require a full-file copy allowance. Apply a safety margin, recheck during execution and block or safely pause when capacity is insufficient or unknown; preserve recoverable content and journal state on disk-full errors. Capacity and usage are secondary informational metrics, not storage optimisation goals.

Per operation:

1. Reserve file and destination; confirm batch, dependencies and root identity; open source safely and verify full hash against expected revision; check capacity and permissions.
2. Persist intent and expected hashes/paths in durable journal before filesystem mutation. For tag/artwork changes, copy original bytes into vault, verify hash, fsync file/directory and mark backup durable. Keep sufficient space for backup plus temp output. Quarantine manifest and moves also record original state; backup policy must cover non-reversible operations.
3. Write temporary sibling on same filesystem, preserve relevant permissions, apply only approved tag changes with Mutagen. Verify all expected fields, unrelated frames including opaque data where supported, artwork and unchanged encoded-audio hash; reject lossy round-trips. Fsync temp and journal prepared output hash. Revalidate original identity/hash immediately before replacement. Atomic same-directory replace for intended tag update only, never overwrite unrelated destination. Directory fsync after rename where supported.
4. Moves/quarantine: same filesystem use no-replace rename; cross-device copy to temp destination, fsync, verify bytes, publish no-replace and journal destination durable, then remove original only after source revalidation. Maintain recoverable copy throughout. For quarantine, preserve original relative paths beneath the configured quarantine subtree; keep an exportable recovery manifest with file ID, old/new paths, hashes, reason and operation ID. Do not remove empty directories automatically in MVP.
5. Verify actual result, persist journal and new observed revision/state in database transaction; downstream operations consume this verified revision. If post-write verification fails, stop and enter recovery.

Journal steps: intent, backup_verified (when required), output_prepared, destination_committed, source_removed (when applicable), verified, db_finalized. Operation-specific branches may skip irrelevant steps. On crash between filesystem and DB commits, inspect source/destination/temp/backup and compare expected hashes; finalize already completed step, retry only if safe, or mark recovery_required. Never assume a missing DB completion means mutation did not happen. Ambiguous state stops further writes to affected files; surface recovery details to owner. No global atomicity across filesystem and DB. Verify fsync/rename behavior on actual NAS filesystem; if durability/no-replace guarantees unavailable, disable affected operation types.

Rollback: generate explicit inverse batch in reverse dependency order; require current expected hashes, vacant original path and verified backup; restore exact original bytes for tag writes, reverse moves, restore quarantine; block conflicts rather than overwriting subsequent edits. Track rollback eligibility based on verified backup availability. Retain backups and quarantine indefinitely; only the owner may remove quarantined music externally. No permanent music deletion UI, API, expiry, purge, bypass or background job in any release. Verified relocation and safe replacement of approved tags with recoverable original content are not permanent deletion. Document database/vault backup consistency and test restore; NAS snapshots recommended but optional.

## 10. API and UI contracts

Versioned JSON REST under `/api/v1`; OpenAPI generated client; cursor pagination and indexed filtering/sorting with allowlisted fields; use structured errors (`code`, `message`, `details`, `correlation_id`), optimistic concurrency revision tokens and idempotency keys for mutation requests. Job progress via polling initially; SSE optional. No reliance on browser connections for jobs.

| Endpoint family | Purpose |
|---|---|
| `/auth/session`, `/health`, `/ready` | authentication and health (minimal unauthenticated detail) |
| `/libraries`, `/scans`, `/jobs/{id}` | configuration, start scan, status, pause/resume/cancel/retry |
| `/files`, `/files/{id}`, `/files/{id}/audio`, `/files/{id}/peaks` | catalogue, revisions, native metadata, format and codec filters, authorized audio range preview, cached peak envelope |
| `/stats?view=observed` | dashboard and projected counts, format and codec distribution, per-codec bitrate distribution |
| `/duplicate-groups`, `/duplicate-groups/{id}/decisions` | review, keep/split/distinct decisions |
| `/metadata/summary`, `/metadata/files`, `/metadata/files/{id}/answers`, `/metadata/albums`, `/metadata/covers`, `/metadata/covers/summary`, `/metadata/problems`, `/metadata/artists`, `/metadata/rules`, `/metadata/files/{id}/searches`, `/metadata/credit-format`, `/metadata/accept-previews`, `/metadata/lookups`, `/metadata/providers/{provider}` | counts, results with their candidates, estimate and start a lookup, turn a provider on or off, answer about a file and undo it, find albums, choose a release, accept matches or clear albums in bulk, list tag problems, turn credit tidying on or off, choose a name for an artist, save, edit and revoke rules, search by hand, find covers and use, keep or remove one |
| `/audio/summary`, `/audio/tracks`, `/audio/measurements` | what has been measured and what can be, the tracks at each state, start measuring or compare with existing tags, and signs of poor audio |
| `/artwork`, `/analysis` | assets, analysis status and requests |
| `/policies`, `/simulations` | immutable policy versions, what-if jobs/results |
| `/actions`, `/actions/decisions` | list and approve/reject exact selected actions |
| `/workspace`, `/workspace/stages/{stage}/skip` | where the work stands, the stages of the clean-up, observed and projected issues, verified progress, and the recommended next step; skip a stage or take that back |
| `/batches`, `/batches/{id}/confirm` | freeze a manifest, review it, confirm it by its hash, discard or withdraw it. Confirming starts nothing |
| `/naming/template`, `/naming/check`, `/naming/previews` | the saved naming template, a check with examples that saves nothing, and the stored library-wide path preview. None of them changes a file |
| `/batches/{id}/rollback-plan`, `/history` | recovery and audit |
| `/exports`, `/settings` | CSV/JSON and configuration |

From 0.2, authenticate a single owner using a required username and password supplied via deployment environment variables. No registration, account-management UI, MFA or SSO. Validate credentials at startup, fail closed on absent/invalid configuration, keep credentials out of frontend bundles, logs and API responses, and use constant-time credential verification with an appropriate password verifier (Argon2id if storing a hash). Document credential rotation and recovery via environment update/redeploy; invalidate old sessions when credentials change. Enforce authentication on all private reads (including catalogue, artwork and job/status details) and writes, with only minimal health and login endpoints public. Use bounded expiring sessions, logout, login rate limiting, origin validation, CSRF defense for cookie sessions, HttpOnly SameSite cookies and Secure cookies for HTTPS deployments; document TLS and trusted LAN HTTP limitations. No permissive CORS. Prevent ID/path-based unauthorized reads. Browser renders native metadata as text, no raw HTML, whatever its format; guard CSV formula injection. Format and codec filters are allowlisted against known values exactly as sorting and grouping columns are; a format never reaches SQL as a string from a query. Stream media only from catalogued paths with authorization and range limits. API can read library but cannot write. **One resolution path answers "which absolute path may be read for this file ID, and are these still the catalogued bytes" for every consumer of library bytes** — the media endpoint and the peak generator in 0.3.5, comparison later — rather than each restating the kind, state, exclusion, quarantine, containment, symlink and byte-identity checks. Resolution opens the file with `O_NOFOLLOW` and revalidates the descriptor's size and mtime against the revision; revalidation on the serving path is stat identity only and never a re-hash, because re-hashing per range request would make seeking unusable. The byte-range contract is the web framework's tested implementation rather than a hand-written parser, with the media type supplied from the detected container and codec and a strong validator from the revision's content hash. A streaming response must hold no database session and no ORM object, because it runs after the handler has returned and would otherwise hold a pooled connection for the length of a track. See [ADR-0024](adr/0024-one-resolution-path-for-library-media.md). Bulk approval accepts explicit IDs or frozen server-side selection with count and revision snapshot, not a mutable filter silently re-evaluated at execution.

A response that reports derived state the client must render around — a peak envelope that is still being generated, or whose generation failed — says so in a discriminated body with an explicit reason code, not through a status code. A missing envelope is not a missing file, and a client that has to tell them apart from a `404` will get it wrong.

UI uses Mantine components, TanStack Query or equivalent, server-side pagination/virtualization, dark mode only; no theme switcher or dedicated accessibility compliance workstream. Layout and visual styling delegated to implementation, retaining PRD functional UX requirements. Introduce Overview, Catalogue, Jobs and Settings in 0.2; no nonfunctional future-feature placeholders. No duplicate business rules in UI. Display evidence, statuses and observed/proposed distinction. Job polling should back off when inactive. Confirmation dialogs show exact counts, potential conflicts, backup requirements and manifest revision.

Three cross-cutting frontend contracts, from 0.3.10. **A table's sort state is one hook, and every way of changing the sort goes through it.** `useTableSort` in `frontend/src/components/SortableHeader.tsx` holds the active column and direction and owns the transition — a repeat click on the active column reverses it, a newly chosen column starts descending, and the page resets — so a column header, a "Sort by" dropdown and a direction toggle over the same table cannot disagree or drift apart. A column is sortable exactly when it has a key the server's allowlist accepts; the absence of a key, rather than a flag, is what makes a header non-interactive, so no header can offer a sort the API would refuse. Sort options are derived from the full column registry and never from the columns currently shown, because a hidden column must never narrow a query. **A user's own display choices persist client side through one module**, `frontend/src/preferences.ts`: namespaced keys, a versioned envelope, validation on read, and a discard-to-default policy rather than a migration chain — a preference never enters a server request or a query key, so pagination, cross-page selection scope and exact counts cannot move when a display choice does. See [ADR-0027](adr/0027-client-side-user-preferences.md). **An app-wide visual rule lives in the exported theme module** `frontend/src/theme.ts`, which the application and the test harness both import, and a component override is bounded to the properties of the defect it answers — `styles`, never `defaultProps`, and never a global stylesheet rule. A context that genuinely needs different treatment gets a named variant or wrapper declared once, not a style prop repeated at call sites. See [ADR-0028](adr/0028-the-theme-is-a-shared-module-and-overrides-are-bounded.md).

**A page's code is loaded when the page is opened, from 0.5.4.** Every page except sign-in is a `React.lazy` import in `frontend/src/App.tsx`. One error boundary around the page area catches a page that cannot be loaded or that crashes, and offers a reload without ever doing one itself. See [ADR-0085](adr/0085-each-page-loads-its-own-code-when-opened.md).

## 11. Testing, operations and security

- Unit: normalization, version parsing, hash extraction, pair classification, rule ranking, projections, state transitions, path sanitization and provider response parsing.
- Integration: PostgreSQL migrations/constraints/queue concurrency, mock HTTP provider quotas, cache expiry, retries, interrupted scans, partial coverage, external file changes, immutable observations.
- Audio fixtures: synthetic tones plus redistributable samples, covering every supported format — **at least one long enough to produce a full-length acoustic fingerprint and a multi-bucket peak envelope**, because a library of short fixtures cannot exercise the size of what real tracks derive and a defect affecting every track over about half a minute reached the owner's NAS undetected for exactly that reason — tagged and untagged, unknown and custom native entries, repeated fields, multiple and corrupt embedded images, VBR, several bit depths, both codecs of a shared container, malformed and truncated audio, misleading extensions, uppercase extensions, same audio/different tags, re-encoded samples, altered edits and misleading titles. Fixtures are generated by a committed script so their provenance is accountable. Do not commit copyrighted collection audio.
- Quarantine and execution safety: test traversal pruning, previous quarantine locations, path escape, reserved destination collisions, restoration, external removal reconciliation, manifest export, mount/lock matrix, plan persistence, per-target permission failures, same-filesystem low-space renames and peak capacity estimates; assert no permanent music deletion endpoint or job exists.
- Executor failure injection: kill after every journal boundary and between filesystem and DB commit; disk-full, permission failure, stale inputs, symlink races, cross-device move, collisions, changed destination, missing backup, rollback conflicts. Test actual no-clobber and byte-exact restore. Verify unchanged source audio on tag edits.
- 0.2 acceptance: verify authentication and unauthorized private reads/writes, no automatic startup scan, explicit incremental/full scans, bounded artwork extraction and thumbnail access, interrupted scan recovery, partial coverage, unchanged fixture bytes, repeat scans and catalogue persistence. Confirm database roles enforce the intended privileges and overridden UID/GID supports read-only library access. Add a catalogue job to the exact-image release smoke gate.
- 0.2.5 acceptance: verify each supported format's native metadata, artwork and measured properties; that container and codec are distinguished within a shared container; that a misleading extension is recorded as an error claiming no container; that a format-specific threshold never reaches another codec; and that identical artwork bytes deduplicate across formats. **Upgrade is tested from a populated prior release, not an empty database**: installation identity, file identities, history and configuration survive, entries previously inventoried as unsupported are processed by the next incremental scan, and observations whose reader did not change are not re-read. Assert that repeat scans converge, so a re-read cannot recur indefinitely. Extend the exact-image release smoke gate with mixed-format assertions, and have it wait for a scan run that is genuinely its own rather than a previous completed run.
- Frontend tests have two layers and a rule for which is which. **Logic is tested without a DOM, and that is the default**: queue semantics, time and bucket mappings, payload decoding and any reduction of events to a display state belong in framework-free modules, because a test of a pure function says what the rule is rather than how to provoke it. **A DOM is opted into per file, for requirements that are genuinely about the DOM**: the identity of a node across navigation, event wiring, the side effects of activating a control, focus and accessible names. Where a browser API the environment does not implement is needed — playback above all, since no DOM implementation provides it — the stand-in drives the real element through real events in the order a browser emits them, advances nothing on its own, and is shared rather than restated per test; a stand-in tidier than a browser produces a passing suite and a broken interface. A timer may never invent progress independently of the media element. See [ADR-0026](adr/0026-a-dom-test-environment-and-an-explicit-media-fake.md).
- E2E: Playwright login→scan→review→simulation→approve (no writes)→explicit execute on disposable fixture→verify→restore. Test default Compose profile cannot write music. CI never mounts real library. A real media element exists only here; unit tests never acquire one by running in a browser.
- Performance: seed 50k catalogue rows, benchmark common filters/projections, EXPLAIN indexes; measure actual NAS scan/fingerprint throughput with configurable concurrency. Track peak memory and job throughput without inventing SLA.
- CI: lint/format (Ruff, ESLint), type checking, pytest, frontend tests, migration tests, container builds, dependency/security scanning, SBOM and license inventory. Pin dependencies and images for releases. Review third-party licenses including FFmpeg build options and the programs we compile ourselves before distribution.

Structured logs with correlation/job/action IDs, sanitized paths/errors, no secrets or full provider payloads. Health endpoints for readiness, queue age, failure counts and worker heartbeat; local metrics optional. Runbooks for stuck jobs, expired leases, stale approvals, recovery-required batches, database/vault restore and provider outage. Database backups and assets/vault manifests should be coordinated; document retention and recovery point. No telemetry by default.

## 12. Agent implementation instructions and initial backlog

Treat PRD as behavioural requirements and this document as proposed implementation baseline. Record material deviations as ADRs; do not silently broaden scope. Build one milestone at a time, maintain working Compose stack, add migrations/tests with each feature, and stop before enabling filesystem writes. Never test against the owner's real music mount with write access. Use synthetic fixtures and report actual test outcomes. Do not add AI or provider integration to the first milestone.

Release 0.1 is a deployment proof, not a catalogue MVP. Implement the full production topology (web, API, PostgreSQL, migration task, analysis and metadata worker roles as placeholders; no executor), actual image release pipeline, minimal Alembic migration, Coming Soon page with version and non-sensitive connectivity status, API readiness with database query, worker heartbeat and durable synthetic no-op job. Verify the read-only music mount without scanning it. Test persistent marker across stack recreation, non-default published port, private internal services, restart recovery and actual Git-backed Portainer deployment on the NAS. Restrict diagnostics to the owner/trusted private network. No catalogue, external provider integration or audio processing is necessary. Owner acceptance of the deployed 0.1 stack is the gate to 0.2.

Suggested first issues, in order (issue 1 and the foundation probes above constitute 0.1; issues 2–8 constitute 0.2):

1. Scaffold repository, dependency locks, development and Portainer production Compose, GitHub Actions CI and GHCR release workflow, README and configuration validation; choose supported Python/Node versions and record ADR.
2. PostgreSQL schema/migrations for library, scan, file/revision, tags, assets and jobs; seed fixtures; implement environment-configured single-owner auth and health; complete ADR-0004 role separation.
3. Durable queue with claim/heartbeat/checkpoint/retry and worker CLI; test restart and duplicate claims.
4. Read-only discovery with path containment, coverage, incremental scans and error tracking.
5. Audio/tag parser, streaming full hash, raw ID3 capture, content-addressed embedded artwork and bounded thumbnails; version algorithms; malformed fixtures.
6. Catalogue API, filters, pagination, file detail and dashboard aggregates; typed UI client.
7. React/Mantine shell, catalogue, dashboard, scan/job controls and visible errors; E2E read-only tests.
8. Deploy 0.2 on representative copy then real NAS read-only; document throughput, gaps and user feedback before 0.3.

Definition of done: acceptance criteria pass, migration reproducible, tests and lint/type checks pass, docs/config updated, no secrets or music committed, no unapproved writes. For 0.7 require separate explicit owner go/no-go after backup/restore and fault-injection tests. Permanent deletion of music as a library management operation is prohibited in every release.

## 13. Decisions still to validate

This section listed what the baseline left for implementation to settle. Several items have been settled and are recorded in decision records; leaving them here as open questions would make the list untrustworthy, so they are marked as closed with the record that closed them rather than deleted.

| Item | State |
|---|---|
| Exact package versions | **Settled** — [ADR-0001](adr/0001-toolchain-and-runtime-versions.md). Upper bounds are deliberate |
| Recommended licence | **Settled** — [ADR-0002](adr/0002-apache-2-licence.md) |
| Payload extraction algorithm | **Settled in 0.3** — [ADR-0017](adr/0017-encoded-payload-hash-domains.md), per container and codec, with the comparison domain carried on every digest |
| Fingerprint candidate index and thresholds | **Settled in 0.3** — [ADR-0021](adr/0021-fingerprint-thresholds-and-coverage.md). Measured on synthetic fixtures, not calibrated probabilities; re-measure against real-collection outcomes |
| Audio analysis library licensing | **Settled** — FFmpeg and Chromaprint in [ADR-0016](adr/0016-ffmpeg-and-chromaprint-as-separate-programs.md); libKeyFinder for key, and why not Essentia, in [ADR-0101](adr/0101-key-comes-from-libkeyfinder-built-by-us-and-run-as-a-separate-program.md). Known issue K4 is closed |
| Illustrative Compose skeleton | **Superseded** by the committed production Compose file, which the release gate starts from the exact built images |
| Provider policies and quotas | **Settled for MusicBrainz in 0.5.0, AcoustID in 0.5.6 and the Cover Art Archive in 0.6.0** — [PROVIDERS.md](PROVIDERS.md) |
| NAS filesystem semantics | **Open** — still the item most likely to surprise. 0.7's write protocol depends on it, and 0.3.5 adds a narrower dependency: whether `O_NOFOLLOW` opening and descriptor revalidation behave as expected on the owner's mount ([ADR-0024](adr/0024-one-resolution-path-for-library-media.md)) |
| Peak generation throughput | **Open** — the reduction cost is measured on development hardware ([ADR-0023](adr/0023-peak-envelopes-are-a-per-revision-cached-artefact.md)); the NAS figure, and whether the longest file in the collection fits the default timeout, are owed at 0.3.5 acceptance |
| Trademark availability | **Open** — to be validated before public launch. TrackLedger is the final product name |

Single-owner and single-executor remain deliberate MVP constraints. Any future automatic execution policy, multi-user access or additional audio format requires a separate threat model and acceptance criteria.
