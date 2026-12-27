# Active Release

Version: 0.4.0
Branch: release/trackledger-0.4.0
Status: ready-for-release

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
  Added during a release when something out of scope surfaces. /work-plan triages each
  entry — a decision becomes a request, specified work goes straight to backlog.yml with
  source_release set, and a note-only finding goes to the durable record — then removes
  the block. Write each entry with enough detail to act on without this session.
-->

## Release goal

Open the 0.4 Planning milestone by turning duplicate and metadata evidence into a reviewable
plan: versioned policy rules, simulated against real catalogue data, producing persistent
proposals that carry their own reasons, evidence and dependencies, and that do not multiply when
the same policy is run again. This is the first thing in the PRD's next milestone and the one
piece everything else in it stands on - PLAN-01, PLAN-02 and PLAN-03, all P0. Nothing is written
to the music library and no observed record is mutated; a projection is derived from actions, and
that constraint is the point rather than a side condition.

WORK-007 is one of only two items in 0.4 with no dependencies, and it is the one five other items
need: proposal review, downstream projected state, frozen batch review, guided cleanup and the
read-only audit all wait on proposals existing. It carries eleven acceptance criteria, a new
persisted data model and a migration, which is a delivery cycle on its own; pairing it with the
review workspace would double that and add a user interface, and a release that overruns is the
one way to not move the product forward.

Alongside it, two small defects where the interface silently withholds something it holds. The
catalogue table has no scroll container, so at 390 pixels its state badge column cannot be
reached at all; the Overview's unreadable-directory list stops at five and does not say there are
more. Both are frontend-developer's, both were found by 0.3.11, and they are here for a specific
reason rather than to pad the release: WORK-007 occupies principal-architect, backend-developer
and test-engineer and needs one line from devops-engineer, which leaves frontend-developer with
nothing to do. These two fill that and touch no file the planning work touches, so they add no
contention and cannot delay it.

Sequencing. The two strands do not interact and can run in parallel from the first day. Within
the planning strand the one ordering that matters is that principal-architect settles the data
model before any implementer starts, because a schema change is a consult trigger and WORK-007 is
mostly schema. WORK-042 and WORK-048 are independent of each other and of everything else here.

## Selected work items

### WORK-007 — Versioned policy rules and idempotent proposal simulation
Source: REQ-007
Type: feature | Priority: high | Status: done
Define versioned rule sets for duplicate eligibility, keeper ranking, metadata preference and
path naming, persist them with their versions, and simulate them against real catalogue data to
produce persistent proposals. Each proposal records the rule-set version it was produced under,
its reasons, its evidence class or score, its dependencies on other proposals and its status.
Rerunning the same policy version against unchanged evidence must add nothing - that idempotency
is a criterion with a named test, not an aspiration. Conflicts between proposals are surfaced
with the competing proposals named rather than resolved by ordering. Observed catalogue records
and evidence are unchanged by a run, asserted by comparing them before and after. Confidence is
medium and the reason is the data model rather than the behaviour. Full acceptance criteria -
eleven of them - in `backlog.yml`.

### WORK-042 — Make the catalogue table and the candidate pair card usable at 390 pixels
Source: v0.3.11 (release finding, no request)
Type: bug | Priority: medium | Status: done
Two narrow-viewport defects that share a cause: a container that was never given anywhere to
scroll. The catalogue files table sits in a Card with the table directly inside and no
`Table.ScrollContainer`; measured at 390 pixels it is 584 pixels wide inside a Card of client
width 348, which clips with `overflow: hidden` and no way to scroll, so every column past "Time"
- the state badge column included - cannot be reached. The jobs table already has a scroll
container, which is what makes the absence here an oversight rather than a choice. Separately the
candidate pair card clips the "Choose a keeper" button to "Choose a keepe". The fix is the
containers, not the badges: the badges are intact and do not overflow their own boxes. Note the
reason this was invisible - 0.3.10 recorded "0 of 52 clipped" at this width and that figure was
correct by its own test, which compared each badge against its own box and so could not see one
clipped by a non-scrolling ancestor. Full acceptance criteria in `backlog.yml`.

