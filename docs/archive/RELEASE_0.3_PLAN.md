# Release 0.3 plan — duplicate discovery and review

**Version:** 0.3.0 | **Starting point:** v0.2.6 (released and verified, see §1) | **Specifications:** PRD v0.8, architecture v0.4
**Status:** **W1–W13 complete; W14, the owner's NAS acceptance, is outstanding.** `docs/PROGRESS.md` §1d
holds the durable record of what was verified by execution, including the four defects found by running
the engine and the release gate rather than by reasoning about them.

0.3 answers one question: **which files may represent the same audio or recording, what evidence
supports that relationship, and which copies should I retain?**

It records evidence and durable review intent. It proposes nothing executable, writes no tags and moves
no files. The projected-state engine and the action queue are 0.4.

---

## 1. Preparation — what the repository actually contains

Checked against the repository and GitHub on 2026-12-01, not taken from progress notes.

| Claim | Verified by | Result |
|---|---|---|
| 0.2.6 is complete | `git tag`, `gh release list`, `gh run view 46692316279` | **Released.** Tag `v0.2.6` → `e583663`, equal to `main`. Release workflow succeeded: exact-image smoke gate passed, image IDs unchanged since the gate, both images pushed, GitHub release published with backend and web SBOMs |
| Automated suite | `make test` on this machine | **478 passed** against PostgreSQL 16 |
| CI on `main` | `gh run list` | Green (run 46692219588) |
| GHCR visibility | anonymous manifest request | HTTP 401 — unchanged, still **K6**, still the owner's to check |
| Schema | `backend/trackledger/migrations/versions/` | `0001` → `0002` → `0003`. Head is `0003_native_format_support` |
| Measured scan throughput | `docs/PROGRESS.md` §6, owner-reported from the NAS | 131 ms per MP3 on a full scan; 37 ms per file on an incremental that finds nothing. Not re-measured here |

`docs/PROGRESS.md` said "**0.2.6 is not released**: the version is bumped so `main` stays releasable, and
tagging is the owner's call." That is stale — the tag, the workflow run and the GitHub release all exist.
Reconciled in `PROGRESS.md` as part of W1.

### What 0.3 is built on, confirmed by reading the code

- **Catalogue identity.** `file` (path identity, state, kind) → `file_revision` (one observation per content
  hash per path, carrying SHA-256, container, codec, lossless flag, bit depth, bitrate **with its source**,
  and the per-format reader version) → `file_tags` / `file_artwork`. `asset` is content-addressed.
- **Format registry.** `catalogue/formats.py` declares support once: `.mp3`, `.flac`, `.m4a`, each with its
  own reader version. `catalogue/readers/` holds one module per container behind one observation contract.
- **Durable jobs.** `jobs/queue.py` gives lease fencing, cancellation at safe boundaries, checkpointing,
  backoff, restart recovery and expired-lease reaping. `jobs/worker.py` registers handlers that need a
  session factory. 0.3 adds a handler; it does not add infrastructure.
- **Safety.** Music mounts are `:ro` for `api` and `analysis`; `metadata` has no music mount. The probe reads
  kernel mount flags and never writes (ADR-0005). Compose safety and "no executor" are asserted by tests.
- **Existing gaps 0.3 must close.** `library.mount_identity` is never populated (needed to detect a replaced
  mount); conflicting runs are prevented only by a "status = running" count on `scan_run`.

### What is deliberately *not* in scope

Policy simulation, projected state, the action queue (0.4); provider lookups (0.5); calculated BPM/key,
spectral quality analysis, remote artwork (0.6); tag writes, moves, quarantine, execution, rollback (0.7).
No transcoding, no permanent deletion, no AI matching, no audio leaving the machine.

DUP-06 and DUP-08 are preserved, not dropped: 0.3 captures the keeper/retain/unwanted intent and the
suggested field transfers, with enough evidence for 0.4 to generate dependent proposals and for 0.7 to
enforce "transfers before quarantine". §10 records the handoff.

---

## 2. Decisions taken

Recorded as ADRs where they deviate from a specification or constrain later releases.

