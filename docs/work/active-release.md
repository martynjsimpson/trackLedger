# Active Release

Version: 0.6.0
Branch: release/trackledger-0.6.0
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

Start 0.6 with cover art. The owner can find front covers for releases they have chosen, see where each came from, and use, keep or remove one as an ordinary proposal.

## Selected work items

### WORK-077 — Find cover art for a chosen release, and decide what to keep
Source: REQ-010
Type: feature | Priority: high | Status: done
Full criteria in backlog.yml.

### WORK-081 — Serve an embedded picture only as a picture
Source: v0.5.8
Type: security | Priority: high | Status: done
Full criteria in backlog.yml.

### WORK-082 — Keep the Albums view quick when most tracks have a chosen album
Source: v0.5.8
Type: improvement | Priority: medium | Status: done
Full criteria in backlog.yml.

## Decisions

- A cover is looked for only by the exact release chosen for a track. No other edition and no release group.
- The 500-pixel image is used exactly as received.
- An existing cover is replaced one track at a time only. Adding many covers takes only tracks that have no picture.
- Version 0.6.0: the first release of the 0.6 milestone.

## Decisions needed

None.

## Out of scope

- Covers for tracks with no chosen release.
- Writing any cover to a file (0.7).
- BPM, key and quality hints.

## Required agents

- principal-architect - design, ADR-0096 to 0100
- backend-developer - the provider, lookup, answers, proposals and API
- frontend-developer - the switch, the Covers view and the track drawer
- devops-engineer - the Compose header comment
- test-engineer - tests, and an audit against the criteria

## Verification bar

- WORK-077: every criterion holds against a stand-in archive over HTTPS, including redirects elsewhere, a missing cover, a bad image and an outage.
- WORK-081 and WORK-082: shown by a test and by a measurement.
- Approvals made on 0.5.8 survive the upgrade.
- Used in a browser on the container stack; make verify passes and source files are unchanged.

## Blockers

None.
