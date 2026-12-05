# Active Release

Version: v0.3.9
Branch: 0.3.9
Status: released

## Verification — 0.3.9

**No verification was recorded here for 0.3.9, and none is reconstructed below.** This section
states only what can be established from the repository, because an invented verification bar
reads exactly like a real one.

What is established: 0.3.9 merged into `main` as pull request #22, is tagged `v0.3.9`, and that
tag is an ancestor of `origin/main`. The working tree is clean. `VERSION`,
`backend/trackledger/__about__.py` and `frontend/package.json` agree on 0.3.9.

What it shipped is recorded in the [changelog](../../CHANGELOG.md): waveform generation for
both tracks of each visible candidate pair, a dedicated Playback column in the catalogue, the
redundant lossless badge removed for FLAC, cancelled jobs in history, and Catalogue-style
tables and filters for Running Jobs and Job History.

**What is not established, and should not be assumed:** whether `make verify` was run and what
it returned, whether the migration round-trip was exercised, and whether the NAS acceptance and
publication steps were performed. `/work-plan` should either obtain those results from whoever
ran the release or record plainly that they were not captured.

## Previous release — Job visibility and duplicate review

Version: v0.3.8
Branch: 0.3.8
Status: released

## Verification — 0.3.8

- The repository gate passed with 986 backend tests and 92 frontend tests. Both focused audio tests also passed, including the additional quiet-transition regression.

- A disposable PostgreSQL library with 9,927 proven groups returned a preview of 5,553 suggestions in 0.24 seconds. After interruption, resumption, and one deliberately invalidated suggestion, the database contained 5,552 keeper decisions and 5,552 unwanted decisions. Repeating confirmation and running the worker again preserved those totals.
- A generated MP3 with one second of added leading silence and 1.6 seconds of added trailing silence qualified under the default audio tolerances. A separately encoded version with changed music in the final second stayed in review.
- Actionlint passed for CI, main verification and release. Local workflow checks exercised matching and stale PR evidence, a direct push, failed main verification and an off-main tag. Hosted workflow execution occurs after push.
- The packaged stack passed all 73 smoke assertions using fixture music. Additional requests through the authenticated web proxy returned scan and analysis results, saved all eight eligible keeper groups, verified the candidate backlog and automatically matched two pairs.
- A focused audio regression checks that quiet music mixed into the final second stays in review even when overall similarity exceeds 99%.

## Previous release — Duplicate review

Version: v0.3.7
Branch: 0.3.7
Status: released

## Verification — 0.3.7

Checked on 4 December 2026 against the 0.3.7 working tree.

| Acceptance check | Result |
| --- | --- |
| Repository gate | `make verify` passed with 982 backend tests and 90 frontend tests, zero skips. Backend and frontend lint and types, backend formatting, the production web build and both Compose validations passed. |
| Migrations | The PostgreSQL integration suite upgraded to head (0006), downgraded to base, upgraded again and checked for model drift. All passed. |
| Candidate identity | Integration tests cover historical and current revisions at the same path, a distinct current copy, list and summary counts, and refusal of a verdict on a stale pair. |
| Keeper table and docked player | Mounted UI tests verified distinct reason and keeper cells. Headless Chrome at 1440×900 and 720×900 verified long paths fit the keeper cell, the state badge fits, and the player queue opens above the review drawer. |
| Waveforms | Mounted tests verified a single batch read, generation on Play, shared time scaling and cache failure handling. Browser checks at both sizes verified the shorter preview occupied 70% of the width of the longer one for 210 s and 300 s tracks. |
| Packaged stack | All 73 smoke assertions passed on an isolated local development Compose stack with fresh storage and fixture audio. An additional check verified anonymous refusal, authenticated batch lookup and delivery of a real media-worker waveform through the web proxy. The fixture integrity check passed. |

The changelog and user guide describe the review changes. The version mirrors agree on 0.3.7.
The patch introduces no migration or environment setting. Review of the changed files found
no added credentials or audio files. REQ-026 remains an inbox request for future work.
Production NAS acceptance and publication are outside this local verification.

## Previous release — Duplicate analysis fixes

Version: v0.3.6
Branch: 0.3.6
Status: released

Duplicate analysis lease renewal, FFmpeg probe recovery and dashboard coverage are recorded in the [changelog](../../CHANGELOG.md). The analysis and duplicates API suites passed all 102 tests.

## Previous release — Audition

Version: v0.3.5
Branch: release/trackledger-0.3.5
Status: released


<!--
The single current delivery scope. Written by /work-plan, executed by /work-release (or
/work-spike when every item is a spike), closed out by /work-plan. Not a second backlog —
work not being built now belongs in backlog.yml.

Status values: none, proposed, approved, in-progress, testing, ready-for-release, released,
abandoned (requires an "## Abandonment note"), cancelled. Full meanings: work-model skill.

The Status line above is this release's external interface — the only signal outside the
running session of where it has got to. Both delivery commands move it as they go: a code
release runs approved -> in-progress -> testing -> ready-for-release, a spike release runs
approved -> in-progress -> ready-for-release. Work item statuses below it are not a
substitute; closeout reads the top-level line alone.

Version and branch handling — assignment timing, the version-before-branch-name ordering,
and the Branch: line recorded beside Version: above — are specified in /work-release Steps
2 through 2b. This file only ever records the outcome; it never decides it.