### WORK-048 — Tell the reader how many unreadable directories the Overview is not showing
Source: v0.3.11 (release finding, no request)
Type: bug | Priority: low | Status: done
The Overview truncates its unreadable-directory list to five and says nothing about the rest, so
a reader with six cannot tell there are others - which matters because an unreadable directory is
the reason coverage was incomplete. The truncation is reasonable; the silence is not. Established
before proposing rather than left as a question in the item: the cap is purely client-side, at
`frontend/src/pages/OverviewPage.tsx:433`, and the backend stores and returns the full list
uncapped, so `inaccessible_paths.length` is the true total and no backend change is needed. That
settles the conditional in the item's second criterion. Full acceptance criteria in `backlog.yml`.

## Decisions

- **This release ships one item, and it ships no user interface.** Proposals will be reachable
  through the API and the test suite and nowhere else. That is accepted rather than overlooked:
  the alternative is adding the review workspace, which is a second delivery cycle, and the owner's
  instruction is that each release carry a feature from the PRD - not that each release be
  demonstrable in the browser.
- **principal-architect is engaged before any implementer starts, not consulted during.** A
  data-model, schema or migration change is a `consult_before` trigger in `docs/work/project.yml`,
  and this item is substantially a new data model: versioned rule sets, proposals, proposal
  dependencies and proposal status. The decision is recorded in `docs/adr` before the migration is
  written.
- **The bounded-cost setting in criterion 8 must not become a second knob that nothing reads.**
  Criterion 8 requires simulation cost to be bounded and configurable with conservative defaults,
  which means a new setting. `TRACKLEDGER_ANALYSIS_CONCURRENCY` already exists in
  `backend/trackledger/config.py`, is documented in `.env.example`, and is read by nothing - that
  is REQ-044, raised this session. Whoever implements criterion 8 reads that request first and
  either reuses the existing setting or adds a new one that is actually consulted. Adding a second
  dead knob beside the first is the one outcome this release must not produce.
- **No storage-savings figure is computed or displayed, anywhere.** PRD PLAN-02 says so in terms:
  storage savings projections are not required and library quality and organisation are the goal.
  Criterion 7 makes it a negative criterion to be verified rather than an omission to be assumed.
- **The two debt items were chosen by which agent is idle, not by priority order.** The owner
  asked for one or two smaller debt items for an agent the release was not already using, and
  frontend-developer was the only one. That selects WORK-042 and WORK-048 and rules out the rest
  of the 0.3.11 findings, which belong to backend-developer, test-engineer, devops-engineer or
  principal-architect - all of whom this release already occupies, three of them on the critical
  path. Priority was the tie-breaker within that set, not the filter.
- **WORK-043 is deliberately not in this release, and that leaves a known inconsistency.**
  ADR-0028 asserts the catalogue table "already scrolls horizontally there" at 390 pixels and
  reasons from that premise. WORK-042 makes the assertion true going forward while leaving the
  record wrong about what was true when it was written, and correcting that is WORK-043, which
  depends on WORK-042 and is principal-architect's. That agent is on this release's critical path
  settling the proposal data model, and a docs correction is the wrong thing to put beside it.
  Recorded here so the gap is deliberate: after this release ADR-0028 reads as though its premise
  had always held, and WORK-043 is `ready` to fix that next cycle.
- **WORK-042 fixes containers, not badges, and adds no test asserting a scroll container exists.**
  Its own criteria say both. The test that earns its place is the one asserting a badge clipped by
  a non-scrolling ancestor is detected, because that is the blind spot 0.3.10 shipped; a test that
  `Table.ScrollContainer` is in the tree asserts the code is shaped the way it is shaped, which
  CONTRIBUTING.md's "What earns a test" excludes.
- **Simulation holds no database transaction across filesystem or audio work.** Criterion 8 again,
  and it is informed by 0.3.11: that release fixed a concurrency defect in `acquire()` where a lost
  insert was recovered with `session.rollback()`, which discarded a caller's transaction. The same
  class of mistake is available here and is worth naming before it is made.

## Decisions needed

- **The persisted shape of rule sets, proposals, proposal dependencies and proposal status.**
  principal-architect's, and it must be settled and recorded in `docs/adr` before the migration is
  written. This is the item's medium confidence, and the only open question that blocks a start.
