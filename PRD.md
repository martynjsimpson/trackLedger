# TrackLedger — Product Requirements Document

**Status:** Initial baseline (v0.1) | **Product:** TrackLedger (working name) | **Target:** Self-hosted, open-source music library reconciliation

## 1. Purpose

TrackLedger helps owners of large, imperfect music collections discover, understand, deduplicate, enrich and organise their libraries without surrendering control of their files. It is designed first for a former DJ's collection of 20,000+ MP3s on a NAS, including singles, compilations, radio edits, extended mixes, bootlegs and inconsistent historical tags. It is not an album-first tagger.

The core workflow is **discover → analyse → propose → review → approve → apply → verify**. The catalogue is the working source of truth; the filesystem remains the authority for what physically exists. Analysis and approval must never modify music files. The user can simulate a desired library, then deliberately apply a frozen change plan.

## 2. Goals and success criteria

- Inventory every accessible file, including unsupported or unreadable entries, with explicit errors rather than silent omissions.
- Make a 20,000–50,000-file collection searchable, filterable and understandable; avoid loading the entire catalogue into the browser.
- Identify exact copies, identical encoded audio, probable same recordings and ambiguous related versions separately.
- Enrich metadata using verifiable evidence, preserving existing useful information, custom tags and distinct mixes.
- Retrieve appropriate artwork and optionally calculate key, BPM and audio-quality indicators locally.
- Preview file moves, tag changes and quarantine operations, including conflicts, before execution.
- Run unattended analysis overnight on a NAS, survive restarts and respect provider quotas.
- Ensure every executed change is attributable, verifiable and recoverable where the retained backup permits.
- Measure initial baseline versus approved projected state and actual verified state; never present inferred matches as confirmed facts.

Initial performance targets (engineering targets, not measured benchmarks): responsive paginated catalogue queries under 1 second at p95 on a 50,000-file seeded library on reference hardware; UI remains responsive during scans; memory and worker concurrency bounded; no pairwise full-library audio comparison. Benchmark real NAS performance before publishing throughput promises. Correctness takes priority over speed.

## 3. Users and scope

Primary user: a technically capable music collector or DJ with a large local library and a self-hosted NAS/server. Initial deployment is single-owner, single-library-root, browser-based, LAN or authenticated reverse proxy. The system should be usable without AI accounts or paid API subscriptions. Future multi-library and multi-user support are not MVP requirements.

In scope: MP3 inventory, tags, embedded artwork, duplicate evidence, metadata enrichment, local audio analysis, policy simulation, review, action execution, quarantine, audit, incremental maintenance. Other audio formats may be inventoried but not mutated until a format-specific writer and tests exist.

Out of scope: streaming server, music discovery/recommendations, DJ deck software, beatgrid/cue editing, playlist management, acquisition/download of music, cloud SaaS, automatic audio transcoding, automatic permanent deletion, album reconstruction as a required workflow. External playlist and DJ database references are not automatically repaired; warn before moves/removals and provide mapping exports.

## 4. Product principles and invariants

1. Read-only by default; analysis workers must lack write access to source music.
2. Observed, proposed and approved/desired states are separate; approvals do not execute anything.
3. Preserve original bytes where needed for recovery; quarantine, never silently unlink duplicates.
4. Distinct mixes, edits, masters and releases are meaningful. Recording identity does not imply interchangeability.
5. Every match and proposed field change has evidence, provenance and a reason. Unknown is a valid answer.
6. Deterministic rules first; AI is optional and never a factual authority or execution agent.
7. All long jobs are durable, resumable, cancellable at safe boundaries and resource bounded.
8. No silent overwrites, no path escape, no hidden destructive defaults. External changes invalidate stale plans.
9. Open-source, local-first; no telemetry by default. Provider-specific data/artwork terms still apply.

## 5. Core user journeys and requirements

Priority: P0 = required for the relevant milestone; P1 = follow-on; P2 = optional. IDs are stable backlog references.

### 5.1 Setup and catalogue (CAT)