Section skeleton for a proposed release:

  ## Selected work items
  ### <WORK-ID> — <title>
  Source: <REQ-ID>
  Type: <type> | Priority: <priority> | Status: <status>
  <what is being built, and the constraints on it. Point at backlog.yml for the
  full acceptance criteria rather than duplicating them.>

  ## Decisions
  Choices already made that constrain implementation. Stated as decisions, not
  discussions.

  ## Decisions needed
  What is still open, and who resolves it.

  ## Out of scope
  Boundaries within this release's own theme — what a reasonable reader might
  assume is included but is not. Not a list of backlog items that were considered
  and not selected; that is backlog.yml's job. 0-3 bullets, or "None."

  ## Required agents
  Names from project.yml agents[], each with what it is needed for.

  ## Verification bar
  Per item, what must be true to call it done.

  ## Blockers

  ## Deferred items for PM

### Releases 0.3.6 to 0.3.9 shipped without work items, so `backlog.yml` no longer reflects what is built
Recorded by the release coordinator on 5 December 2026 while reconciling the work files after
0.3.5's release session was handed over mid-flight.

Four releases shipped and merged after 0.3.5 — 0.3.6 duplicate analysis fixes, 0.3.7 duplicate
review, 0.3.8 job visibility, 0.3.9 jobs and catalogue work — and none of them is represented in
`backlog.yml`. Every `done_in` value in that file is `v0.3.5`, no entry has `source_release` set,
and the highest identifier is still WORK-027. The work itself is real and is described in the
changelog; what is missing is its representation in the model.

Two consequences worth separating. The first is that the backlog understates what has been
delivered: any existing item those releases happened to satisfy is still sitting at `ready`, and
nobody can tell which from the files alone. The second is that four releases' worth of decisions
and verification were recorded in prose in this file rather than against items, so there is no
per-item acceptance record for them.

**This is deliberately not backfilled.** Reconstructing work items for shipped releases from
changelog entries would produce plausible-looking history that nobody verified, which is the
failure this note exists to prevent rather than cause. The only person who can say what those
releases were meant to satisfy is whoever ran them.

I checked the first consequence rather than leaving it as a task, and the answer narrows this
usefully: **none of the 18 `ready` items was satisfied by 0.3.6 to 0.3.9.** Those four releases
shipped duplicate-review refinement, keeper decisions, recording verdicts and job visibility —
none of which appears in `backlog.yml` under any identifier. The nearest miss is WORK-023,
"Configurable catalogue columns": 0.3.9 added a Playback column and removed a redundant badge,
but nothing user-configurable, so it stays `ready`. This judgement is from changelog entries and
item titles rather than a line-by-line audit, so treat it as a strong prior rather than a
finding, but it means no `ready` item is secretly done and the next planning session will not
propose work that already shipped.

So the real gap is narrower than it first looks, and also less recoverable: it is not that
existing items went unmarked, it is that four releases of *new* scope were never represented at
all. That history is better recorded as a gap than rewritten.

Worth deciding alongside it: release branches are now named `0.3.6`, `0.3.7` and so on, while
`project.yml` and `/work-release` produce `release/<project-slug>-<version>`. The manifest and
the repository disagree about branch naming, and one of them should change.
  Added during a release when something out of scope surfaces. /work-plan triages each
  entry — a decision becomes a request, specified work goes straight to backlog.yml with
  source_release set, and a note-only finding goes to the durable record — then removes
  the block. Write each entry with enough detail to act on without this session.
-->

## Release goal

Audition a specific physical copy in the catalogue, duplicate review or file
detail. Stream original audio over authenticated byte ranges, preserve playback
through navigation and let the owner queue copies and seek through a waveform.
Keep all music mounts read-only.

WORK-024 restored the verification gate. WORK-027 fixes analysis of long
tracks on PostgreSQL. Migration 0005 precedes the waveform cache in 0006,
keeping a single Alembic head.

## Selected work items

### WORK-024 — Make the integration-test skip guard test database reachability, not variable presence
Source: REQ-022
Type: bug | Priority: high | Status: done
The integration guard now probes PostgreSQL. An absent development database
can skip integration tests locally. An incorrect explicit configuration fails,
and CI requires database coverage. See the verification record below.

### WORK-001 — Authorised audio streaming endpoint with HTTP byte-range support
Source: REQ-005
Type: feature | Priority: high | Status: done
The dependency for the whole release. Serve a catalogue file's bytes by internal file ID,
resolved and validated against the configured library root and the current catalogue revision,
never by a browser-supplied path. Ordinary HTTP byte ranges with correct 206, 416, Content-Range
and Content-Length; bounded chunked streaming rather than whole-file buffering; MIME type from
the detected container and codec rather than the extension. Fail closed on traversal, symlink
escape, excluded and quarantine paths, and on a file that changed on disk since the last scan.
Authenticated same-origin only, honouring existing session and CSRF rules, with no token in any
URL or log line. Serving a range must not re-read or re-hash the whole file. Full acceptance
criteria in `backlog.yml`.

### WORK-002 — Persistent docked player mounted in the authenticated app shell
Source: REQ-002
Type: feature | Priority: high | Status: done
Mount the audio element once, above the router, in the authenticated shell, so SPA navigation,
filter and page changes, duplicate group selection and detail views never restart it. Dock it
across the bottom spanning the full app width including the navigation column, reserving layout
space so nothing is obscured, hidden until first playback. Shows artwork thumbnail with
fallback, title and artist falling back to filename, elapsed and total time, and container/codec
with a bitrate or lossless indicator so the owner can tell which physical copy is playing.
Dismiss stops audio and clears the current item but keeps the queue; sign-out clears everything.
Beatport is the interaction reference only — existing dark theme tokens throughout. Full
acceptance criteria in `backlog.yml`.

### WORK-003 — Play and add-to-queue controls on playable file rows
Source: REQ-001
Type: feature | Priority: high | Status: done
Play/pause and a separate add-to-queue control on playable physical-file rows, after State where
the layout allows, with every existing column retained. Same controls in duplicate review and
file detail; no bulk playback on artist or album aggregates. The current-file indicator resolves
on catalogue file ID, so two rows for the same recording never both light up. Controls must not
navigate, select or toggle a checkbox as a side effect. Unsupported, ancillary, missing, excluded
and quarantined entries offer no control at all. Full acceptance criteria in `backlog.yml`.