| # | Decision | ADR |
|---|---|---|
| D1 | FFmpeg and Chromaprint arrive in 0.3, invoked as separate programs, never linked. Both are optional capabilities: absent, the mechanisms that need them report `unavailable`, and the rest of the release works | [ADR-0016](../adr/0016-ffmpeg-and-chromaprint-as-separate-programs.md) |
| D2 | Encoded-payload hashing is per container and codec, versioned, and fails closed. MP3 excludes a leading Xing/Info/VBRI header frame, because it carries no audio | [ADR-0017](../adr/0017-encoded-payload-hash-domains.md) |
| D3 | Decoded-audio hashing is computed for **lossless codecs only**. For lossy audio it is recorded `unsupported` with its reason: it is decoder-specific and adds nothing over payload equality | [ADR-0017](../adr/0017-encoded-payload-hash-domains.md) |
| D4 | Exact relations are grouped, never pair-enumerated. Fuzzy and acoustic evidence is pair-level and never merged transitively | [ADR-0018](../adr/0018-equality-groups-and-fuzzy-pairs.md) |
| D5 | One library operation at a time, through an explicit reservation row rather than a status count, with the job lease as its fence | [ADR-0019](../adr/0019-one-library-operation-at-a-time.md) |
| D6 | Cross-codec quality is `INCOMPARABLE` by default and held for review. The single exception is a lossy file below a configurable floor against a lossless one | [ADR-0020](../adr/0020-cross-codec-quality-is-held-for-review.md) |
| D7 | *Added during the work.* An equality group skips the quality step entirely: its audio is identical by construction, so comparing bitrates inside one produces a wrong answer | [ADR-0020](../adr/0020-cross-codec-quality-is-held-for-review.md) |
| D8 | *Added during the work.* A pair already in an equality group does not also become a candidate. One relationship with several kinds of evidence is one question | [ADR-0018](../adr/0018-equality-groups-and-fuzzy-pairs.md) |
| D9 | *Added during the work.* Acoustic coverage is measured against the **longer** fingerprint, or a radio edit reads as a full-track match | [ADR-0021](../adr/0021-fingerprint-thresholds-and-coverage.md) |
| D10 | *Added during the work.* A full reanalysis reuses nothing. The first implementation only retried failures, which is an incremental run with a different name | — |

---

## 3. Evidence model

One evidence model, one review experience. A pair may carry several independent kinds of evidence; the
review shows all of them against that pair and never counts overlapping evidence as separate removable
copies.

| Mechanism | Stored as | What it establishes | What it does not |
|---|---|---|---|
| `bytes` — whole-file SHA-256 | already on `file_revision` | identical bytes, tags and artwork included | permission to remove anything |
| `payload` — encoded audio payload | `file_evidence` | same encoded audio under one documented, versioned, codec-specific extraction rule | that metadata, provenance or context match |
| `decoded` — decoded PCM | `file_evidence` | identical decoded sample sequence under explicitly recorded conditions | same encoded bytes, or same source |
| `fingerprint` — Chromaprint | `file_evidence` + `evidence_block` | with alignment, coverage and duration: *probably* the same recording | equivalence on its own; a score is not a probability |
| `text` — artist/title/version/filename/duration | `evidence_block` | a candidate worth looking at | equivalence, ever |

Every evidence row records its mechanism, algorithm version, configuration hash, status, the revision it
describes, and a `detail` document holding the inputs and the limitations that apply to it.

**Comparability is explicit.** Two payload hashes are comparable only when algorithm version *and* codec
match; two decoded hashes only when the sample format, rate and channel count match. The comparability key
is part of the group key, so an incomparable pair cannot be grouped by construction rather than by
remembering to check.

---

## 4. Work items

Dependencies are listed; anything not listed can proceed in parallel. "Acceptance" is what has to be true,
with the PRD requirement it serves.

### W1 — Reconcile the repository and write this plan
*No dependencies.*

Reconcile `PROGRESS.md` with the verified 0.2.6 release evidence, mark 0.2.6 complete, carry the open 0.2/0.2.5
gaps forward, and keep this plan current from here on.

**Acceptance:** `PROGRESS.md` contains no claim contradicted by §1. Nothing is asserted as observed that was
not run here.

### W2 — Dependencies, image and capability detection
*No dependencies.*

Add `ffmpeg` and `libchromaprint-tools` to the backend image; add `rapidfuzz` to the Python dependencies.
Write a capability probe that records, per external program, whether it is present and its version, surfaced
through `GET /analysis/status` and the worker heartbeat. Assess licences against Apache-2.0 distribution and
record versions, obligations, notices and SBOM impact (ADR-0016, closing part of **K4**).

**Acceptance:** PRD §7, architecture §11. The stack starts and the whole of 0.3 works with neither program
installed, with the dependent mechanisms reporting `unavailable` and saying why. `NOTICE` and the README's
third-party section name both programs, their licences and where their source is obtained.