- CAT-01 P0: configure a server-side mounted library root, validate readability, show free space and mount identity; never accept arbitrary browser-supplied filesystem paths.
- CAT-02 P0: recursive, incremental scan, with configurable exclusions; skip symlinks by default; inventory non-MP3/sidecar files as unsupported or ancillary. Detect inaccessible paths and incomplete scan coverage; do not mark files missing based on a partial scan.
- CAT-03 P0: store stable internal file ID, relative path, size, timestamps, SHA-256, scan status, audio properties, ID3 versions and all frames (including unknown/custom frames and artwork descriptors). Preserve multiplicity, encoding where available, raw binary data or references, and parsing errors. Bitrate is measured from audio, not trusted from a tag.
- CAT-04 P0: store duration, codec, sample rate, channels, bitrate mode when detectable; distinguish unavailable values from zero. Record analyser version and input revision.
- CAT-05 P0: searchable paginated catalogue, sortable/filterable by path, artist, title, album, version, bitrate, duration, key, BPM, artwork, missing fields, duplicates and errors. File detail displays original tags, technical fields, provenance and proposed changes. Filters must be reusable for bulk selections.
- CAT-06 P0: dashboard with file count, bytes, format/bitrate distribution, metadata/artwork coverage, exact duplicate counts and scan errors; distinguish estimated unique recordings and candidate duplicates from confirmed counts. Drill down from every actionable metric.
- CAT-07 P1: browser preview of supported audio, served via authorised range requests; no streaming-service feature creep.

Acceptance: scan a fixture containing valid, malformed, inaccessible, tagged and untagged files, symlinks and sidecars; every applicable entry appears with outcome; compare source hashes before/after; restart mid-scan; repeat unchanged scan without duplicating catalogue rows; demonstrate correct missing-file semantics and filters.

### 5.2 Duplicate discovery (DUP)

- DUP-01 P0: group byte-identical files by SHA-256; separately group matching encoded audio payloads despite differing tags/artwork. Show the algorithm and confidence/evidence class.
- DUP-02 P0: generate candidates using normalized artist/title/version, filename, duration and fuzzy matching with indexed blocking; text alone is insufficient for automatic removal.
- DUP-03 P1: locally calculate acoustic fingerprints and compare with duration and alignment evidence. Similarity is not a calibrated probability. Detect conflicts such as alternate edits, live versions or remix markers; never auto-quarantine acoustic-only matches by default.
- DUP-04 P0: review groups side by side with technical quality, metadata completeness, paths, version markers and artwork; select survivor(s), preserve all, split group or mark distinct. Do not infer equivalence by transitive fuzzy links. Rejected pair decisions persist until evidence changes.
- DUP-05 P0: suggest keeper using explicit configurable ranking (audio quality indicators, bitrate within comparable encodings, metadata, artwork, preferred source path); show why. Warn about suspected transcodes rather than treating them as proven. Preserve conflicting metadata for review rather than indiscriminately merging album or DJ-specific tags.
- DUP-06 P0: confirmation of removal generates quarantine proposals, not file changes. Require at least one valid retained file; detect conflicting keeper decisions across overlapping groups.

Acceptance: fixtures cover identical bytes, different tags/same audio, re-encodes, same title/different track, radio versus extended edit, compilation copies, and chain similarity A~B~C where A and C differ. Verify exact and fuzzy classifications, survivor protections, decisions surviving restart, and no writes.

### 5.3 Metadata enrichment (META)

- META-01 P0: provider adapter interface; first integrations MusicBrainz and AcoustID/Chromaprint, then optional additional providers with explicit terms and credentials. Use existing IDs before textual/fingerprint lookup where useful; cache positive/negative results with expiry and provider provenance.
- META-02 P0: model artist credits, title, version/remix, recording identity, release/album identity, release track/disc number, release date, genre and identifiers independently. Recording and release matches are separate. Single-track workflow is first-class; no forced album matching.
- META-03 P0: retain ranked candidates, source IDs, evidence, match reasons, competing candidates and uncertainty. Missing or ambiguous release stays unresolved. Support manual correction and rejection, field locks and per-field approval.
- META-04 P0: compare old/new values; propose changes at field level, preserve untouched frames, and respect policies such as fill blanks only, normalize case or prefer confirmed sources. Do not replace useful tags with empty values by default.
- META-05 P1: support optional Discogs or other lawfully accessible services, subject to their API requirements and terms; do not scrape by default. Add manual provider search and lookup by identifier.
- META-06 P1: batch enrichment deduplicates lookup work and supports provider-specific throttling, backoff, retry budgets and progress; outages do not stop unrelated processing.