### WORK-004 — Session-scoped upcoming queue reachable from the player
Source: REQ-004
Type: feature | Priority: high | Status: done
A client-side, session-scoped queue behind the player's queue toggle, shown as a compact overlay
consistent with existing UI patterns — not a route and not a column. Append without interrupting;
current track shown separately from upcoming; play, remove, reorder and clear. End of track
advances, then stops. Previous and next traverse a bounded history with documented semantics.
Unplayable items are skipped visibly and never looped over, and never silently substituted with a
different physical copy. Full acceptance criteria in `backlog.yml`.

### WORK-005 — Waveform peak envelope generation, caching and API
Source: REQ-003
Type: feature | Priority: high | Status: done
A versioned min/max peak envelope over time buckets, computed from decoded audio of the whole
file, returned as a compact summary — never full PCM. Bounded decode time, memory and subprocess
lifetime with conservative configurable defaults. Cached on file content or revision plus
algorithm version, never on artist, title or path; invalidated when the audio input or the
algorithm version changes; concurrent requests for one revision collapse to a single generation.
Lazy and per requested track through a bounded worker — no full-library precompute and no
library-wide waveform job. Migration 0006 stores the envelope in PostgreSQL. The music tree remains read-only. Full acceptance criteria in `backlog.yml`.

### WORK-006 — Waveform display and click-to-seek in the player
Source: REQ-003
Type: feature | Priority: high | Status: done
Render the envelope across most of the player width, separating played from unplayed audio and
marking position, with elapsed and total duration alongside. Click and drag seek to the
corresponding time in the playing file, across its real duration, without touching the queue.
Driven by media events and currentTime, never by a timer. While an envelope is pending, or after
a generation failure, a conventional seek bar renders in its place and is fully usable — this
fallback is required, not optional. No placeholder or synthesised shape may ever stand in for real
audio. Full acceptance criteria in `backlog.yml`.

### WORK-027 — Analysis run fails on real tracks because fingerprint evidence exceeds the index row limit
Source: REQ-025
Type: bug | Priority: critical | Status: done
Not playback, and adopted into this release by the owner. The first analysis run on the real
library aborts with `ProgramLimitExceeded` on `ix_file_evidence_value`: a btree over `value`, an
unbounded `Text`, with a Chromaprint vector of about 10,000 characters against a 2704-byte tuple
limit. It reproduces on any library with real-length tracks, and nothing in grouping uses the index
for fingerprints, which are compared by similarity per ADR-0021. Criteria are behavioural -
a run completes on oversized fingerprints, with a regression test proving the INSERT now succeeds
and the value round-trips unaltered - because the shape of the fix is principal-architect's
decision, to be recorded in `docs/adr/` before the migration is written. The stored fingerprint is
not to be shortened to fit. Two further obligations ride with it: the run must not exhaust memory
once unblocked - `_existing_evidence` loads whole evidence rows, fingerprint included, for the
whole library though nothing reads the value - and a synthetic fixture of at least 60 seconds,
owned by test-engineer, must exist so the defect cannot recur unseen. Full acceptance criteria in
`backlog.yml`.

## Decisions

- **The owner folded REQ-025 into 0.3.5 rather than giving it a release of its own.** A deliberate
  decision, the owner's call, made after the defect was verified against the code: duplicate
  analysis cannot complete a run on a real collection, and the owner chose not to ship 0.3.5 on top
  of that. It is WORK-027, the second item here that is not playback, and it is carried as a fix to
  shipped 0.3 code rather than as part of the audition theme.
- **The owner's 0.3.5 kickoff brief governs the scope of this release, not PRD §5.1 CAT-07
  alone.** CAT-07 is one P1 line — "browser preview of supported audio, served via authorised
  range requests; no streaming-service feature creep" — while the brief scopes a persistent
  player, a queue and a waveform. "No streaming-service feature creep" is read as excluding
  playlists, shuffle, repeat, crossfade, gapless and library-wide streaming, all of which REQ-004
  already excludes, rather than as excluding seeking or a waveform. The brief is the more recent
  and more specific statement of intent.
- **Direct original-file playback is the only media delivery path.** Server-side transcoding is
  not an acceptable workaround for a browser codec gap. A file the browser cannot decode reports
  that honestly, naming the codec, and playability is never inferred from the file extension.
- **Playback identity is the catalogue file ID throughout** — never title, artist or
  recording-group identity. This is what stops one playing file lighting up every copy of the
  same recording, and it is the reason WORK-003 carries an explicit test for it.
- **Waveform data is stored in PostgreSQL or application-managed storage only.** No sidecar and
  no cache file is created inside the music tree, per PRD §4 invariant 11 and the quarantine and
  exclusion rules in CAT-11.
- **The 0.3 acoustic fingerprints are not waveforms** and the two stores stay separate, with
  separate versions. They are not interchangeable and must not be treated as such.
- **Peak generation should reuse the separate-process pattern ADR-0016 established for FFmpeg**
  as confirmed in ADR-0023.
- **The waveform fallback is a requirement, not a degradation.** WORK-006 ships a working
  conventional seek bar for the pending and failed states, so playback never waits on an envelope.
- **The queue is client-side and session-scoped.** It survives SPA navigation and nothing else —
  not a page refresh, not a browser restart, not another device. No saved playlists and no
  database-backed queue.
- **The API, media and analysis workers keep read-only library access.** No executor, no write mount and no
  music-tree write is introduced by this release, and the existing Compose assertion that no
  service mounts the library writable must still pass.
