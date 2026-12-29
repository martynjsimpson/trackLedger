# Active Release

Version: 0.5.4
Branch: release/trackledger-0.5.4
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

Let the owner settle how each artist is written, once, for every track. Artists are told apart by their MusicBrainz identity, so two people who share a name stay apart. WORK-071 is the release. WORK-056 comes along because the new page would otherwise make every page slower to load.

## Selected work items

### WORK-071 — One spelling for each artist, without merging different people
Source: REQ-009
Type: feature | Priority: high | Status: done
Show each artist's spellings and tracks, and apply the chosen name as proposals. Full criteria in backlog.yml.

### WORK-056 — Load each page's code when it is opened, to bring the bundle under its limit
Source: v0.4.1 finding
Type: maintenance | Priority: low | Status: done
Each page is fetched when first opened, and a page that cannot load offers a reload. Full criteria in backlog.yml.

## Decisions

- An artist is the identity on an accepted match, never a name.
- A chosen name is a standing rule for that identity. It proposes, and never changes a file.
- A track without an accepted match joins an artist only when the owner says so.

## Decisions needed

None.

## Out of scope

- Merging two MusicBrainz artists.
- Folder names by artist, which the naming preview already takes from the approved tags.

## Required agents

- principal-architect - ADR-0076 to 0079 and the data model
- backend-developer - WORK-071
- frontend-developer - the Artists tab, and WORK-056
- test-engineer - tests, and an audit against the criteria

## Verification bar

- WORK-071: mapping one artist leaves another with the same name untouched; every approval made on 0.5.3 survives.
- WORK-056: the build no longer warns about bundle size, and every page still opens.
- All: used in a browser on the container stack; make verify passes and source files are unchanged.

## Blockers

None.