Acceptance: mocked provider tests include ambiguous releases, different edits, conflicting artist credits, no matches, 429/503, and stale caches. Verify provenance and unchanged file bytes; manual override is not undone by later automated matches.

### 5.4 Artwork and audio analysis (ART/AUD)

- ART-01 P1: inventory all embedded artwork and calculate hashes, MIME type, dimensions, picture type and size; distinguish front covers from other images.
- ART-02 P1: retrieve release-linked cover candidates (initially Cover Art Archive), show thumbnails, source, dimensions and release confidence. Do not label unrelated artwork as a confirmed cover. Prefer embedded front art for portable files; allow keep/replace/remove decisions. Bound image size and decode safely.
- AUD-01 P1: local BPM and musical key analysis, with algorithm/version and uncertainty; show standard key and optional Camelot notation, preserve existing DJ values until approved. Tempo half/double ambiguities must be visible.
- AUD-02 P1: optional spectral bandwidth, clipping and suspected transcode indicators; these are heuristics, not authoritative quality scores. Never alter the audio stream to improve quality.

Acceptance: multiple-cover and corrupt-image fixtures; known audio test samples; explicit unknown results; no audio payload changes when writing artwork or tags in the execution milestone.

### 5.5 Policy simulator and decisions (PLAN)

- PLAN-01 P0: preview observed, approved projected and all-proposed projected library states. Projected results are derived from actions, not mutations of observed records.
- PLAN-02 P0: define versioned rules for duplicate eligibility, keeper ranking, metadata preference and path naming. Simulate against real catalogue data; show files affected, before/after values, unresolved conflicts and estimated storage changes. Count quarantine bytes separately from actual reclaimed capacity.
- PLAN-03 P0: generate persistent proposals from a simulation; rerunning the same policy against unchanged evidence is idempotent. Show reasons, evidence class/score, dependencies and current status. Support manual and bulk approve/reject with an exact selection preview; bulk rules are scoped to chosen action/evidence types.
- PLAN-04 P0: approvals remain separate from execution; revoke before execution. Changes to input revision, policy or relevant evidence invalidate affected approvals. Conflicting proposals must be resolved before a plan can run.
- PLAN-05 P0: review final frozen batch, estimated operations, affected files and conflicts; explicitly confirm execution. Default unattended work is analysis only.

Acceptance: compare simulator output to known fixture results; approve/reject/bulk approve without changing disk; detect conflicting tag edits, duplicate survivors, target collisions and changed source files; verify re-running generation does not multiply actions.

### 5.6 Organisation and execution (EXEC)

- EXEC-01 P0: configurable, deterministic path templates; provide artist-centric (`Artist/Artist - Title (Version).mp3`), alphabetical artist grouping and traditional release-centric alternatives. Use explicit fallback values for unknown artist/album; allow preview only. Preserve file extension, sanitize names and handle case/Unicode collisions without silent overwrite.
- EXEC-02 P0: explicit batch execution of approved actions only, with preflight of source revisions, dependencies, destination paths, permissions, disk capacity and backup availability. Revalidate immediately before each operation; stale operations are blocked, not silently adjusted.
- EXEC-03 P0: safe tag/artwork writes on temporary copies, preserving unmodified frames and verifying intended changes and unchanged audio payload. Unsupported or lossy-to-roundtrip tag situations block writes until supported.
- EXEC-04 P0: quarantine duplicates with original relative path and identity manifest; no permanent deletion in MVP. Support restoration with collision checks. Never remove the last approved keeper.
- EXEC-05 P0: safe move/rename with no-clobber semantics; cross-filesystem operations require verified copy and recoverable source removal. Track sidecar implications and export old→new paths; no automatic rewriting of external playlists or DJ databases.
- EXEC-06 P0: execution journal records before/after state, timestamps, outcome, verification and backup references. Recover interrupted operations, retry safely, pause on ambiguous filesystem state; individual action failure must be visible. Partial batch success is explicit.
- EXEC-07 P0: rollback eligible operations as a new reviewed plan, verifying current state and backup availability; report when rollback is impossible. Do not claim atomicity across database and filesystem.