- **REQ-003 is split by owner, not by feature** — WORK-005 backend, WORK-006 frontend — because
  the two have different acceptance criteria and can be verified independently.
- **0.3.5 is a deliberate intermediate release between 0.3 and 0.4, confirmed by the owner, and
  PRD §8 now carries its row** — "0.3.5 Audition", with the scope and gate above, sitting between
  0.3 Analysis and 0.4 Planning. PRD §5.1 CAT-07 is annotated `(0.3.5)` and records the reading
  this release rests on: feature creep means playlists, shuffle, repeat, crossfade, gapless and
  library-wide streaming, not seeking. The roadmap and the shipped versions now agree, so nothing
  downstream has to re-derive where this release came from.
- The eight items have their acceptance criteria in backlog.yml and verification here.

## Decisions needed

None for implementation. ADR-0023 selects PostgreSQL storage per revision
and a separate bounded media worker pool.

## Out of scope

- Side-by-side comparison of two files (REQ-006, deferred). WORK-005's envelope data and WORK-001's
  media endpoint are deliberately built to be reusable by it, but no comparison UI, no stacked
  waveform view and no A/B switching ships here.
- Any full-library waveform precompute. Envelopes are generated only for tracks actually
  requested, and the player must be fully usable while one is pending.
- Playback state surviving anything other than SPA navigation. A page refresh, a browser restart,
  a second device or a different account all start from nothing, queue included.

## Required agents

- **devops-engineer** — WORK-024, which owns the `Makefile` half of the fix. Goes first, before
  any other agent is briefed, since everything after it is verified by the command it repairs.
- **backend-developer** — WORK-001, the media endpoint and its range, path-resolution and
  revalidation behaviour; WORK-005, peak generation, caching, invalidation and its migration;
  WORK-027, the evidence-index fix and its migration, built to the architect's ADR.
- **frontend-developer** — WORK-002 the shell-level player, WORK-003 the row controls, WORK-004
  the queue, WORK-006 the waveform rendering and seeking.
- **test-engineer** — every item. WORK-024's `backend/tests/conftest.py` guard, which is the half
  of that fix outside the Makefile, plus the wrong-URL-must-still-fail regression test. The
  range-parsing, path-escape and auth failure paths on WORK-001; the navigation-continuity
  assertion on WORK-002; the distinct-physical-copy identity test on WORK-003; the unplayable-item
  skip on WORK-004; the invalidation, concurrency and timeout paths on WORK-005; the pending and
  failed fallbacks on WORK-006; the oversized-fingerprint regression on WORK-027, plus the full-length synthetic fixture
  under `fixtures/` it depends on. Also owns `fixtures/`, which needs synthetic audio with known
  leading and trailing silence for WORK-005, and `docs/TEST_DEBT.md`, whose P1 entry for the skip
  guard WORK-024 clears.
- **principal-architect** — required before WORK-027 is implemented: the shape of the fix is its
  decision, and so is whether `truncated: true` in the stored evidence means any value is damaged.
  Already consulted and deciding in `docs/adr/` in parallel with this scope being written.
  Also required before WORK-005 starts. Two `consult_before` triggers fire:
  a data-model change for envelope storage, and the decoding approach where a new dependency would
  otherwise be introduced. Also worth a look at WORK-001 as a new cross-cutting pattern, since it
  is the first streaming response in the codebase.

## Verification bar

`<testing.policy_document>` is `CONTRIBUTING.md`, and its Definition of done applies to every item
below in full: `make verify` passes and was actually run, tests cover the new behaviour including
its failure paths, migrations round-trip `upgrade head` / `downgrade base` / `upgrade head` with no
model drift, documentation and `.env.example` match the code, `CHANGELOG.md` carries the release
entry, this verification bar records what was actually verified, and no secrets, credentials or
real music are committed. Per item, additionally:

- **WORK-024** — `make verify` is run in **both** states and the result of each recorded here:
  with no test database running it completes with integration tests skipped and an explanatory
  message, and with one running those same tests execute. A deliberately wrong but present
  database URL fails rather than skips, with its own test. `make verify-backend` and a direct
  pytest invocation agree on their collected skip sets. CI, where a database is always present,
  is proved not to be silently skipping. The reachability probe carries a short explicit timeout.
  This item is verified before the other six are briefed, since it is what makes their own
  verification meaningful.

  **Verified — measured by the release coordinator, not only reported by the implementer.**
  All runs below were executed, and the final full run used a private PostgreSQL container on
  port 55440 with no other process touching it, because the shared development database does
  not tolerate concurrent runs (see the deferred items).

  - `make verify` with no test database: **exit 0, 565 passed, 286 skipped, 0 errors.** The
    recorded baseline was 546 passed and 280 errors, so the 280 errors are gone and the gate
    now means something when run on a machine without `make dev-db`.
  - `make verify` with a test database: **exit 0, 851 passed, 0 skipped** — the same
    integration tests execute rather than skip.
  - Skip sets from `make test` and a direct `pytest` with the variable unset: **284 lines
    each, byte-identical** (`diff` empty). Compared manually; there is no automated test for
    the comparison, and the criterion asked for the comparison rather than for a test of it.
  - Wrong-but-present URL: the four `TestWrongButPresentDatabase` tests pass, failing rather
    than skipping, with the password masked in the message (`trackledger:***@…`).
  - `TRACKLEDGER_REQUIRE_TEST_DATABASE=1` with the database down: **18 errors, not skips**,
    which is the mechanism the CI gate relies on.
  - Probe suite with the database down: 21 passed, 4 skipped (the integration-marked ones).
  - Final full tree, every agent's work in place, isolated database: **exit 0, 852 passed, 0
    skipped; frontend 2 files, 9 tests passed; both Compose files valid.**

  **Not verified, and it cannot be locally:** none of the CI behaviour has run on GitHub
  Actions. `$RUNNER_TEMP` expansion, the heredoc inside the workflow's `run:` block and
  `uv run python -` finding its interpreter are reasoned, not executed. The checker script
  itself was extracted and run against real pytest junit output in both directions — clean
  with a database up, exiting 1 and listing 18 skipped tests when pointed at a dead port. The
  first real CI run is the test of the step.
