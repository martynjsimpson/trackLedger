# Active Release

Version: 0.5.0
Branch: release/trackledger-0.5.0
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

Look tracks up in MusicBrainz and show what was found, with the reasons for and against each match. This opens the 0.5 Metadata milestone. Nothing is applied yet: choosing a match and turning it into changes follows in 0.5.1. WORK-064 comes first, then WORK-065, then WORK-066. WORK-061 is included because a lookup runs for hours, so a job cut short by a restart must say so.

## Selected work items

### WORK-064 — Ask MusicBrainz politely, and remember the answers
Source: REQ-009
Type: feature | Priority: high | Status: done
Adapter contract, MusicBrainz adapter, one shared rate limit and a cache with expiry and origin. Off until the owner turns it on. Full criteria in backlog.yml.

### WORK-065 — Look up the library and keep every possible match with its reasons
Source: REQ-009
Type: feature | Priority: high | Status: done
A resumable lookup job storing ranked candidates, and a verdict of matched, ambiguous or unmatched. Full criteria in backlog.yml.

### WORK-066 — A Metadata page that shows what was found and why
Source: REQ-009
Type: feature | Priority: high | Status: done
Turn lookups on, start one, follow it, and compare each track with its candidates. Full criteria in backlog.yml.

### WORK-061 — Make job and scan records say only what happened
Source: v0.4.4 finding
Type: bug | Priority: medium | Status: done
A job interrupted by a restart must not read as succeeded. Full criteria in backlog.yml.

## Decisions

- MusicBrainz only. AcoustID is WORK-073 and Cover Art Archive is 0.6.
- Off by default, and turned on in the application rather than by an environment variable, because the consent and the explanation belong in the same place.
- The User-Agent is TrackLedger/<version> with the project URL, as MusicBrainz asks. No contact detail of the owner is sent.
- Provider genres, tags, ratings and annotations are never requested, so everything stored is CC0.
- The search score is never shown or used as confidence.
- Milestone releases take patch numbers after 0.5.0, as 0.4 did.

## Decisions needed

None.

## Out of scope

- Choosing a match, correcting a value or proposing a change.
- Choosing an album from the releases seen.

## Required agents

- principal-architect - new schema, a runtime HTTP client, the first outbound network use and docs/PROVIDERS.md
- backend-developer - WORK-064, WORK-065, WORK-061 and the API for WORK-066
- frontend-developer - WORK-066
- devops-engineer - settings in Compose and .env.example, and any network access a worker needs
- test-engineer - tests, and an audit against the criteria

## Verification bar

- WORK-064: the rate limit holds across concurrent workers; a refused or failed request is never cached as no match; a test asserts what a request contains.
- WORK-065: mocked provider tests cover ambiguity, different edits, no match, 429, 503 and expired cache; an interrupted lookup resumes without repeating work.
- WORK-066: used in a browser against a stub provider; list queries measured at 50,000 files.
- WORK-061: a real SIGTERM for a scan, an analysis and a simulation.
- All: make verify passes and source files are unchanged.

## Blockers

None.