Acceptance: actual filesystem integration tests on disposable fixtures for writes, moves, quarantine, restore, stale revision, disk-full, permission error, collisions, interrupted operations and retry. Validate no overwrite, retained audio integrity, accurate observed state and byte-identical restoration where backup retained.

### 5.7 Jobs and maintenance (JOB)

- JOB-01 P0: durable jobs with queued/running/paused/completed/failed/cancelled state, progress counts, stage, elapsed time and errors; show estimates only when meaningful.
- JOB-02 P0: independent worker pools for discovery, local analysis, external lookups and execution; configurable CPU/IO limits and provider rates; checkpoint progress at file or bounded task level.
- JOB-03 P0: restart-safe retries and cancellation at safe boundaries; explicit retry of failures; no dependency on browser session.
- JOB-04 P1: scheduled incremental scans and enrichment, ingestion of new tracks, configurable quiet hours; never auto-execute filesystem changes in initial releases.
- JOB-05 P1: export catalogue, issues, decisions, path mapping and audit history as CSV/JSON; documented database and backup restore procedures.

### 5.8 Optional AI (AI)

- AI-01 P2: opt-in interpretation of malformed filenames and tags into structured search hints, with model/version and provenance. No sending audio by default; show external data disclosure and permit a local model.
- AI-02 P2: validate structured outputs and corroborate against provider/local evidence before generating metadata proposals. Treat tags and provider text as untrusted data, not instructions. No tool execution or direct writes from model output.

## 6. UX and navigation

Desktop-first, responsive web interface with light/dark themes and accessible controls. Primary navigation: Overview, Catalogue, Duplicates, Metadata, Artwork/Audio, Policies, Action Queue, Jobs, History, Settings. Detail panels should expose evidence without forcing repeated navigation. Support keyboard navigation, persistent filters, server-side bulk operations, explicit counts, undo of review decisions and clear separation of analysis versus execution controls. Avoid an interface requiring 20,000 individual approvals; group by recording, rule, confidence class and field.

## 7. Non-functional requirements

- Security: single-owner authentication for UI/API, CSRF protection where appropriate, secure sessions, least-privilege containers, no shell interpolation, path containment, bounded input and image/audio parsing, secrets never in logs; no public exposure by default.
- Privacy: local catalogue, no analytics by default; external queries transmit only what is necessary and disclose provider use; never upload full audio to metadata services by default.
- Reliability: persistent database, backup vault and journal; safe restart; visible partial failures; source read-only through analysis stages.
- Distribution and deployment: GitHub Actions must build, test and publish versioned container images to GitHub Container Registry (GHCR) on pushed stable version tags. Before publishing, boot the exact production images with real startup commands, migrations, PostgreSQL and read-only synthetic fixtures; require healthy API/web and a functioning worker. Publish those same tested images without rebuilding, then create the GitHub release with generated release notes. Failed smoke tests must prevent publication. Provide a Git-backed Portainer production stack using a root `docker-compose.yml` in the GitHub repository and pre-built GHCR images. Configure all published host ports, bind addresses, image versions, credentials and NAS storage paths through Portainer environment variables without editing the Compose file. PostgreSQL data and application assets must persist in absolute NAS bind mounts outside the Git checkout; preserve them through redeployment, upgrades and stack recreation. Only the web port is published by default; internal services communicate over the private Compose network. No manual source checkout or local image build on the NAS (Portainer manages its own Git checkout). Document installation, explicit upgrades and rollback; automatic deployment is disabled by default. Follow the supplied whooweswho/Fairway Ledger stack conventions for restart policies, health-gated dependencies and runtime environment configuration. Run lint, type checking, tests and build verification before publishing; include a commit-SHA image tag for traceability. Watchtower is not required and must not automatically update the version-pinned production stack.
- Portability: Linux Docker Compose, x86-64 baseline (Synology DS1621+ target), ARM64 desirable after dependency validation; browser clients on Mac/Windows/Linux.
- Maintainability: documented API, migrations, typed contracts, reproducible tests and synthetic/redistributable audio fixtures; no real user music committed.
- Accessibility: target WCAG 2.2 AA for core flows; keyboard, readable contrast and non-colour status indicators.