- **WORK-001** — A fixture-backed test for each of: 206 with correct Content-Range, 416 on an
  unsatisfiable range, 200 with no Range header, HEAD parity, and each malformed range class.
  Traversal, absolute path, symlink escape, excluded directory and quarantine subtree each
  rejected, each with its own test. Unauthenticated and expired-session requests start no stream.
  A changed-on-disk file does not stream. No filesystem path or credential appears in any error.
  A test asserts chunked transfer rather than whole-file buffering, and that a range request does
  not re-hash the file. The Compose read-only assertion still passes.
- **WORK-002** — A test asserts the audio element is not remounted across navigation between
  Catalogue, Duplicates, Jobs and file detail, and across a filter and a page change. Sign-out and
  authentication loss each clear all playback state including the queue. An undecodable codec
  produces an explicit error rather than silence.
- **WORK-003** — A test with two catalogue rows for the same recording asserts only the playing
  physical file is marked. A test asserts activating a control neither navigates nor changes
  selection. Non-playable classifications offer no control. Keyboard operable with accessible
  labels.
- **WORK-004** — Tests for advance-on-end, stop-on-empty, the visible skip of an unplayable item,
  termination rather than looping on an all-unplayable queue, and the bounded-history semantics
  including what previous does partway through a track.
- **WORK-005** — A fixture with known leading and trailing silence proves the envelope covers the
  real duration and preserves relative timing. Tests prove: a repeat request performs no second
  decode; two distinct files sharing artist, title and duration get different envelopes; a changed
  audio input and a bumped algorithm version each invalidate; concurrent requests for one revision
  generate once; a decode timeout and a malformed stream record a failure without hanging the
  worker; no database transaction is held during decoding; and source bytes are unchanged with the
  mount still read-only. Migration round-trip is **mandatory** here, since this item changes the
  schema.
- **WORK-006** — Tests for click-to-seek, drag-to-seek, the pending-envelope fallback and the
  generation-failure fallback. A test asserts no interval timer drives the display. No synthesised
  shape is ever rendered in place of real envelope data.
- **WORK-027** — A regression test against a real PostgreSQL inserts fingerprint evidence of at
  least 10,000 characters, asserts the INSERT succeeds and the value reads back byte-identical, and
  is recorded as having failed on the pre-fix schema. A second test drives a full analysis run on a
  fixture track long enough to produce an oversized fingerprint and asserts it completes. A
  fingerprint comparison gives the same score as before, and the existing grouping tests pass
  unmodified. The stored value is not shortened. The 60-second-plus synthetic fixture exists with provenance
  recorded. A test shows the current-ness check does not load the fingerprint value column, and the
  loader's docstring no longer says the value is needed. A failure path is tested, and a run that fails on
  a database rejection says so rather than reporting a bare "Analysis failed". Migration round-trip
  is **mandatory** and must be run with a database up, against one already holding `file_evidence`
  rows. The ADR exists before the migration does. A completed run on the owner's real library is
  the deploy-step confirmation, performed by the owner on the NAS, not by an agent.

## Blockers

No known implementation blocker. For this release the owner's instructions
override the merge and publication defaults in project.yml. Open a PR only
on request. The owner merges. After that, wait for a separate instruction
to create and push v0.3.5. The owner deploys and performs all NAS acceptance.

## Deferred items for PM

### `_stream_digest` reads subprocess stderr only after stdout EOF — a latent deadlock
Found by principal-architect during the WORK-005 consultation, in
`backend/trackledger/analysis/decoded.py`. The function reads the FFmpeg subprocess's stderr
only once stdout has reached EOF, so a decoder that fills the 64 KB stderr pipe before the
caller finishes draining stdout deadlocks. It has never bitten because `-v error` keeps stderr
tiny, and it is not a 0.3.5 blocker — but it is a real fault in shipped 0.3 code, reachable the
moment a decoder becomes chattier or a future caller drops `-v error`.

Not fixed in this release, deliberately: `decoded.py` is 0.3 analysis code, the failure is
latent rather than live, and fixing it properly means extracting a shared bounded-streaming
runner rather than patching one function. WORK-005's peak generator is specified in ADR-0023
to write stderr to a temporary file so it does not inherit the pattern, which closes the risk
for the new code without touching the old.

The architect's view, which I think is right, is that two helpers in `decoded.py` are worth
extracting once both generators exist: `_stream_digest` generalised into a bounded streaming
subprocess runner, and `_probe_stream`, which the peak generator needs for native sample rate
and channel count exactly as decoded comparison does. That is a refactor with a real
correctness payload rather than tidying, and it wants its own work item after 0.3.5 ships,
when there are two callers to extract from instead of one plus a plan.

My read: specified work, so it can go straight to `backlog.yml` with `source_release` set —
type `refactor`, and the deadlock makes it higher than cosmetic. No decision is needed from
the owner.

### A decode-throughput measurement is owed at 0.3.5 NAS acceptance
Recorded as a follow-up inside ADR-0023 rather than left implicit. The min/max reduction cost
was measured on development hardware (CPython 3.13.1, 24–27M samples/s), which leaves
comfortable headroom inside the 300-second default decode timeout — but the NAS is slower and
the figure that matters is the one measured there, for a typical track and for the longest file
in the collection.

