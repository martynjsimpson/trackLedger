# Active Release

Version: 0.5.1
Branch: release/trackledger-0.5.1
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

Let the owner answer what 0.5.0 found, and turn the answers into changes to approve. A match can be accepted, rejected or ruled out, a value typed and a field locked, one track at a time or in bulk. Nothing writes to a file. WORK-067 comes first, then WORK-068. WORK-055 is included because it changes the same evaluator.

## Selected work items

### WORK-067 — Choose the right match, correct it by hand, or say none of these
Source: REQ-009
Type: feature | Priority: high | Status: done
Accept, reject, none of these, typed values and locks, each with undo, on the Metadata page. Full criteria in backlog.yml.

### WORK-068 — Turn accepted metadata into changes you can approve
Source: REQ-009
Type: feature | Priority: high | Status: done
A simulation proposes tag changes from answers, one per field. Full criteria in backlog.yml.

### WORK-055 — Count every accepted answer a simulation could not use, and drop a reason nothing can produce
Source: v0.4.1 finding
Type: bug | Priority: low | Status: done
Two small gaps in the evaluator. Full criteria in backlog.yml.

### WORK-075 — Open the count cards from the keyboard
Source: v0.5.0 finding
Type: bug | Priority: medium | Status: done
The cards on Overview and Metadata only answer to a mouse. Full criteria in backlog.yml.

## Decisions

- Accepting a match fills only artist and title, because no release has been chosen. Albums are WORK-072.
- Answers stay out of the evidence that identifies other proposals, so accepting a match ends no unrelated approval, and the evaluator version does not change.
- Accepting in bulk records matches and can respell artist or title where only capitals, accents or punctuation differ. It replaces nothing else.

## Decisions needed

None.

## Out of scope

- Albums, years and track numbers from a match.
- Moving guests between artist and title; that is WORK-070.

## Required agents

- principal-architect - ADR-0059 to 0063 and the data model
- backend-developer - answers, proposals, WORK-055
- frontend-developer - the Metadata page and proposal cards
- test-engineer - tests, and an audit against the criteria

## Verification bar

- WORK-067: every answer undone and redone; answers survive a new lookup, and a changed file asks for another look.
- WORK-068: accepting a match in a set of copies leaves every other proposal and approval of that set as it was; a rerun creates nothing.
- WORK-075: opened with Tab and Enter in a browser.
- WORK-055: the new count is tested; the unreachable reason is gone.
- All: used in a browser on the container stack; make verify passes and source files are unchanged.

## Blockers

None.