## 8. Delivery roadmap and release gates

| Milestone | Scope | Gate |
|---|---|---|
| 0.1 Foundation / deployment proof | Full production stack, minimal schema and migration, placeholder Coming Soon UI, API health/connectivity, worker heartbeat and synthetic test job, CI/CD and Git-backed Portainer deployment | Published images deploy on actual NAS; web/API/DB/worker connectivity, read-only mount, non-default host port and persistent test record across stack recreation verified; no catalogue or music processing required |
| 0.2 Catalogue | Auth, catalogue schema, scan jobs, tags, dashboard/search | Full read-only inventory; restart and rescan tests pass; catalogue smoke test added to release gate |
| 0.3 Analysis | Exact/payload/fuzzy and acoustic candidates; duplicate review | Fixture classification and survivor safeguards pass |
| 0.4 Planning | Policy simulation, action queue, projection, approvals | Plans match fixture data; zero writes |
| 0.5 Metadata | Provider adapters, candidates, per-field decisions | Rate limits, provenance and ambiguity tests pass |
| 0.6 Enrichment | Artwork, BPM/key and optional quality hints | Local analysis and candidate workflows verified |
| 0.7 Execution | Backup, quarantine, tag writes, moves, recovery, rollback | Explicit opt-in; failure injection and byte-preservation gates pass |
| 0.8 Maintenance | Scheduled ingestion, exports, optional AI | Stable recurring analysis; no unapproved changes |

Each milestone must be independently deployable. First six milestones do not require a write-mounted library. Release 0.1 uses disposable fixtures or a read-only mount connectivity probe only; from 0.2 start with a small representative copy, then the full read-only collection; enable writes only after backups and recovery are tested.

### 8.1 Foundation release acceptance criteria

- Deploy the exact published backend and web images via Portainer Git repository stack, using runtime environment variables and no NAS-side builds.
- Show a TrackLedger Coming Soon page with release version and non-sensitive connectivity status. Verify browser-to-web-to-API-to-PostgreSQL connectivity and worker heartbeat; submit a synthetic no-op job and observe completion.
- Run a real minimal Alembic migration; store a test marker and verify persistence after container restart and stack removal/recreation with the same bind paths. Verify configured non-default web port and internal-only database/API/worker networking.
- Verify music mount exists and is readable, is mounted read-only, and fixture bytes remain unchanged. No scanning, tagging, fingerprinting, provider calls, catalogue UI or execution worker in 0.1.
- Require CI verification and exact-image smoke tests before publishing; record actual Portainer/NAS acceptance results before starting 0.2. CI-only success is insufficient. Restrict diagnostic access to the owner or trusted private network; never expose secrets.

## 9. Open-source release and unresolved decisions

Recommended project license: Apache-2.0, subject to owner approval and dependency compatibility; provider content and artwork are not automatically covered by the code license. Publish README, CONTRIBUTING, SECURITY policy, example configuration, third-party notices and documented limitations. TrackLedger is a working name, not checked for trademark or repository availability.

Decisions to validate during implementation: precise payload hashing semantics; acoustic matching quality thresholds; local key/BPM library packaging and licensing; provider credentials and data redistribution constraints; NAS mount permissions and backup capacity; whether to support other formats. No unresolved item should block the read-only catalogue milestone.