### W3 — Analysis schema and migration `0004`
*Depends on: nothing. Blocks: W7–W11.*

Nine tables. `analysis_run`, `file_evidence`, `evidence_block`, `duplicate_group`, `duplicate_group_member`,
`duplicate_edge`, `review_decision`, `pair_decision`, `inheritance_suggestion`, plus `library_operation` for
D5 and `keeper_recommendation`. Additive and reversible; no existing column changes meaning.

**Acceptance:** architecture §4. `alembic upgrade head`, `downgrade base`, `upgrade` again all succeed and
`alembic check` reports no drift. A **populated** 0.2.6 database upgrades with installation identity, file
identities, revisions, tags, artwork, assets, exclusions, settings and job history intact, and with no
catalogue rebuild.

### W4 — Encoded payload extraction
*Depends on: W3 (to store results). Blocks: W7.*

One extractor per container, behind a registry mirroring `catalogue/readers/`:

- **MP3** — skip ID3v2 by its declared size, skip leading garbage to the first valid frame sync, hash the
  frame sequence to the start of any trailing ID3v1/APE/Lyrics3 tag, excluding a leading Xing/Info/VBRI
  header frame. Record frame count, first frame offset, payload length, whether a VBR header was present.
- **FLAC** — verify the `fLaC` marker, walk metadata block headers to the last-block flag, hash from the
  first audio frame to the start of any appended tag. Record the STREAMINFO properties and its declared
  MD5 of the unencoded audio as corroborating detail, never as the decoded evidence itself.
- **MP4** — parse the box tree, require exactly one audio track, read the codec from `stsd` (`esds` for AAC,
  `alac` for ALAC), enumerate sample offsets and sizes from `stts`/`stsz`/`stsc`/`stco`/`co64`, and hash the
  codec configuration followed by every sample in decode order. Refuse encrypted, multi-audio-track and
  non-AAC/ALAC files.

Fail closed: a desynchronised frame walk, an inconsistent sample table, an unknown codec or a truncated file
records `failed` or `unsupported` with a reason, never a hash.

**Acceptance:** DUP-01, DUP-07, architecture §6.3. Two files with identical audio and different tags and
artwork produce the same payload hash in all three containers. A file with different audio does not. A
payload hash is never compared across codecs or algorithm versions. Malformed input produces a recorded
failure and no hash.

### W5 — Decoded-audio hashing and acoustic fingerprints
*Depends on: W2, W3. Blocks: W7.*

- **Decoded PCM** — `ffmpeg` with an argument array, no shell, bounded timeout, streamed stdout hashed
  without buffering the audio. Native sample rate and channel count preserved; no resampling, no downmix, no
  volume normalisation. Sample representation fixed at `s32le` and recorded. Computed for FLAC and ALAC;
  recorded `unsupported` with its reason for lossy codecs (D3).
- **Fingerprints** — `fpcalc -raw -length N`, recording algorithm version, the duration analysed and whether
  the fingerprint was truncated. Raw subfingerprints stored; blocking keys derived from sampled landmarks
  into `evidence_block`.

**Acceptance:** DUP-03, DUP-07, architecture §6.5. The same PCM in a FLAC and an ALAC produces the same
decoded hash, or the reason it does not is recorded and tested as observed rather than hoped for. A lossy
re-encode does not. Fingerprint comparison is alignment-aware; no ordinary string distance is applied to a
fingerprint anywhere in the codebase.

### W6 — Text, filename and duration candidate generation
*Depends on: W3. Blocks: W7.*

Normalised artist/title/version/filename plus duration bands, originals retained. Meaningful version tokens
— featured artist, remix, live, radio, extended, instrumental, edit, dub, acoustic, bootleg — are extracted
and preserved rather than normalised away, and a contradiction between two files' tokens is recorded against
the pair. Blocking is indexed; fuzzy comparison is bounded and only ever applied within a block.

**Acceptance:** DUP-02. A file with no tags still reaches candidate generation, via its filename and its
fingerprint. No text or duration evidence raises a pair above `text_candidate`.

### W7 — The analysis engine
*Depends on: W3, W4, W5, W6. Blocks: W8, W9, W10.*

A `duplicate_analysis` job on the existing queue. Stages, each checkpointed and each cancellable at an item
boundary: reserve → verify mount identity and revision validity → compute or reuse evidence → refresh
blocking → group exact relations → generate and compare candidate pairs → recommend keepers → suggest
inheritance.

