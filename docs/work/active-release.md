# Active Release

Version: 0.4.1
Branch: release/trackledger-0.4.1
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

Let the owner act on a plan. 0.4.0 produces proposals nobody can see or answer; this release gives them a
screen, individual and bulk approval or rejection against an exact, frozen preview, and revocation. It also
corrects two untruths a reviewer would otherwise meet there, and stops an owner's earlier answers being lost.
Nothing is written to the music library, and approving starts nothing.

Sequencing: principal-architect settles how decisions and frozen selections are stored, then the backend,
then the interface. WORK-052 is independent.

## Selected work items

### WORK-008 — Proposal review with bulk approve and reject against an exact selection preview
Source: REQ-007
Type: feature | Priority: high | Status: done
The review workspace, backend and interface. Full acceptance criteria in `backlog.yml`.

### WORK-051 — Stop reporting a conflict, or a reason, that is not true of a proposal
Source: v0.4.0 (release finding, no request)
Type: bug | Priority: high | Status: done
False `competing_values` conflicts on release tags, and a wrong reason on some quarantines. Full acceptance
criteria in `backlog.yml`.

### WORK-052 — Keep the owner's answers to inheritance suggestions when a group is recomputed
Source: v0.4.0 (release finding, no request)
Type: bug | Priority: high | Status: done
Reproduce first. Full acceptance criteria in `backlog.yml`.

## Decisions

- Approval is recorded separately from the proposal, and a revocation is a record rather than a deletion.
- Approving a proposal that conflicts with another approved one is not silently resolved. Conflicts block a
  batch later (PLAN-04); this release must show them at the moment of approval.
- No storage-savings figure appears anywhere (PLAN-02).

## Decisions needed

- How decisions and frozen previews are persisted, and what revalidation at approval checks -
  principal-architect, before the migration is written.

## Out of scope

- Approvals do not yet change any projection, and are not yet invalidated by later evidence beyond what a new
  simulation already replaces. That is WORK-009.
- An approved proposal cannot be assembled into a batch or executed.

## Required agents

- **principal-architect** - decision and preview storage, and the release-merge question in WORK-051.
- **backend-developer** - schema, API, evaluator corrections, inheritance fix.
- **frontend-developer** - the proposals workspace.
- **test-engineer** - backend and frontend tests.

## Verification bar

`CONTRIBUTING.md`'s Definition of done applies. Per item:

- **WORK-008** - the frozen scope is proved by changing evidence between preview and confirmation; the count is
  exact; revocation keeps history; source bytes unchanged. The workspace is driven in a browser.
- **WORK-051** - pure evaluator tests for both release cases and the reason.
- **WORK-052** - a test that fails against the unfixed code.

## Blockers

None.

## Deferred items for PM

- **A decline is remembered for a copy, not for a value.** If the owner declines "House" from one copy and a different
  copy, or a new version of the same one, later offers "House", they are asked again and the rules may propose it.
  Whether a decline should follow the value is a product decision, so this is a question for the owner.
- **An accepted answer can go unused without being counted.** `_count_unused_acceptances` in
  `backend/trackledger/planning/evaluate.py` skips one whose target revision is in no settlement set, though its
  docstring says unused acceptances are reported. Nothing wrong is proposed. Small, specified work.
- **The CI security job is red on every branch, for a flaw with no fix released yet.** pip-audit reports
  CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9) in Pillow 13.0.0, the newest version. It needs an ImageMath divide or modulo
  by -1; TrackLedger uses Pillow only in `backend/trackledger/catalogue/artwork.py`, to open and thumbnail, and never
  ImageMath. The job gates publishing, so the owner must choose: wait for a fixed Pillow, or accept this one ID with
  `--ignore-vuln GHSA-rr9w-vmjp-9cg9` in `.github/workflows/ci.yml` and a reason. Not changed by the crunch, because
  loosening a security gate is the owner's decision.
- **The interface bundle is 705 kB, over the 700 kB warning limit in `frontend/vite.config.ts`.** The build passes. Later
  screens will add more. Loading pages on demand is the likely answer and is a new pattern, so principal-architect
  should agree it.
- **Planning queries turn off one kind of join** (`SET LOCAL enable_nestloop = off`, `favour_hash_joins`), because stale
  statistics after a bulk write made a query take over 40 seconds at 12,000 proposals. It works and is local to the
  transaction, but it is a new pattern with no decision record. For principal-architect.