- **Whether criterion 8's bound reuses `TRACKLEDGER_ANALYSIS_CONCURRENCY` or adds a new setting.**
  Entangled with REQ-044, which asks the owner whether that dead setting should be implemented or
  removed. An answer to REQ-044 before implementation makes this free; without one, the implementer
  adds a new, genuinely-read setting and leaves the dead one alone for REQ-044 to resolve.
- **Nothing else is open.** No item here needs an unrun spike, and none of the three spikes that
  block other PRD features - WORK-017, WORK-018, WORK-019 - bears on this one.

## Out of scope

- Proposals are generated and persisted but cannot be approved or rejected. There is no review
  surface in this release, so nothing can act on a proposal once it exists.
- Projected state is derived within a simulation but does not yet feed anything downstream.
  Enrichment, path previews and metadata analysis are unaffected by what a simulation produces.
- The narrow-viewport work covers the two containers named and is not a responsive-design pass.
  Other pages are measured at the four widths as evidence, not fixed.

## Required agents

Derived from the paths this item's acceptance criteria actually name, rather than from its
subject. 0.3.11 shipped a release whose required-agents list contradicted a selected item's own
criteria, and the criteria were right.

- **principal-architect** — the data model, settled and recorded in `docs/adr` before
  implementation. A schema change is a `consult_before` trigger. Engaged first, not alongside.
- **backend-developer** — the rule sets, the simulation, the proposal model and the Alembic
  migration. `backend/trackledger` and the migration tree, which is inside it.
- **test-engineer** — `backend/tests`, `frontend/tests` and `fixtures`. On WORK-007, criteria 3, 4,
  6, 9 and 11 all name tests and criterion 4 needs a fixture whose expected simulation output is
  documented. On WORK-042 and WORK-048, the clipped-by-ancestor detection test and the truncation
  boundary tests. Both test trees, so this agent spans both strands and is the one place they meet.
- **devops-engineer** — `.env.example` only, for criterion 8's configurable bound. Named because
  the criteria name it: `.env.example` is devops-engineer's in `docs/work/project.yml`, and
  CONTRIBUTING.md's definition of done requires it to match the code. A one-line change, and
  exactly the kind of cross-boundary criterion the 0.3.11 finding was about.
- **frontend-developer** — WORK-042 and WORK-048, and nothing in the planning strand. `frontend/src`
  only: the catalogue table's scroll container, the candidate pair card's button, and the Overview's
  truncation count. This agent was idle in the original proposal, which is why these two items are
  here. It also performs the manual measurement WORK-042 requires at 1440, 1024, 768 and 390 pixels.
  Note one thing it must not do: WORK-007's criterion 7 forbids a storage-savings figure being
  displayed anywhere, which extends to the frontend but is satisfied by adding nothing.

## Verification bar

`<testing.policy_document>` is `CONTRIBUTING.md`, and its Definition of done applies in full:
acceptance criteria met; `make verify` passes and was actually run; the new behaviour and its
failure paths covered by tests that meet **What earns a test** - the section added in 0.3.11, so
this is the first release held to it - with any test that no longer earns its place removed and
the removal reported; migrations reproducible by `upgrade head`, `downgrade base`, `upgrade head`
with no model drift; documentation and `.env.example` matching the code; `CHANGELOG.md` carrying
the release entry; this section recording executed results rather than impressions; no secrets,
credentials or real music committed; and no scope from a later release crept in.

Per item:

- **WORK-007** — Idempotency is proved by running the same policy version twice against unchanged
  fixture evidence and comparing proposal counts **and IDs**, with both runs' figures recorded
  here. Conflict detection is proved against a fixture built to conflict, with the competing
  proposals named in the output. Observed-state-unchanged is proved by comparing catalogue records
  and evidence before and after a run, not by inspection. The library mount is confirmed still
  read-only and source bytes unchanged, by reading `/proc/self/mountinfo` or asserting `EROFS`
  per CONTRIBUTING.md's safety rules - never by testing against a real library. The migration
  round-trip is run and its result recorded, and `alembic check` reports no model drift at the
  end. Criterion 4's fixture has accountable provenance per `TECHNICAL_ARCHITECTURE.md` §11 -
  generated by a committed script - and adds no real music. Criterion 7 is verified by searching
  the backend and the frontend for any storage-savings computation or string and recording that
  the search found none. The architect's data-model decision is confirmed present in `docs/adr`,
  and dated before the migration, rather than assumed.