This is not a code change and not a blocker. The honest failure mode is already designed for: a
file that exceeds the timeout records a `decode_timeout` and WORK-006 renders its conventional
seek-bar fallback, so a slow NAS produces a player without a waveform rather than a broken
player. `TRACKLEDGER_PEAKS_DECODE_TIMEOUT_SECONDS` is the lever if the default proves wrong.

My read: a note for the durable record plus a line in this release's verification bar, not a
request and not a backlog item. It belongs with the deploy-step verification the owner performs
on the NAS, and §13 of `TECHNICAL_ARCHITECTURE.md` now lists it as open.

### Integration tests share one development database and cannot be run concurrently
Found the hard way during this release, by me, and the immediate cause was my own coordination
error rather than a defect anyone introduced: I briefed several agents in parallel and each ran
`make verify` against the single `trackledger-dev-db` container. The runs raced on shared schema
and produced 58 failures and 54 errors that had nothing to do with any of the changes under test
— `UniqueViolation on pg_type_typname_nsp_index ... alembic_version` while two `make verify`
runs and a separate pytest invocation were live at once.

The underlying fact is a real harness limitation and outlives my mistake. `backend/tests`
resets the public schema to get a clean database (`_reset_schema` in `conftest.py`), so two
concurrent runs will always corrupt each other. Nothing warns about it and nothing prevents it,
and the failure presents as a scatter of unrelated integration errors rather than as a lock
conflict — which is the expensive part, because the natural reading is that the change under
test broke something.

This matters beyond parallel agents. Two developers on one machine, a developer running the
suite while an editor's test runner does the same, or `/work-crunch` driving sessions
concurrently would all hit it.

Worth considering rather than prescribing: a per-run schema or database name, an advisory lock
that makes the second run wait rather than interleave, or simply a loud explanatory failure
when another run is detected. The last is the cheapest and would have saved the hour this cost.

Related to WORK-024 in subject but not in scope — that item made `make verify` meaningful when
run once, and this is about running it twice at the same time. WORK-024's criteria say nothing
about concurrency and it should not be stretched to cover this.

My read: specified work once someone picks the approach, but the approach is a genuine choice,
so this is a decision for the owner before it becomes a backlog item. Not a blocker for 0.3.5 —
the mitigation for the rest of this release is simply that I serialise verification runs.

### The probe's default database URL is pinned to the Makefile only by two comments
`DEFAULT_TEST_DATABASE_URL` in `backend/tests/database_probe.py` duplicates the URL the
Makefile composes from `DEV_DB_USER`, `DEV_DB_PASSWORD`, `DEV_DB_PORT` and `DEV_DB_NAME`. The
duplication is deliberate and I accepted it during WORK-024: without the fallback, `make`
(which always exports the variable) and a direct `pytest` would disagree on what to probe
whenever a database is up, and the criterion requiring their skip sets to match would fail.
Neither side can reasonably compute the other — Make shelling out to `uv` on every invocation
is worse than the duplication.

Both sides now carry a comment saying so. What neither carries is enforcement, and
test-engineer proposed the obvious closure: a test asserting the constant equals the URL the
Makefile composes, which would turn a convention into a check. It could not add it, because
reading the Makefile is outside its paths, and I declined to widen the item for it.

I declined deliberately rather than from lack of time, and the reasoning is worth recording
because it cuts the other way from a decision I made an hour earlier. I *did* ask for the
equivalent pin on the CI gate's wording, because that gate fails silently — a reworded
message leaves CI green while catching nothing, which is the worst shape a failure can take.
This hazard is visibly different: if the constant drifts from the Makefile, integration tests
skip, and a skip count is printed in every run. It is cheap to notice and cheap to fix. The
CI pin bought protection against silence; this one would buy protection against something
already loud.

There is a second thing the comments do not record, raised by test-engineer and in my view the
more substantive half: falling back to the `make dev-db` database when the variable is unset
is a *project-level behaviour change*, because a direct `pytest` run now resets the public
schema of whatever is listening on port 55432 instead of skipping. That is defensible — the
port is non-standard precisely to avoid collisions, and the credentials must also match — but
it is currently recorded only in a module docstring. A short paragraph in the project's
testing notes would be the right home; a standalone ADR would be too much for it, and
test-engineer and I agreed on that.

My read: specified work, small, and it can go straight to `backlog.yml` with `source_release`
set — type `chore` or `maintenance`, low priority. The behaviour-change note is the part worth
doing first.

## Verification bar — WORK-027, verified

Measured by the release coordinator on a private PostgreSQL container with no other process
touching it, not taken from the implementers' reports.

- **Full tree:** `make verify` **exit 0, 872 passed, 0 skipped** (852 before this item, plus 20
  new); frontend 2 files / 9 tests passed; both Compose files valid.
- **The 20 new tests** in `backend/tests/test_long_fingerprint.py` pass against real
  PostgreSQL. Nothing is mocked, patched, or relaxed in test configuration.
- **Migration round-trip — mandatory for this item, exit codes captured:** `upgrade head` 0,
  `downgrade base` 0, `upgrade head` 0. `alembic check` reports "No new upgrade operations
  detected", so the model and the migration agree. `0005` is the single head; WORK-005's
  migration chains from it.
- **Criterion 3, the test seen failing first:** on revision `0004`, 5 failed and 2 passed,
  every failure a `ProgramLimitExceeded` naming `ix_file_evidence_value`; at `0005`, 7 passed.
  `TestTheOldSchemaStillRejects` makes this permanent by migrating to `0004` on every run
  rather than resting on a one-time observation.
