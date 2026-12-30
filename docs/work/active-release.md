# Active Release

Version: 0.5.6
Branch: release/trackledger-0.5.6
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

Identify a track from its sound when its tags are too poor to search with, using AcoustID. This is the last part of 0.5. The feature stays off until the owner supplies both keys.

## Selected work items

### WORK-073 — Identify tracks by how they sound
Source: REQ-009
Type: feature | Priority: medium | Status: done
A second provider beside MusicBrainz, used only after identifiers and text have failed or conflicted, or when asked for one track. Full criteria in backlog.yml.

### WORK-038 — Bring the two bare job-handle storage keys into the namespaced store
Source: v0.3.10
Type: refactor | Priority: low | Status: done
Upkeep in the same interface. Full criteria in backlog.yml.

## Decisions

- No key is shipped. Each person registers their own.
- AcoustID supplies recording IDs only. MusicBrainz supplies everything shown, and the existing matching rules judge it.
- Version 0.5.6: a feature inside the 0.5 milestone takes the next patch number, as 0.5.1 to 0.5.5 did.

## Decisions needed

None.

## Out of scope

- Linking an AcoustID account from inside the app. The key is a deployment setting.
- Sending fingerprints to AcoustID for others to use.

## Required agents

- principal-architect - ADRs, provider design and data model
- backend-developer - the adapter, limits, job stages and settings
- frontend-developer - the switch, disclosure and lookup by sound; the storage keys
- devops-engineer - Compose and .env.example
- test-engineer - stub provider, tests and an audit against the criteria

## Verification bar

- WORK-073: every criterion holds against a stand-in provider, including errors 14 and 21. Neither key appears in logs, errors, the API or the page.
- WORK-073: an upgrade from 0.5.5 keeps every answer and approval. Used in a browser on the container stack.
- WORK-038: a job running before the upgrade is still tracked afterwards.
- make verify passes and source files are unchanged.

## Blockers

None. A live lookup needs the owner's keys and is not checked here.
