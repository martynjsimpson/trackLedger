# Active Release

Version: 0.4.5
Branch: release/trackledger-0.4.5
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

Let the owner see what an organised library would look like, and close the Planning milestone. They choose or write a
folder and filename template, see examples as they type, and preview where every track would end up using the tags they
have approved, with clashes named. Nothing is renamed or moved. The release also proves that the whole plan can be made
and confirmed on a read-only library and survives a redeployment.

Sequencing: principal-architect settled the design first (ADR-0049 to 0052). WORK-013 and WORK-014 are built together.
WORK-012 is an audit and runs last, over the finished code.

## Selected work items

### WORK-013 — Deterministic folder and filename template engine with presets and collision detection
Source: REQ-008
Type: feature | Priority: high | Status: done
Full acceptance criteria in `backlog.yml`.

### WORK-014 — Template editor with live sample and full-library projected path preview
Source: REQ-008
Type: feature | Priority: high | Status: done
Planning and approving moves is split out as WORK-060. Full acceptance criteria in `backlog.yml`.

### WORK-012 — Audit that the whole plan is completable and durable on a read-only mount
Source: REQ-007
Type: audit | Priority: high | Status: done
Full acceptance criteria in `backlog.yml`.

## Decisions

- Planning and approving moves waits for WORK-060. Nothing can move before 0.7, and 0.5 will change the tags that
  paths come from, so moves approved now would mostly lapse (ADR-0052).
- Clashes are reported, never resolved by renaming (ADR-0050). A track with no title stays where it is.

## Decisions needed

None.

## Out of scope

- Proposing, approving or carrying out a move.

## Required agents

- **principal-architect** - design (done).
- **backend-developer** - WORK-013, WORK-014.
- **frontend-developer** - WORK-014.
- **test-engineer** - all three items; owns WORK-012.

## Verification bar

`CONTRIBUTING.md`'s Definition of done applies. Per item:

- **WORK-013** - the PRD's example path exactly; the same result from separate processes; one test per clash class.
- **WORK-014** - driven in a browser; the time for a 50,000-track preview recorded here.
- **WORK-012** - a real read-only mount and a real container restart and recreation, with source bytes compared.

### Measured (WORK-014)

50,001 synthetic tracks and 5,000 other files on an Apple M1 Pro, no table statistics: 7.8 to 8.6 s for a preview, 274 MB
peak, 33 MB stored; slowest statement 1.7 s; pages under 0.04 s, search 0.15 s. Nothing was measured on the NAS.

### Audit result (WORK-012)

- Going from read-only to read-write and back changes no approval, confirmed batch or template, and queues nothing.
- A batch resting on a changed revision is refused and says so.
- Two gaps, recorded below: confirming does not check that the library mount is still the same one, and it compares
  with the last scan rather than the disk.

## Blockers

None.

## Deferred items for PM

- (WORK-010) Confirming a batch does not check the library's mount identity, as analysis does. A swapped mount is not
  noticed until the next scan or analysis.
- (WORK-010) Confirming compares with the last scan. A file changed since then is not noticed; the 0.7 pre-flight must
  check the disk.
- A clash is found in one pass, so a track whose destination is held by a clashing file still reads "would change".
  WORK-060 must handle it.