- **The index mechanism, proved independently by the coordinator** against PostgreSQL on a
  realistic 464-sub-fingerprint value of 5,103 characters, because the migration's docstring
  asserted it and nothing had tested it: the old unrestricted index fails to build —
  `index row size 5160 exceeds btree version 4 maximum 2704`, REQ-025's exact error reproduced
  from first principles — while the restricted index builds on the identical row. The `CHECK`
  rejects a 400-character `payload` value by name and still accepts a 20,000-character
  `fingerprint`. So the downgrade genuinely cannot succeed where fingerprint evidence exists,
  and the runbook remedy in the docstring is the real one.
- **Criterion 6, index support retained:** `EXPLAIN` with `enable_seqscan` off confirms the
  planner uses `ix_file_evidence_value` for `mechanism='payload'` and `'decoded'`. The index
  definition no longer mentions fingerprint, and the existing grouping tests pass unmodified.
- **Criterion 5, comparison unchanged:** the stored edge score for the re-encode pair equals
  both the in-memory `compare()` score and a pinned golden of 0.9764278017241379. The
  unrelated pair stays below the 0.70 candidate floor at 0.6523.
- **The fixture:** three 60-second synthetic mono MP3s, 464 sub-fingerprints each, about 5,080
  serialized characters against the 2,704-byte ceiling, 457 of 464 values distinct. All are
  inside CI's 256 KiB fixture ceiling at 240,763 bytes worst case, and both that guard and
  `test_payload` scan `fixtures/` recursively, so they are covered rather than exempt. They
  sit in `fixtures/long-audio/`, so whole-library file counts are unchanged.

**Not verified, and the release should not pretend otherwise.** No analysis run against a real
library — that needs the NAS and is the owner's step. Memory use is reasoned from the removed
query rather than measured, so the claim is that the largest identified cost is gone, not that
the 45,000-file run now fits. The downgrade on a populated database is proved at the mechanism
level above but not driven through Alembic. `docs/TEST_DEBT.md` carries these and three more.

**The severity, for the record.** Measured at 7.37 sub-fingerprints per second and 10 bytes
serialized, the index overflowed at roughly 35 seconds of audio, and the default 120-second
analysis window produces about 9,479 bytes against a 2,704-byte ceiling. Fingerprint evidence
has therefore never been stored for a normal-length track in any shipped release, CI included.
What hid it was the fixture set: short synthetic tones, one of which fpcalc rejects as an empty
fingerprint outright.

## Verification bar — WORK-001, verified

Measured by the release coordinator on a private PostgreSQL container with nothing else
touching it.

- **Full tree:** `make verify` **exit 0, 966 passed, 1 skipped**; frontend 9 passed; both
  Compose files valid.
- **94 tests** in `backend/tests/test_media_streaming.py` against a real application and a
  real database. Criteria 1–10 are covered there; criterion 11's read-only mount assertion is
  covered by `test_compose_safety.py`, which passes unmodified.
- **Criterion 9, chunked transfer — proved, not asserted.** `TestClient` reassembles the body
  and cannot distinguish a stream from a buffer, so the tests drive the ASGI app directly and
  inspect each `http.response.body` message, discarding bytes so the harness cannot become the
  buffer. An 8 MiB file arrives in ≥128 messages of ≤64 KiB summing to its size, for both a
  full GET and a range. The direct proof: when the first body message is sent, at most 128 KiB
  of the 8 MiB file has been read. `tracemalloc` peak stays under a quarter of the file, and
  four concurrent large ranges under half while serving twice the file in total. A separate
  test confirms no database connection is held while the body streams.
- **Criterion 10, no re-read or re-hash per range — proved with controls.** A read ledger hooks
  `io.open`, `builtins.open`, `os.open` and `os.read`. Two positive controls run first — a full
  GET registers ≥8 MiB, a deliberate whole-file hash exactly 8 MiB — because a ledger that
  cannot be shown to see what it reports absent proves nothing. Ranges at the start, middle,
  end, as a suffix and of one byte each read at most the range plus 4 KiB; twenty repeated
  seeks stay under 82 KiB; HEAD and a stale revision read nothing. Independently, a revision
  seeded with a SHA-256 that is not the file's real hash returns that recorded value as the
  ETag — a re-hash would have changed it.
- **Criterion 3, HEAD parity:** verified. FastAPI's `get()` yields `methods={'GET'}` where
  Starlette's own `Route` yields `{'GET','HEAD'}`, so the route declares both explicitly. The
  route table is not introspectable because included routers are wrapped, so the declaration is
  checked through the `Allow` header on a 405.
- **Criterion 5, path refusals:** traversal, absolute path, symlink escape, excluded directory
  and quarantine subtree each refused, each with its own test. A symlink escaping the library
  reports `path_escaped` rather than `symlink_refused`, because containment resolves links
  first; both are 403.
- **Criteria 6 and 8:** a file missing or changed on disk does not stream, and no response
  names a filesystem path or a credential — asserted explicitly rather than assumed.
  `Cache-Control: private, no-cache` with `Vary: Cookie` and `nosniff`; no token in any URL.
- **Starlette behaviour pinned** where it is not obvious: more than 100 ranges are ignored and
  return a plain 200 of the whole file rather than 400 or 416 — bounded, because the file is
  read once; a reversed range is 400; a zero-length suffix is 416; an absurd end clamps to 206;
  overlapping ranges merge into one 206.

**Not verified, and the release should not pretend otherwise.** Reads are counted at the Python
level, so a C extension bypassing those hooks would be invisible — nothing on this path does
that, but the limit is real. The descriptor-leak test counts `/proc/self/fd` and therefore
skips on macOS; it has never been observed running, and Linux CI is where it will first
execute. `O_NOFOLLOW` is asserted at the resolver and cannot be asserted at `FileResponse`'s
re-open, which goes through `io.open` — the same residual window ADR-0024 accepts, now recorded
there as the limit of what is testable rather than an oversight. And `O_NOFOLLOW` behaviour on
the owner's NAS filesystem remains open, as `TECHNICAL_ARCHITECTURE.md` §13 records.