- **Owner-initiated only.** Nothing analyses on startup or deployment.
- **Incremental by default.** Evidence is reused when the revision, algorithm version and configuration hash
  all match. New and changed files, and invalidated algorithm versions, are the only work done. A full
  reanalysis and per-mechanism invalidation are both available deliberately.
- **Exact grouping reuses the catalogue's SHA-256.** No file is re-read to establish byte equality.
- **One operation per library** (D5), through a reservation row fenced by the job lease, reclaimed when the
  owning job is terminal or its lease has expired.
- **Mount identity** is populated from the worker's probe and verified before analysis. A changed mount
  fails the run with a clear message instead of analysing a different filesystem.
- **Excluded, missing, quarantined and unreadable files never participate** in matching or keeper selection.
- **Bounded.** Block size, candidate pairs per file, pairs per run, subprocess timeout, concurrency
  (default 1) and batch size are all configurable with conservative defaults. A cap that fires is reported
  as capped coverage, never hidden.
- **No transaction spans filesystem or audio work.**

**Acceptance:** JOB-01/02/03, architecture §5, §6. A 50,000-row seeded catalogue completes without
enumerating pairs quadratically. Interrupting the container mid-run leaves the database consistent and the
next run resumes. A second run with nothing changed computes no new evidence. Cancellation stops at an item
boundary. A stale lease cannot commit results.

### W8 — Keeper recommendations
*Depends on: W7. Blocks: W9, W10.*

The agreed ranking, applied in order, with the criterion that decided recorded: valid/playable audio →
best supported audio quality → reliable metadata completeness → artwork quality → preferred file location →
deterministic tie-breaker.

