# Active Release

Version: 0.4.3
Branch: release/trackledger-0.4.3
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

Close the gap between approving changes and being ready to act on them. The owner puts everything approved and ready
into one frozen batch, reviews exactly what it would do and in what order, and confirms it. Nothing carries it out:
there is no executor before 0.7. Alongside it, a scan or job left behind by a killed worker stops blocking the
interface, and development tooling stops sharing a port with the development database.

Sequencing: principal-architect settles the batch first (done: ADR-0041 to 0045). The other two items are independent.

## Selected work items

### WORK-010 — Frozen execution batch review and explicit confirmation
Source: REQ-007
Type: feature | Priority: high | Status: done
Full acceptance criteria in `backlog.yml`.

### WORK-057 — Close scans and jobs left behind by a killed worker
Source: v0.4.2 (release finding, no request)
Type: bug | Priority: medium | Status: done
Full acceptance criteria in `backlog.yml`.

### WORK-049 — Stop the dev stack and the disposable test database sharing port 55432
Source: v0.3.11 (release finding, no request)
Type: maintenance | Priority: medium | Status: done
Includes removing the documented development path settings that do nothing. Full acceptance criteria in `backlog.yml`.

## Decisions

- A conflict blocks assembly only when it touches an approved proposal. One undecided track should not hold up
  thousands of settled changes, and neither reading can put a contradicted change in a batch (ADR-0041).
- Approvals can be withdrawn at any time, even from a confirmed batch, which then no longer matches (ADR-0043).

## Decisions needed

None.

## Out of scope

- Carrying anything out, choosing part of what is approved, and a list of past batches.
- Moves and renames: naming templates are WORK-013.

## Required agents

- **principal-architect** - batch design; CONTRIBUTING.md's port paragraph.
- **backend-developer** - WORK-010, WORK-057.
- **frontend-developer** - the Batch page.
- **devops-engineer** - WORK-049.
- **test-engineer** - all three items.

## Verification bar

`CONTRIBUTING.md`'s Definition of done applies. Per item:

- **WORK-010** - the whole flow runs as the restricted API role; a frozen batch is identical after later decisions and
  a simulation; the worker role cannot confirm. Driven in a browser.
- **WORK-057** - a worker is really killed mid-scan and the interface recovers without a database edit.
- **WORK-049** - the test fails when the ports are made equal again.

## Blockers

None.

## Deferred items for PM

- **Small development-tooling untruths.** The Makefile and `compose.dev.yaml` both read `DEV_DB_PORT`, so exporting it
  moves both databases to one port. The Makefile help for `dev-db-stop`, `dev-db-shell`, `dev-db-reset` and `migrate`
  says "development database" but acts on the test one. In `.env.example`, `TRACKLEDGER_MEDIA_CONCURRENCY` and
  `TRACKLEDGER_PEAKS_*` sit under "Local development only" although they are ordinary settings.
