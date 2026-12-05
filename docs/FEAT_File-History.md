# TrackLedger — File history and revision comparison

**Feature specification:** v1.0  
**Status:** Deferred, approved for future planning; not an instruction to start implementation now  
**Release:** To be assigned by the owner  
**Companions:** `PRD.md`, `TECHNICAL_ARCHITECTURE.md`, `docs/PROGRESS.md`, relevant ADRs

## 1. Purpose and context

TrackLedger is a self-hosted, single-owner music library reconciliation application, designed for a large, imperfect DJ collection on a Synology NAS. It uses a React/Mantine frontend, FastAPI backend, PostgreSQL catalogue, durable workers and versioned Docker images deployed through Portainer. MP3, FLAC and M4A (AAC and ALAC) are supported catalogue formats. The music library remains read-only throughout discovery, analysis, review and planning; controlled filesystem changes belong to the execution milestone (0.7).

The catalogue records what exists on disk, rather than becoming a replacement for native music metadata. TrackLedger may ultimately make thousands of approved metadata, artwork and organisation changes. The owner also uses external tools to edit files. They need to inspect what TrackLedger has observed changing on any individual file, without querying PostgreSQL manually.

The motivating use case is simple: edit an ID3 tag outside TrackLedger, run an incremental scan, open the file in the catalogue, and see the old value, new value and the time the difference was detected. The feature must also support native FLAC and M4A metadata and future TrackLedger-managed operations.

This is an observed-history and comparison feature, not a backup browser, filesystem watcher, rollback implementation or general-purpose audit dashboard. It should be independently useful before execution is introduced.

## 2. Existing implementation and reason for this feature

The source inspected when this feature was proposed (3 December 2026) already contains:

- `file`: stable internal UUID, current relative path, current revision pointer, first-seen time and current state.
- `file_revision`: file ID, SHA-256, size, observed timestamp, scan run reference, technical audio properties, parse status and observer version.
- `file_tags`: revision-linked native metadata entries (`raw_frames`), tag versions, observed fields and normalised search fields.
- `file_artwork`: revision-linked picture descriptors and content-addressed artwork references.
- `asset`: deduplicated embedded artwork bytes and thumbnails.

Source references: `backend/trackledger/persistence/catalogue.py` and `backend/trackledger/catalogue/scanner.py` in the TrackLedger repository. Review their current equivalents before implementing; this description is a snapshot, not a substitute for inspecting the actual code and migrations.

The scanner creates a new revision when it sees new content at an existing file identity, retaining the older revision and its metadata. However, the implementation deduplicates revisions using `(file_id, sha256, size_bytes)`. When previously seen bytes return, it reuses the existing revision instead of creating another one. A newer reader may also refresh a revision in place, replacing its tag/artwork interpretation, scan run reference and observation time.

These are sensible storage and scan-convergence behaviours, but a collection of distinct content revisions is not a chronological event history. For example:

| Detection | Observed artist | Content revision |
|---|---|---|
| First scan | Daft Punk | A |
| External edit | Daft Pnk | B |
| Exact reversal | Daft Punk | A (reused) |

The existing revision store can retain A and B, but cannot by itself prove the sequence A → B → A or its detection times. A parser upgrade can also change the displayed interpretation without changing any source bytes. Those two phenomena must not be conflated.

The preferred solution is to retain deduplicated content revisions and add an append-only record of meaningful observations and transitions. Do not duplicate entire files or create a new full revision on every unchanged scan merely to obtain history.

## 3. Product requirements

### HIST-01 — Per-file history (required)

Add a History tab or equivalent clearly visible section to the existing file detail view. History must be accessible from existing catalogue and duplicate-review file detail entry points, and remain tied to the stable physical file UUID rather than recording identity, title, current hash or pathname.

Show a newest-first timeline with event type, detection/operation time, meaningful change summary, current-state indication, and links to relevant revisions. Allow older events to be loaded using bounded server-side pagination. The initial discovery should be identifiable. Display a useful empty/limited-history state for existing files whose earlier events were never recorded.

