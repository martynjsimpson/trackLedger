# Active Release

Version: 0.4.2
Branch: release/trackledger-0.4.2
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

Make an approval mean something. Today it is a record nothing reads. After this release the library can be
viewed as it is, as approved, and as everything proposed would leave it; approved changes inform later
analysis; and an approval whose basis has changed stops counting, straight away rather than at the next
simulation. Alongside it, starting work twice by accident is refused, and documented settings take effect.

Sequencing: principal-architect settles projection and invalidation first. The other three items are independent.

## Selected work items

### WORK-009 — Approved projected state feeding downstream workflows, with invalidation and revalidation
Source: REQ-007
Type: feature | Priority: high | Status: done
Three viewable states, downstream use, and invalidation on revision, policy or evidence change. Full acceptance
criteria in `backlog.yml`.

### WORK-044 — A second Retry of a cancelled scan returns 200 and leaves two queued scans
Source: v0.3.11 (release finding, no request)
Type: bug | Priority: medium | Status: done
Full acceptance criteria in `backlog.yml`.

### WORK-053 — Refuse a scan at request time when another library operation is running
Source: v0.4.0 (release finding, no request)
Type: bug | Priority: medium | Status: done
Same files as WORK-044. Full acceptance criteria in `backlog.yml`.

### WORK-054 — Make every documented setting reach the containers
Source: v0.4.0 (release finding, no request)
Type: bug | Priority: medium | Status: done
Full acceptance criteria in `backlog.yml`.

## Decisions

- Projection is a pure read of approved actions. No projected value is ever stored over an observed one.
- Enrichment and the template engine do not exist yet. "Routine enrichment selection" is therefore the one
  function those features will call, tested directly; the same holds for the projected path preview, which uses
  the current path-naming rule. Neither is a stand-in feature in the interface.
- The three states are visible in the interface, since "separately viewable" is a criterion.

## Decisions needed

- How projection and invalidation are computed and bounded at 50,000 files - principal-architect, first.

## Out of scope

- Assembling or confirming an execution batch (WORK-010).
- Any path other than the file's current one: the naming templates are 0.5's.

## Required agents

- **principal-architect** - projection and invalidation.
- **backend-developer** - WORK-009, WORK-044, WORK-053.
- **frontend-developer** - the three views.
- **devops-engineer** - WORK-054.
- **test-engineer** - all four items.

## Verification bar

`CONTRIBUTING.md`'s Definition of done applies. Per item:

- **WORK-009** - one test per invalidation trigger; observed records compared before and after; an approved artist
  value shown to reach a projected path. The three views are driven in a browser.
- **WORK-044** - the strict expected-failure marker is gone, and sequential and racing retries are both tested.
- **WORK-053** - a refused scan queues nothing.
- **WORK-054** - the test fails when a pass-through is removed.

## Blockers

None.

## Deferred items for PM

- **The documented development paths do nothing.** `DEV_MUSIC_PATH`, `DEV_DB_DATA_PATH` and `DEV_ASSETS_PATH` are in
  `.env.example`, but `compose.dev.yaml` fixes those paths. Remove them rather than wire them up: a settable music path
  would let someone point development at a real library, which the file's header forbids. `DEV_DB_PORT` also disagrees
  between the two files (5432 and 55432). Same files and sitting as WORK-049.
- **Two settings cannot be set under Compose and are not documented:** `TRACKLEDGER_DB_POOL_SIZE` and
  `TRACKLEDGER_DB_CONNECT_TIMEOUT_SECONDS`. Decide whether to expose or leave them internal. Low value.
- **A scan row left `running` by a killed worker is never closed.** `OverviewPage` disables both scan buttons while the
  latest scan reads `running`, so the interface can stay stuck although the API now accepts a new scan. Likewise
  `queue.reap_expired_leases` handles only `running` jobs, so a worker killed mid-cancel leaves `cancel_requested` for
  ever on the Jobs page. Found by reading during WORK-044, not reproduced.
