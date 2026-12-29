# Active Release

Version: 0.5.2
Branch: release/trackledger-0.5.2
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

Fill in missing albums. For a track whose recording the owner has accepted and whose album is blank, find the earliest real release and propose its album, album artist, year, track and disc number together. An album that is already there is left alone. WORK-072 comes first. WORK-062 and WORK-063 make what TrackLedger says about the disk true.

## Selected work items

### WORK-072 — Fill in missing albums from the earliest real release
Source: REQ-009
Type: feature | Priority: high | Status: done
Find, review and accept an album for each track that has none. Full criteria in backlog.yml.

### WORK-062 — Notice a swapped library mount when a batch is confirmed
Source: REQ-007
Type: bug | Priority: medium | Status: done
Refuse a batch against a different music folder from the one scanned. Full criteria in backlog.yml.

### WORK-063 — Make exclusions and change notices match what is really on disk
Source: v0.4.4 finding
Type: bug | Priority: low | Status: done
Exclusions ignore capitals and accent form, and an interrupted scan counts as a change. Full criteria in backlog.yml.

## Decisions

- Only a blank or placeholder album is looked for. Any other album is valid, a compilation included.
- The releases stored with an accepted match are used first; MusicBrainz is asked only when they cannot settle it.
- Nothing is accepted automatically.

## Decisions needed

None.

## Out of scope

- Cover art for the chosen release, which is 0.6.
- Judging whether an existing album is the right one.

## Required agents

- principal-architect - ADR-0064 to 0069 and the data model
- backend-developer - all three items
- frontend-developer - the Albums tab and the Batch page
- devops-engineer - the wording in .env.example
- test-engineer - tests, and an audit against the criteria

## Verification bar

- WORK-072: the policy tested on more than 25 releases, unclear dates and compilations; choosing an album in a set of copies ends no other approval.
- WORK-062: a changed mount identity refuses a confirmation; read-only against read-write does not.
- WORK-063: a killed scan reads as behind before and after it is closed.
- All: used in a browser on the container stack; make verify passes and source files are unchanged.

## Blockers

None.