The page must remain dark-mode only and consistent with the existing TrackLedger UI. Detailed visual styling is delegated to the implementation agent.

### HIST-02 — Human-readable differences (required)

For an observed content change, show before and after values, focusing on changes rather than repeating every unchanged property. At minimum compare:

- Artist, title, album, album artist, genre, year/date, track/disc numbers, comment, BPM and musical key where recorded.
- Native metadata entries (ID3 frames, Vorbis comments, MP4 atoms), including added/removed entries, multiple values, meaningful descriptors and tag-version changes where recorded.
- Embedded artwork added, removed or replaced, including thumbnail previews where retained, content hash, picture type/description and order where meaningful.
- File size, full SHA-256, technical audio properties, parse status, and available audio-analysis evidence.
- Relative path and file state when historical events actually record them.

Distinguish missing, empty, unavailable, unsupported, truncated and unchanged values when the underlying evidence permits. Preserve meaningful case, spelling and multiplicity differences; do not compare only normalised search columns. A native-tag diff should be expandable so technical entries do not overwhelm the primary metadata summary. Do not pretend that bounded or partially captured native entries constitute a complete byte-for-byte tag record.

If the full file hash changes but no captured metadata or technical properties differ, report that explicitly: bytes changed; exact cause not established. Do not invent a change description.

### HIST-03 — Revision inspection and comparison (required)

Allow inspection of a complete stored revision and comparison of any two available revisions of the same file, defaulting to the before/after pair of a selected event. Label the current revision and distinguish content revision identifiers from event identifiers. A return to earlier content must appear as a new event, even when the current revision ID is reused.

The comparison is informational only. There is no Restore Revision or Apply Old Tags action in this feature. Historical audio bytes are not necessarily retained; do not offer historical playback or claim that the original file can be reconstructed from metadata alone.

### HIST-04 — Honest audio-change evidence (required)

Show whether the complete file SHA-256 changed. Where compatible, verified encoded-payload hashes or decoded-sample hashes exist for both revisions, present the corresponding equality result and the evidence type. Respect algorithm/version, codec, decoding parameters and any other comparison conditions.

A matching acoustic fingerprint is similarity evidence, not proof that audio bytes or samples are unchanged. Matching duration, bitrate or waveform shape is likewise insufficient. If compatible evidence is unavailable, say `Audio change not established` (or equivalent), rather than `Audio unchanged`. A known unchanged payload can coexist with changed decoding-relevant metadata; keep the claim scoped to what was compared.

The history feature must not trigger a full-library audio analysis or silently re-read historical bytes from the current file. Existing revision-associated analysis can be used when valid; unavailable historical evidence stays unavailable.

### HIST-05 — Event types and attribution (required for currently supported operations)

Record meaningful events, with types appropriate to the current product capabilities:

| Event | Meaning |
|---|---|
| First observed | File first enters the catalogue |
| Content change detected | Scan sees different bytes under the same tracked file identity |
| Previously observed content restored | Current content returns to an already-known revision; this does not imply a deliberate restore operation |
| Reader interpretation refreshed | Same bytes reinterpreted by a newer reader; not a physical edit |
| Missing detected | File inferred missing after valid scan coverage |
| Rediscovered | Previously missing file seen again, with identity continuity established |
| Excluded/reclassified | Catalogue visibility or classification changed, not necessarily the physical file |

Where attribution is unknown, prefer `Change detected during scan` over claiming a particular editor, user or exact edit time. Capture the scan/job reference and detection time; filesystem mtime may be shown separately as an untrusted timestamp hint. Multiple edits between scans may collapse into one observed difference. A change reversed before any scan may never be detected.

Future event types to integrate as those capabilities arrive: TrackLedger-managed metadata/artwork updates, file moves/renames, quarantine, restoration, verified rollback and execution failure/recovery outcomes. Link to the actual action, batch and journal records when available. Do not implement these operations in order to populate history. A proposal or approval is not an executed file change.

