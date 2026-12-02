# Release 0.2 — Catalogue: Implementation Plan

**Status:** Approved by the owner, 2026-12-01
**Specifications:** PRD v0.7 §5.1, §8.2 · Technical architecture v0.3 §6, §12
**Prerequisite:** Release 0.1 accepted on the NAS ✅ (2026-12-01)
**Date:** 2026-12-01

---

## 1. What 0.2 is

A **full read-only inventory** of the library, and a UI that makes 50,000 files comprehensible.

0.2 reads. It does not match, compare, enrich or change anything. The gate is that you can point it at your
real collection, scan it, and understand what you have — with every number on screen traceable to a file.

### Explicitly out of scope (PRD §8.2, final bullet)

No duplicate grouping or matching · no encoded-payload hashing · no fingerprints · no external metadata or
artwork retrieval · no calculated BPM or key (reading *existing* BPM/key tags is allowed) · no proposals ·
no music mutations · no executor · no writable music mount.

---

## 2. What changed in the specifications, and what it costs us

PRD v0.7 and architecture v0.3 refine 0.2 substantially. Five changes shape the work:

| Change | Consequence |
|---|---|
| **Quarantine lives inside the library root** (`_quarantine`), pruned *during traversal* | The scanner must exclude it structurally, not filter afterwards. Changing the path must keep excluding the old one |
| **Issue-driven, bulk-first** (principle 10) | The Overview is the product's front door, not a dashboard afterthought. Every count opens a filtered workspace |
| **Portability by design** (principle 11) | The database holds evidence and operational state, never indispensable musical information |
| **Per-service database roles required** | Closes debt D1 and known issue K8 from 0.1 |
| **Dark-only UI** | Our 0.1 shell has a light/dark toggle. A deliberate reversal, not drift |

### 2.1 A dependency finding that changes the design — verified

The architecture (§6.2) says "Parse via Mutagen and FFprobe". I tested what each is actually needed for:

```
mutagen 1.48.1  installs and imports on Python 3.13.1  ✅
pillow  13.0.0  installs and imports on Python 3.13.1  ✅
ffprobe         NOT present in python:3.13-slim-trixie
```

`mutagen.mp3.MPEGInfo` reads `length`, `bitrate`, `sample_rate`, `channels`, `bitrate_mode`
(CBR/VBR/ABR/UNKNOWN), `layer`, `version` and `mode` **from the MPEG frame headers** — confirmed by reading
its source. That is exactly what CAT-04 requires, and it satisfies "bitrate is measured from audio, not
trusted from a tag".

