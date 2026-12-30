# Active Release

Version: 0.6.1
Branch: release/trackledger-0.6.1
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

Fill in missing BPM and musical key. TrackLedger measures both on the NAS, says how sure it is, and offers them as proposals for blank fields.

## Selected work items

### WORK-079 — Work out BPM and key from the audio
Source: REQ-010
Type: feature | Priority: high | Status: done
Full criteria in backlog.yml.

## Decisions

- Key comes from libKeyFinder, built into the image from checked source. Tempo is our own code.
- The job holds no library reservation, because a full run can take days. It gives way to other work after each track.
- Only clear values can be approved in bulk. Camelot is shown beside a key by default. No tempo is rounded for M4A.
- The simulation limit rises from 100,000 to 250,000 proposals, so that an untagged library of 50,000 tracks still publishes.

## Decisions needed

None.

## Out of scope

- A preferred tempo range (decided after WORK-083).
- Quality hints (WORK-078).
- Writing any value to a file (0.7).

## Required agents

- principal-architect - design, ADR-0101 to 0106
- backend-developer - measuring, the job, planning and API
- devops-engineer - the image, the release gate, NOTICE and settings
- frontend-developer - the Audio tab, the track drawer and notation
- test-engineer - tests, and an audit against the criteria

## Verification bar

- Every criterion holds on the container stack with generated audio, including the key program in the built image.
- Approvals made on 0.6.0 survive the upgrade.
- Used in a browser at desktop and phone width; make verify passes and source files are unchanged.

## Blockers

None. Accuracy on real music can only be checked by the owner (WORK-083).