External renames or replacement at the same path require care: preserve identity only under the catalogue's established identity rules and do not merge ambiguous copies based on name or weak similarity. Where continuity cannot be established, show the uncertainty or separate histories. A reused path is not proof that the physical object is the same.

## 4. Technical design baseline

### 4.1 Separate content, interpretation and event history

Use a lightweight append-only `file_event` entity (or equivalent documented design) alongside the existing content revision store. Suggested fields:

- Event ID and stable file ID.
- Event type and ordered detection/recording timestamp (UTC internally).
- Previous and resulting content revision IDs, nullable where not applicable.
- Scan run/job references and, in future, action/batch/journal references.
- Provenance or actor category (scanner, reader refresh, known application operation, unknown), with no fabricated attribution.
- Relevant previous/resulting path or state when changed; bounded structured details for event-specific information.
- Idempotency identity sufficient to prevent duplicate events on retry or replay.

Use a deterministic ordering key in addition to timestamps. Index file ID plus event ordering. Write a transition event and update the current state/revision pointer in the same database transaction, using the existing job fencing and concurrency rules. Record events only for committed state changes or meaningful observations; retries, unchanged scans and status polling must not produce spurious transitions. A failed or incomplete scan must not generate false missing events.

The event log should preserve A → B → A even when revision A is shared across multiple events. A historical event's before/after values must not change silently when a later reader refreshes the same revision. Resolve the existing in-place refresh behaviour by preserving versioned interpretation snapshots or a bounded immutable snapshot/delta of affected observed fields and artwork references at the relevant event boundary. The exact storage model is delegated, but the distinction between bytes and interpretation is mandatory. A reader refresh must converge on subsequent scans without sacrificing truthful historical comparisons.

### 4.2 Differences and storage

Prefer calculating diffs on demand from retained snapshots/revisions, rather than duplicating full metadata for every event. Persist event-specific facts that cannot safely be reconstructed (paths, state, detection time, attribution, interpretation version and any necessary historical values). Avoid serialising binary artwork into event rows; retain content-addressed references where appropriate. Ensure cleanup cannot silently invalidate referenced historical evidence. If historical data is unavailable, expose that explicitly.

No full source audio copies are created by this feature. Existing backup/rollback retention remains governed by the execution architecture. No new permanent music deletion capability, filesystem writes, or automated history-driven actions are introduced.

### 4.3 API and UI

Provide authenticated, paginated per-file event and revision endpoints plus a bounded revision-comparison operation. Follow the existing API naming, schema, authentication and error conventions; do not require a specific URL shape from this brief. Authorise each requested revision against the file and library, including artwork references. Reject unrelated revision IDs and arbitrary filesystem paths. Render native metadata as untrusted text, not HTML. Bound large values and response sizes, with clear truncation indicators. Keep catalogue list queries lightweight; fetch history on opening the detail section rather than loading all revisions for all rows.

Apply the existing database role separation and worker least-privilege rules. Ensure the history API is read-only with respect to source media. No new published ports or infrastructure services are required.

### 4.4 Existing installations and migration

Upgrade a populated catalogue in place. Preserve installation ID, file UUIDs, existing revisions/tags/artwork, current pointers, scan history, duplicate decisions and other existing state.

Existing stored revisions should be browsable immediately. If displaying reconstructed legacy history, label it as reconstructed from retained observations; do not invent transition sequences, exact event times, paths or actors. A pre-feature A → B → A sequence may be unrecoverable. Current revision pointers are authoritative for what is current, not the largest observation timestamp. Same-content reader refreshes may already have overwritten old interpretations and observation times; those earlier values cannot be recovered from the present database alone.

Start authoritative append-only event recording at the upgrade boundary. An explicit initial baseline event may record the current known state, labelled as a baseline rather than as original discovery. Do not require a destructive rescan, rebuild of the database or a new full-library hash pass. Any backfill must be bounded, idempotent and honest about its provenance.

## 5. Scope and future integration

**Include:** timeline, historical revision inspection, native/normalised metadata distinction, field-level comparison, artwork and technical-property differences, truthful hash/audio evidence, append-only meaningful events, safe migration and authenticated API/UI.

