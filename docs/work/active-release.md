# Active Release

Version: 0.5.7
Branch: release/trackledger-0.5.7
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

Make a "no" last. Once the owner declines a value for a track, no copy may offer that same value again, whatever changes around it. Also correct text that no longer matches the product.

## Selected work items

### WORK-076 — Saying no to a tag value covers every copy that offers it
Source: REQ-046
Type: feature | Priority: medium | Status: done
Full criteria in backlog.yml.

### WORK-080 — Correct statements that no longer match the product
Source: v0.5.6
Type: docs | Priority: medium | Status: done
Overview, API notes and README. Full criteria in backlog.yml.

### WORK-043 — Correct ADR-0028's false claim that the catalogue table already scrolls horizontally
Source: v0.3.11
Type: docs | Priority: medium | Status: done
Full criteria in backlog.yml.

### WORK-059 — Correct three small untruths in the development tooling
Source: v0.4.3
Type: maintenance | Priority: low | Status: done
Full criteria in backlog.yml.

## Decisions

- A decline covers the value from any copy, accepting that a better copy offering the same value later stays hidden. Decided by the owner on 2026-12-29.
- A decline limits only what copies offer. MusicBrainz matches and typed values are unaffected.
- Version 0.5.7: the work belongs to the 0.5 milestone.

## Decisions needed

None.

## Out of scope

- Declining a value for every track at once.

## Required agents

- principal-architect - how a decline is identified and kept; ADR-0028
- backend-developer - declines, simulation and the API
- frontend-developer - showing and taking back declines; Overview text
- devops-engineer - WORK-059
- product-manager - README
- test-engineer - tests, and an audit against the criteria

## Verification bar

- WORK-076: every criterion holds, including after the copy, the kept file or the keeper changes. Declines and approvals made on 0.5.6 survive the upgrade.
- WORK-080, WORK-043, WORK-059: the text matches the code.
- Used in a browser on the container stack; make verify passes and source files are unchanged.

## Blockers

None.