## Local handoff verification — 2 December 2026

The as-is recovery commit is `87465bd`. WORK-002 through WORK-004 are
integrated in `da9764e`. WORK-005 is in `22caa96` and WORK-006 in `1e574ed`.

- **WORK-002 and WORK-003.** Mounted tests cover navigation, physical copy
  identity, activation without opening a row, authentication loss and dismissal.
  Local Chrome exercised catalogue, file detail and duplicate controls, Jobs
  navigation, volume, mute and sign-out. At 320, 390, 768 and 1440 pixels
  the shell reserved the footer height and the player controls were unobscured.
- **WORK-004.** Tests cover idle append, repeated copies, queue edits, bounded
  history, advance and visible skips through exhaustion. Chrome exercised
  direct queue playback. Previous always returns to the preceding copy and
  puts the interrupted copy first in upcoming. History and skip notices each
  retain up to 50 entries.
- **WORK-005.** Seven PostgreSQL tests exercised concurrent requests, exact
  stereo extrema and silence, equal tags with different audio, cache reuse,
  version and revision changes, obsolete row cleanup, cancellation and explicit
  retry, a timeout, malformed input, duration limits and unavailable files.
  The test checks that no connection remains checked out at decode checkpoints.
- **WORK-006.** Mounted tests cover pointer and keyboard seeking with ready,
  pending and unavailable data. Malformed or unrecognised envelopes fall back
  to the seek bar. Chrome exercised dragging across the real media duration.
  MP3, FLAC and AAC played. Chrome reported ALAC as unsupported. All four
  generated waveforms.

Final `make verify DEV_DB_PORT=55935` exited 0 with isolated PostgreSQL 16.
Backend checks passed with 973 tests and one platform skip. All 83 frontend
tests passed, along with lint, type checks, the production build and both
Compose validations. Alembic upgraded to 0006, downgraded to base and
upgraded again. The model drift check passed. No integration tests skipped
for lack of a database.

Local development and production Compose smoke runs passed with fresh fixture
databases and locally built images. The production run used the release-test
override and local image names. It verified worker heartbeats, duplicate
analysis, an authenticated range response, a decoded waveform and unchanged
fixture bytes. Reusing a database from an earlier smoke run hit an existing
review decision. Use fresh storage for the full smoke gate.

The Linux API process held 17 descriptors before and 18 after 50 ten-byte
range requests, within the skipped macOS test's tolerance of three. This was
a separate container check. Chrome checks were local and outside CI. The
release workflow YAML and notes script syntax were checked locally.

## Acceptance recheck — 2 December 2026

This follow-up covers the 97 criteria across the eight selected items in
backlog.yml, PRD CAT-07 and the Audition milestone, the architecture decisions
and the definition of done. The earlier verification entries record the
results at those commits.

| Item | Local evidence and findings |
| --- | --- |
| WORK-001 | Range, MIME, identity, containment, refusal, authentication, resource use and read-only checks in test_media_streaming.py and test_compose_safety.py. The descriptor test now counts live descriptors on macOS too. ADR-0024's external-writer race remains. |
| WORK-002 | Chrome and mounted tests cover shell continuity, layout, errors and session loss. In a disposable copy, remounting the provider on page changes made the actual navigation test fail at Catalogue. Added mounted volume and mute checks. |
| WORK-003 | Added missing candidate-pair controls using current revision and catalogue eligibility. Tests exercise real same-title catalogue rows, no drawer opening, no review decision and a stale pair side. |
| WORK-004 | Mounted Previous at 37 seconds and Next verify the interrupted copy returns through the queue. Reducer and player tests cover editing, repeated copies, history, skips and exhaustion. |
| WORK-005 | Status polling now preserves cancellation. Added tests for running cancellation and recovery after an expired lease. Nine peak tests cover these and the generation, caching and refusal cases above. |
| WORK-006 | Tests cover current-file-only polling, real extrema, pending and unavailable fallbacks, media-driven position, dragging and keyboard seeking. |
| WORK-024 | With an unused loopback port, make verify and direct pytest each passed 572 backend tests and skipped the same 405 cases. Compared the class and case names from both JUnit reports. The required-database run and wrong-credential checks exercise the failure policy. |
| WORK-027 | PostgreSQL tests reproduce rejection on 0004 and verify complete fingerprints, comparison, grouping, currentness and full synthetic analysis at head. Rollback after recording oversized values requires the pre-upgrade backup. |

With isolated PostgreSQL 16, `TRACKLEDGER_REQUIRE_TEST_DATABASE=1 make verify
DEV_DB_PORT=55935` exited 0. All 977 backend and 87 frontend tests passed
with zero skips. The run included migration round-trip and model drift checks,
lint, type checks, frontend build and both Compose validations.

Rebuilt local images passed the production Compose smoke gate with fresh
storage and an unchanged synthetic music tree. Chrome repeated the four-width
layout and navigation checks. A file-detail FLAC and a duplicate-group MP3
each played and sought to three different positions. Keyboard activation on
candidate cards queued one copy while idle and played another without posting
a decision.

### Owner acceptance after publication

Back up PostgreSQL and deploy the tagged stack through Portainer. Check health,
authenticated system status, all three pools and the read-only mount. Confirm
playback, seeking and file identity on the NAS, rerun real-library duplicate
analysis for WORK-027, and measure long-track waveform generation against
the 300-second default timeout. NAS filesystem behaviour and throughput remain
open until the owner performs these checks.