**Exclude:** filesystem watching, real-time monitoring, historical audio streaming, automatic backup of every source revision, undo/rollback, tag writing, quarantine execution, external metadata providers, new duplicate-matching algorithms, cross-file history merging and a global audit dashboard. A global History view may be considered separately. The existing future execution journal remains necessary; a file timeline is a user-facing projection of evidence and events, not a replacement for the recovery journal.

Where the existing analysis and waveform caches use revision IDs, consider reuse of audio-derived results across metadata-only revisions only after compatible audio equality has been verified. Cache redesign is not a prerequisite for this feature. Do not claim that an unchanged fingerprint proves safe reuse of exact audio evidence. Keep approvals bound to the relevant revision and evidence as already specified in the architecture.

## 6. Acceptance criteria

Use disposable synthetic or redistributable fixtures and real PostgreSQL. Preserve the source hashes across every test in this read-only feature.

1. Initial scan creates a browsable baseline; an unchanged incremental/full scan creates no false content transition.
2. Change a tag externally, rescan, and verify the same file identity is retained according to the current catalogue identity contract, a new content revision is linked, and the UI shows the correct old/new value and detection time.
3. Test additions, removals, case-only edits, repeated/multivalued native tags and artwork replacement across MP3, FLAC and M4A. The UI distinguishes captured evidence from unknown/unavailable values.
4. Change source bytes without a detectable captured field change; show the hash change and unknown cause rather than asserting a metadata-only edit.
5. Restore exact prior bytes (A → B → A). Reuse the original content revision where appropriate, but preserve both transitions in order and identify the correct current revision.
6. Reprocess identical bytes with a newer reader. Record interpretation refresh distinctly from a physical change; earlier event comparisons remain stable. Repeated scans converge.
7. Verify missing and rediscovered behaviour, exclusions and partial/cancelled scans. No false missing event is created from incomplete coverage; uncertain identity continuity is not fabricated.
8. Test comparable and incompatible audio hashes, absent historical evidence and matching acoustic fingerprints. Claims are limited to the evidence actually available.
9. Compare any two retained revisions of one file; reject unrelated IDs and unauthenticated access. Verify bounded pagination, large/malformed metadata handling and safe rendering.
10. Interrupt/retry a scan at a transition boundary. Event recording and current state remain consistent, with no duplicate transition or stale worker commit.
11. Upgrade from a populated previous release. Existing data survives; legacy history is explicitly limited, and new events are captured without forcing unnecessary rescans or losing current pointers.
12. Verify history through the actual frontend and production-image smoke gate using disposable fixtures. Measure representative history queries against a catalogue of roughly 50,000 files; keep normal catalogue browsing responsive.
13. Verify no source file or music directory is modified by TrackLedger, no execution functionality is introduced, and deployment remains compatible with the established Portainer environment contract.

## 7. Activation and delivery instructions for a future agent

When the owner activates this feature, first inspect the current repository, release history, authoritative PRD/architecture, progress file, ADRs, catalogue scanner, persistence models, existing file detail UI, analysis and artwork storage. Do not assume the implementation still matches the December 2026 snapshot. Identify existing history functionality before adding overlapping features.

Prepare a bounded implementation plan, update the PRD and technical architecture to reflect the agreed feature and its actual milestone, and document material design deviations as ADRs. Keep the existing product roadmap intact unless the owner explicitly changes it. Make routine engineering and styling decisions independently; escalate only material questions about identity, historical accuracy, security, data integrity or scope.

Maintain `PROGRESS.md` throughout, prioritise functional delivery and meaningful correctness/safety tests rather than arbitrary coverage targets, and record any deferred testing or limitations. Follow the established migration, CI, exact-image smoke test, versioned GHCR publication and human NAS acceptance process. Do not claim tests or NAS checks have passed unless actually observed.

**Completion means the owner can answer, from the file detail screen, what TrackLedger observed changing, when it observed it, and which evidence supports that conclusion — without opening PostgreSQL.**