- **WORK-042** — The manual check at 1440, 1024, 768 and 390 pixels is performed and its numbers
  recorded here, with the method stated alongside them so they are comparable with 0.3.10's and
  0.3.11's figures. The clipped-by-ancestor test is shown to be load-bearing the way 0.3.10's
  harness fix was: removing the scroll container must fail it. The chosen minimum width is recorded
  beside the measured natural width, so the number is accountable rather than copied from the jobs
  table. The "Choose a keeper" button is shown rendering its full label at 390, not asserted to.
- **WORK-048** — The count is shown to be the true total and not the length of the truncated list,
  demonstrated with more than five unreadable directories. The exactly-at-the-limit boundary is
  exercised, since five-of-five must not read as five-of-more. No backend change was needed and
  that is confirmed rather than assumed - `inaccessible_paths` is returned uncapped.

## Blockers

None. The one thing that can stall this release is named rather than discovered: the data model
must be decided and recorded before the migration is written, and that is the first task of the
release rather than a dependency outside it. No item depends on an unrun spike, and nothing here
waits on any of the nine unanswered questions in `requests.md`. REQ-044 would make one decision
free if answered first, but its absence blocks nothing.

The two strands share no file and no agent except test-engineer, who writes in both test trees and
is the only point either could delay the other. WORK-042 and WORK-048 depend on nothing, inside
this release or outside it.

## Deferred items for PM

- **An owner's accept or decline of an inheritance suggestion can be lost.** `inheritance._store` deletes a
  group's answered suggestions when a recomputation yields none. Found by principal-architect reading
  `backend/trackledger/analysis/inheritance.py` for WORK-007; read from the source, not reproduced. It matters
  more from 0.4 because simulation reads those answers. Looks like specified work (a bug).
- **A scan requested while another library operation runs is accepted rather than refused.** `start_scan`
  checks only for running scans, not the reservation, so the scan waits or fails at the worker instead of
  returning 409 as ADR-0019's other callers do. Looks like specified work, and shares a file with WORK-044.
- **Two more tables sit in a clipping Card with no scroll container** - the Artists and Albums browse table and
  the Settings tables. They fit at 390 pixels with the data measured in 0.4.0; a long unbroken value could be
  cut. Not measured with such a value. Note-only unless reproduced.
- **Thirteen documented settings have no effect in the deployed stack.** They are in `.env.example` but in neither
  Compose file's backend environment, so setting them in Portainer does nothing. All prefixed `TRACKLEDGER_`:
  `ANALYSIS_MAX_BLOCK_SIZE`, `ANALYSIS_MAX_CANDIDATES_PER_FILE`, `ANALYSIS_MAX_PAIRS_PER_RUN`,
  `ANALYSIS_SUBPROCESS_TIMEOUT_SECONDS`, `DECODED_COMPARISON_ENABLED`, `FFMPEG_PATH`, `FPCALC_PATH`,
  `FINGERPRINT_CANDIDATE_THRESHOLD`, `FINGERPRINT_DURATION_TOLERANCE`, `FINGERPRINT_LENGTH_SECONDS`,
  `FINGERPRINT_MATCH_THRESHOLD`, `FINGERPRINT_MIN_COVERAGE`, `TEXT_MATCH_THRESHOLD`. 0.4.0 fixed this for the keeper
  and batch-size settings it depends on. `ANALYSIS_CONCURRENCY` is REQ-044's and separate. Specified work:
  pass them through, and add a test that every documented setting reaches Compose.
- **Release tags from two donors that do not contradict each other are reported as a conflict.** When the kept copy
  lacks year and track number, one donor has only `year` and another only `track_number`, `_Metadata.release` in
  `backend/trackledger/planning/evaluate.py` emits two `release` proposals and they show as `competing_values`.
  Reproduced with the evaluator. Once proposals can be approved, this asks the owner to settle a disagreement that does
  not exist. The design is ambiguous here, so principal-architect should say whether they merge or merely stop
  conflicting. Specified work once that is settled.
- **A proposal can give the wrong reason.** `surviving_copy_not_recommendation` in `_quarantines` says the rules could
  not choose the best copy, but is also used when the owner's chosen keeper is not playable. The proposal is right and
  its explanation is not. Specified work, same file as the entry above.