Quality comparison is codec-aware and returns better/worse/equal/**incomparable**. Bitrate compares only
within a codec and only between comparable bitrate sources. Cross-codec cases are incomparable and held for
review, with one configurable exception (D6). There is no composite cross-codec quality score, and no
transcode detection.

A group whose quality cannot be settled, or which contains no valid file, produces `unresolved` with its
reason rather than a forced winner.

**Acceptance:** DUP-05. A higher-quality file with worse tags wins. A 256 kbps AAC is never ranked against a
320 kbps MP3. A FLAC is not automatically preferred to a 320 kbps MP3. Every recommendation carries its
explanation, and every one is overridable.

### W9 — Decisions, protections and bulk review
*Depends on: W7, W8. Blocks: W10.*

- **Group decisions** — keeper / retain / unwanted per member, scoped to a stable group key and to the
  revision they were decided against.
- **Pair decisions** — distinct (rejects the match) or equivalent (accepts it), scoped to the revision pair.
- **Last-keeper protection** — a decision set that would leave any group containing the file with no keeper
  or retained member is refused, with the conflicting groups named.
- **Staleness, not deletion** — when a file's revision changes, or its evidence's algorithm version or
  configuration moves, affected decisions are flagged for re-review and excluded from active intent. They
  are never silently discarded or silently carried forward.
- **Bulk** — frozen cross-page selection with an exact count, a preview listing affected groups and files and
  the exceptions that will be skipped, and an explicit confirmation. Bulk keeper acceptance is restricted to
  exact-match classes; acoustic and fuzzy candidates can never be bulk-marked unwanted.
- **Undo** — any decision is revocable, and the counts move with it.

**Acceptance:** DUP-04, DUP-06, DUP-07. Decisions survive a restart and an equivalent rerun. A rejected pair
is not resurrected by a rerun that changed nothing. Conflicting keeper decisions across overlapping groups
are detected. Bulk selection spans pages. No decision can leave a group without a valid keeper.

### W10 — API
*Depends on: W7, W8, W9. Blocks: W11.*

Analysis control and status; group and pair listing with filtering, sorting and pagination; group and pair
detail; decisions; selection and bulk; inheritance intent. Filters and sort keys are allowlisted, as the
catalogue's already are. Every route is authenticated. The Overview's `duplicates` metric stops reporting
`unavailable` and starts reporting measured counts, with analysis freshness reported separately from scan
status.

**Acceptance:** architecture §10. Unauthenticated access is refused. Counts use distinct files and
distinguish candidates, confirmed equality, reviewed equivalence and keeper/unwanted decisions. Nothing
stale, failed, capped or unanalysed is presented as a clean result.

### W11 — Review interface
*Depends on: W10.*

A Duplicates area in the existing dark-only shell: a coverage and freshness header including capability
warnings; a group list filterable by evidence class, decision status and whether quality differs; a group
detail view comparing members side by side — path, container and codec, technical properties with bitrate
provenance, tags, artwork, version tokens, and every piece of evidence with its algorithm, version and
limitations — with the keeper recommendation and its reasoning; a candidate view for acoustic and fuzzy
pairs showing score, alignment offset, coverage, duration difference and contradictions; bulk selection with
preview and confirmation; and analysis controls for per-mechanism, run-all and full reanalysis.

**Acceptance:** DUP-04, PRD §6. Keeper selection, retaining everything, marking distinct, splitting a group
and revisiting a decision are all reachable. Bulk preview shows what will change before it changes. No
accessibility compliance project; visual design is delegated.

### W12 — Fixtures, tests and the release gate
*Depends on: W4–W11.*

Synthetic, legally redistributable fixtures only, generated by an extended
`fixtures/generate-audio-fixtures.py`. The minimum set, with each one's expected classification documented:

identical bytes; identical encoded audio with different tags and artwork, in each of the three containers;
different encoded audio with similar metadata; the same PCM as FLAC and as ALAC; the same recording
re-encoded at different bitrates and in different codecs; radio versus extended edit; a different mix; live
versus studio; a shared intro with a different ending; the same title as a genuinely different recording;
a compilation copy; missing tags; a misleading filename; a misleading extension; a corrupt and a truncated
file; and an A~B~C chain where A and C differ.

Extend the suite and the exact-image release smoke gate with real analysis and review assertions. Record
deliberately deferred non-critical tests in `TEST_DEBT.md`; defer nothing that bears on integrity,
read-only safety or a release gate.

**Acceptance:** PRD §8 0.3 gate. Fixture classification matches what is documented. Source fixture bytes are
byte-identical before and after analysis. No write-capable music mount and no execution route exist. A
50,000-row seeded catalogue is analysed with measured timing and resource usage recorded — measured, not
targeted.

### W13 — Documentation and release
*Depends on: W12.*

PRD and architecture updates where 0.3's confirmed decisions require them; ADRs 0016–0020; README, the
environment reference and `.env.example`; migration and upgrade instructions; `TEST_DEBT.md`; release notes;
`PROGRESS.md` maintained throughout rather than at the end. Version consistency across `VERSION`,
`backend/trackledger/__about__.py` and `frontend/package.json`. Publish `v0.3.0` through the existing
workflow. No Portainer automation.

### W14 — NAS acceptance — owner gate — **OUTSTANDING**
*Depends on: W13.*

**The owner's, not the agent's.** Deploy `v0.3.0`; verify the existing catalogue and authentication survive;
run analysis against representative read-only fixtures or a small representative copy first, then the real
collection; review a sample of each evidence class and of the keeper recommendations; exercise bulk
decisions; measure resource usage; verify restart and reanalysis behaviour. 0.4 does not begin until this is
accepted. No NAS acceptance is claimed here before the owner confirms it.

---

## 5. Sequencing

```
W1 ──┐
W2 ──┼── W3 ──┬── W4 ──┐
     │        ├── W5 ──┼── W7 ── W8 ── W9 ── W10 ── W11 ── W12 ── W13 ── W14
     │        └── W6 ──┘
```

W1 and W2 are independent of everything. W4, W5 and W6 are independent of each other once W3 lands. W7 is
the integration point and the longest item. Each of W4–W11 keeps the stack working as it lands.

---

## 6. Resource limits

Conservative defaults, every one configurable. The NAS runs other services.

| Setting | Default | Why |
|---|---|---|
| `TRACKLEDGER_ANALYSIS_CONCURRENCY` | 1 | One CPU/IO-heavy task. Applies to subprocess mechanisms, where threads genuinely parallelise |
| `TRACKLEDGER_ANALYSIS_SUBPROCESS_TIMEOUT_SECONDS` | 120 | A hostile or malformed file must not occupy a worker indefinitely |
| `TRACKLEDGER_ANALYSIS_BATCH_SIZE` | 50 | Matches the scanner's commit batch; bounds work lost to a cancellation |
| `TRACKLEDGER_ANALYSIS_MAX_BLOCK_SIZE` | 500 | A block of "Greatest Hits" would otherwise be quadratic on its own |
| `TRACKLEDGER_ANALYSIS_MAX_CANDIDATES_PER_FILE` | 50 | Bounds queue growth per file |
| `TRACKLEDGER_ANALYSIS_MAX_PAIRS_PER_RUN` | 250000 | Bounds a single run's output |
| `TRACKLEDGER_FINGERPRINT_LENGTH_SECONDS` | 120 | Enough for alignment; bounds decode cost |
| `TRACKLEDGER_FINGERPRINT_MATCH_THRESHOLD` | 0.85 | Probable recording, with coverage and duration corroboration |
| `TRACKLEDGER_FINGERPRINT_CANDIDATE_THRESHOLD` | 0.70 | Worth a look, nothing more |
| `TRACKLEDGER_TEXT_MATCH_THRESHOLD` | 0.88 | Candidate generation only |
| `TRACKLEDGER_KEEPER_LOSSY_FLOOR_BPS` | 192000 | The one cross-codec exception (D6) |

Streaming reads and streaming decode throughout; no audio file is held in memory. Progress reports stage,
processed and total, failures, and reused and skipped counts. No throughput figure is published without a
measurement behind it.

---

## 7. Migrations

One migration, `0004_duplicate_analysis`. Additive: new tables and indexes only, plus the population of the
existing dormant `library.mount_identity` column by the worker at runtime rather than by the migration,
which has no music mount. Reversible. Tested on a **populated** 0.2.6 database as well as an empty one. No
catalogue rebuild, no re-scan required, no existing identity disturbed.

---

## 8. Verification

| Property | How |
|---|---|
| Fixture classification | Automated, per fixture, against documented expectations |
| Read-only safety | Fixture SHA-256 digests compared before and after analysis, in the suite and in the release gate |
| No execution route | Existing Compose safety tests extended to the analysis worker |
| Payload and decoded semantics | Unit tests per container and codec, including incompatible comparison domains |
| Fingerprint behaviour | Alignment, coverage, duration corroboration and the shared-intro case, on fixtures |
| Keeper ranking | Quality-beats-tags, unresolved cross-codec, multiple retained, inheritance conflicts |
| Decisions | Restart, rerun, revision invalidation, overlapping groups, last-keeper protection |
| Incremental reuse | Second run computes nothing; algorithm-version bump invalidates only what it should |
| Scale | 50,000-row seeded catalogue, asserting no quadratic pair enumeration, with measured timing recorded |
| Upgrade | Populated 0.2.6 database, then container recreation, with identities and settings intact |
| End to end | Authenticated: start analysis, observe real progress, inspect evidence, save and revisit decisions; unauthorised access refused |

---

## 9. Risks

| Risk | Mitigation |
|---|---|
| FFmpeg and Chromaprint licensing against Apache-2.0 distribution (**K4**) | Separate programs, never linked; licences, versions and obligations recorded in ADR-0016, `NOTICE` and the README; both optional at runtime, so the decision is reversible |
| Image size grows by roughly 100 MB over a home connection | Measured and recorded in ADR-0016. Reversible: the capability probe means an image without them is a working deployment with fewer mechanisms |
| MP4 sample-table parsing is intricate and real files are irregular | Fail closed, report coverage gaps explicitly, and provide other evidence for the same file rather than a fragile parser that claims full support |
| The 31-minute incremental scan floor also floors analysis | Analysis reuses catalogue SHA-256 and does not re-walk the library for exact grouping. Measured at acceptance. **Not** turned into a general optimisation release |
| Acoustic thresholds tuned on synthetic fixtures may not transfer | Thresholds configurable; uncertain cases surfaced for review rather than decided; no accuracy claimed beyond the fixtures |
| ALAC edit lists and encoder delay may defeat FLAC↔ALAC decoded equality | A fixture pair tests it and records what is **observed**. If they differ, that is a documented limitation, not a silent inequality |
| Review at 50,000-file scale | Server-side pagination, frozen selection, counts from the database. No full catalogue in the browser |

## 10. Handoff to 0.4 and later

- `review_decision` and `pair_decision` are the durable intent 0.4 turns into `QUARANTINE_FILE` proposals.
  0.3 deliberately generates no actions.
- `inheritance_suggestion` carries target, source, field, proposed value, conflicts and rationale, with an
  accept/decline intent. 0.4 builds `SET_TAG_FIELDS` and `SET_ARTWORK` proposals from it; 0.7 must enforce
  that accepted transfers execute **before** any quarantine of their source (DUP-08).
- Last-keeper protection is enforced over review intent in 0.3 and must be re-enforced over proposals and
  again at execution. Enforcing it once is not enough.
- Fingerprints are local in 0.3. AcoustID and other network providers are 0.5, and the stored algorithm
  version and analysed duration are what make that lookup possible without recomputing.
