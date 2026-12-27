# Active Release

Version: 0.4.4
Branch: release/trackledger-0.4.4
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

Tell the owner where the cleanup stands and what to do next. The Overview gains six counts, each opening the work
behind it, a suggested next step with its reason, and what is left now beside what would be left once approved
changes are made. Work can still be done in any order. Alongside it, a failed job says what it was doing and what went
wrong, and a runaway database query is really stopped.

Sequencing: principal-architect settled WORK-011 first (ADR-0046 to 0048). The other two items are independent.

## Selected work items

### WORK-011 — Cleanup workspace states and guided next-step recommendation
Source: REQ-007
Type: feature | Priority: medium | Status: done
Full acceptance criteria in `backlog.yml`.

### WORK-050 — Make a failed job explain what it was doing and what went wrong
Source: REQ-039
Type: improvement | Priority: medium | Status: done
Full acceptance criteria in `backlog.yml`.

### WORK-058 — Make the database statement timeout apply to every use of a connection
Source: v0.4.3 (release finding, no request)
Type: bug | Priority: medium | Status: done
Full acceptance criteria in `backlog.yml`.

## Decisions

- Verified progress reads "Not available yet", not zero, until something can be carried out (ADR-0048).
- The next step only opens a page. It starts nothing and blocks nothing (ADR-0047).

## Decisions needed

None left. Where WORK-050's gap sits is recorded under Verification bar.

## Out of scope

- Metadata lookup, enrichment and organisation as next steps: they do not exist yet, and the page says so.

## Required agents

- **principal-architect** - WORK-011 design (done).
- **backend-developer** - all three items.
- **frontend-developer** - WORK-011, WORK-050.
- **test-engineer** - all three items.

## Verification bar

`CONTRIBUTING.md`'s Definition of done applies. Per item:

- **WORK-011** - every count equals the total of the page it opens; not analysed and zero read differently. Driven in
  a browser.
- **WORK-050** - a job is really made to fail, before and after partial progress, and what the page says is copied out.
- **WORK-058** - a reused connection is shown to time out, and the long worker statements are listed.

### Where WORK-050's gap was

Workers already stored enough: the error, the stage and the count. The job list query hid it. It gave a failed job
either nothing or a success-shaped result such as "Found 0 · Added 0", and the page showed that in place of the error.
The error itself was also sent raw, with host paths and connection strings.

### Statement limits (WORK-058)

Workers and migrations: no limit. API: 30 s. On 50,000 synthetic files on a Mac the slowest worker statement took
0.59 s and the slowest measured API request under 1 s. Fingerprint pairing, the recording review, bulk decisions and
batch creation were not timed.

## Blockers

None.

## Deferred items for PM

- Stopping a worker (an upgrade or restart) during a scan or analysis records the job as succeeded although it stopped
  early; a simulation stays "running" until its lease expires. The run itself is marked cancelled.
- A failed or cancelled scan's counts include up to 49 files that were not saved.
- Error text naming an unquoted path outside the library, with a space in its last part, still shows the words after
  that space. The paths Python reports are quoted, so none is known to reach a page this way.
- A completed scan that finds no files still reads "No scan has finished yet" on the Overview.