**Proposal:** omit FFmpeg from 0.2. It would add roughly 100 MB to the backend image and raise the licensing
question tracked as K4 (FFmpeg's licence depends on its build configuration), in exchange for nothing 0.2
needs. Introduce it in 0.6, where spectral analysis genuinely requires it, with the licence review that
PRD §7 and architecture §11 already demand.

This is a deviation from the architecture's wording and needs an ADR and your agreement. **This also closes
K3** — the audio dependencies for 0.2 do work on Python 3.13.

---

## 3. Work items

Sequential unless noted. Each is independently testable.

### V1 — Per-service database roles
Closes D1/K8. Three roles with maintained grants: `trackledger_migrate` (DDL), `trackledger_api` (read,
plus insert into the job queue), `trackledger_worker` (read/write its own operational tables). Bootstrap
must not destroy an existing 0.1 database, and the upgrade path has to work on the owner's deployed NAS.
**AC:** a 0.1 database upgrades in place without data loss; the API role cannot execute DDL, proven by a
test that expects the failure; default privileges are set so a future migration's tables are reachable.

### V2 — Single-owner authentication
Username and password from deployment-configured environment variables, Argon2id hashing, secure HttpOnly
SameSite cookie sessions, CSRF defence, login rate limiting. **No account setup UI**, no default password.
Protects catalogue, artwork, settings and job data, not only state-changing endpoints.
**AC:** unauthenticated access to every protected endpoint returns 401; `/health` stays unauthenticated;
no credential appears in any log or response; a missing password configuration fails startup with an
actionable message.

### V3 — Catalogue schema
`library`, `scan_run`, `file`, `file_revision`, `file_tags`, `asset`, `file_artwork` per architecture §4.
Original observations stored separately from normalised searchable fields (CAT-03). One library exposed in
the UI, but the entity exists so multi-library is not precluded.
**AC:** `alembic upgrade head`, `downgrade base`, `upgrade head` repeatable; `alembic check` clean; unique
active path per library enforced by the database; indexes support the catalogue queries V7 needs.

### V4 — Scan traversal, containment and exclusions
Owner-initiated only — **no scan on deployment**. Recursive walk without following symlinks, path
containment via directory descriptors rather than string prefixes, configurable exclusions, and the
reserved quarantine subtree pruned **during** traversal (CAT-11). Coverage and error tracking, so missing
files are only inferred after complete successful coverage of a subtree.
**AC:** fixtures covering nested quarantine, user exclusions, a *previous* quarantine location, path
escapes, symlink aliases and unreadable directories; a rescan does not rediscover quarantined files;
partial coverage never marks files missing.

### V5 — File observation: hash, tags, technical properties
Streaming SHA-256 with identity re-verification before and after the read. Mutagen for raw ID3 capture
(including unknown and custom frames, with multiplicity preserved) and technical properties. Parsing
failures remain visible rather than silently dropping a file.
**AC:** malformed, truncated, untagged and VBR fixtures all produce a catalogue row with an explicit
outcome; source bytes verified unchanged by checksum before and after; an unchanged incremental rescan
creates no new revision.

### V6 — Embedded artwork and thumbnails
Content-addressed storage by SHA-256 in the assets mount, deduplicated, with per-revision associations
preserving original bytes, picture type and descriptors. Bounded thumbnails with safe decoding, pixel and
byte limits, atomic publication. Corrupt images surface without failing the scan.
**AC:** a decompression-bomb fixture is rejected by limits rather than exhausting memory; identical artwork
across many files is stored once; workers write assets, the API serves them read-only.

### V7 — Catalogue API
Cursor pagination, allowlisted filter and sort fields, file detail with original tags and provenance.
**Server-side bulk selection**: select-all-matching returns an exact count and a frozen selection, not a
filter re-evaluated later (CAT-09, and architecture §10 is explicit about this).
**AC:** filters and sorts are allowlisted and reject anything else; a 50,000-row seeded catalogue answers
common queries within the PRD's 1 s p95 target, measured and recorded; selection count matches what a
subsequent operation would act on.

### V8 — Issue-driven Overview
Actionable counts for missing or placeholder essential tags, incomplete optional tags, artwork gaps,
inconsistent metadata and unreadable files. **Must distinguish not analysed / unavailable / in progress /
zero issues** — never implying completeness before analysis, and never fabricating a value for a metric
whose stage has not shipped.
**AC:** with an empty catalogue every metric reads "not analysed", not zero; every count opens the
corresponding filtered workspace; counts reconcile with the filtered result.

### V9 — Scan orchestration and job control
Scan jobs on the existing 0.1 queue: durable progress, checkpointing, cancellation at safe boundaries,
resume after restart, bounded resource usage. Incremental by default; explicit full verification rehashes.
**AC:** a scan killed mid-run resumes without duplicating rows; cancellation takes effect at an item
boundary; full verification demonstrably rehashes while incremental does not.

### V10 — Frontend shell and catalogue UI
**Dark-only.** Navigation: Overview, Catalogue, Jobs, Settings — nothing for features that do not exist.
Server-side pagination and virtualisation, persistent filters, cross-page selection with explicit counts,
artwork thumbnails, visible errors.
**AC:** 50,000 rows remain responsive; selection spanning pages shows an exact count before any bulk
action; no business rule is reimplemented in the UI.

### V11 — Safety, smoke gate and performance
Extend `scripts/smoke-test.sh` with a catalogue scan over fixtures, asserting unchanged source bytes.
Carry forward every 0.1 safety assertion. Measure and record real throughput on the NAS.
**AC:** the release gate scans fixtures and verifies byte-for-byte integrity; the P0 items in
`TEST_DEBT.md` stay closed; measured performance is documented, including where it falls short.

### V12 — Documentation and release 0.2.0
README, environment reference, upgrade notes covering the database role migration, and `PROGRESS.md`.

### V13 — NAS acceptance (human gate — yours)
Deploy to a **small representative copy first**, then the full library read-only. Record measured
throughput and gaps before 0.3.

### Sequence

```
V1 → V2 → V3 → V4 → V5 → V6 → V7 → V8 → V9 → V10 → V11 → V12 → V13
```

V7/V8 and V10 can overlap once the API contract is fixed.

---

## 4. Approach to testing

Per your standing direction, not coverage-driven. Concentrated where failure is silent or expensive:

- **Scan correctness** gets real tests. Quarantine exclusion, path containment and partial-coverage
  semantics are exactly the places where a bug quietly produces a wrong catalogue rather than an error.
- **Source-byte integrity** is asserted in the smoke gate on every release, as it is now.
- **The P0 items** in `TEST_DEBT.md` stay closed, and the one still open — no automated assertion that
  containers run non-root — gets closed in V11 while I am there.
- Everything else is logged in `TEST_DEBT.md` rather than written.

---

## 5. Decisions — settled 2026-12-01

1. **Omit FFmpeg from 0.2.** Approved. [ADR-0009](../adr/0009-no-ffmpeg-in-release-0-2.md) accepted.
2. **Database role migration on the live deployment.** Approved; must upgrade in place without data loss.
3. **Synthetic fixtures only.** The owner's real library is **not** to be used during development. V13
   acceptance is the owner's own, on their own terms.

---

## 6. What I will not do

- Implement any 0.3+ functionality, including "just the model" for duplicates.
- Change anything about the read-only guarantee.
- Report a performance number I have not measured.
- Mark V13 complete. That is yours.

---

## 7. Closeout — release 0.2.4, 2026-12-01

The owner asked for 0.2.4 to close the milestone, and for the PRD to be re-checked rather than the plan.
That distinction mattered: this plan's work items were all complete, and three PRD requirements were not.

**Built in 0.2.4, having been specified and missed:**

- **Job cancellation and retry** (JOB-03, §8.2). The queue honoured cancellation from 0.2.0 and the worker
  stopped at safe boundaries, but no endpoint and no control existed. The owner ran a multi-hour scan with
  no way to stop it short of restarting the container.
- **Artist and album browsing** with counts and drill-down (CAT-09). Added as views inside the Catalogue
  rather than a fifth navigation item, because §8.2 fixes the navigation at four and CAT-09 explicitly
  rules out an album-first workflow.
- **Format and bitrate distribution** (CAT-06).
- **Mount identity and free space in Settings** (CAT-01).
- **Elapsed time on jobs** (JOB-01).

**Fixed in 0.2.4, found by the owner on their own library:**

- Issue counts included every file the traversal inventoried, so artwork and playlists were reported as
  missing their artist. See [ADR-0013](../adr/0013-issue-counts-are-about-audio.md).
- The worker reported itself dead during any job longer than the staleness window.
- Long failure output filled the Jobs page; it is one line until expanded.

**Judged met without new work, with the reasoning recorded in `PROGRESS.md`:** CAT-10's per-field
coverage (the issue counts are that measure, and 0.2.4 added their denominator) and JOB-01's `paused`
state (deliberately absent; nothing in 0.2 can pause).

**Not done, and not claimed:** CAT-09's configurable columns, CAT-07's audio preview (P1), JOB-04 and
JOB-05 (P1, release 0.8), and V11's measured performance — which remains the owner's to supply from the
NAS, since synthetic numbers from a developer laptop would not answer the question the PRD asks.

### What remains before 0.3

| # | Item | Owner |
|---|---|---|
| V13 | NAS acceptance of 0.2.4 | **The owner.** The milestone gate |
| K9 | Measured throughput on real hardware | Needs a real scan; 0.2.4 shows elapsed time on the Jobs page, which is where the number comes from |
| K6 | Confirm GHCR package visibility | Open since 0.2.0; the registry step passes and the NAS pulls |
