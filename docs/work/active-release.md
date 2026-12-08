# Active Release

Version: 0.3.11
Branch: release/trackledger-0.3.11
Status: released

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

Make the test suite the record of what this project has tested, and retire the list that has
been standing in for it. Four items, all about the project's own verification rather than
about the product: settle every one of the 39 outstanding test-debt entries on its merits and
write the tests that earn their place, then delete the file that collected them; close the two
gaps the 0.3.10 release found in what the frontend tests can reach; and write down the one
testing hazard that has been recorded nowhere a reader would look. Nothing here changes what
the application does, so there is no user-facing behaviour to verify and the changelog entry
for this release is about the project rather than the product.

Sequencing. WORK-039 goes first: it extends what the harness and the fixtures can reach, and
several of the 39 entries are "we cannot test this" entries whose honest verdict changes once
they can. WORK-040 then judges the entries, two of which WORK-039 has already settled.
WORK-041 goes last and cannot start earlier - it deletes the file, which requires both that
WORK-040 has finished deciding what it says and that the owner has taken the manifest step the
item names. WORK-029 is a single paragraph in a document nothing else here touches and can run
at any point.

## Selected work items

### WORK-039 - Close the two gaps 0.3.10 left in what the frontend tests can reach
Source: v0.3.10 (release finding, no request)
Type: audit | Priority: medium | Status: done
Two places where the frontend tests cannot reach the behaviour they are meant to cover, both
found during 0.3.10 and both deliberately left, because fixing either would have been scope
creep on a badge item. The theme's Drawer and Modal overrides have never been asserted -
the harness mounted MantineProvider with no theme prop while its docstring claimed to match
the app, so WORK-036 made them testable and added no tests for them. And four of the longest
badge labels REQ-033 named cannot be produced by the fixture library at all, so the one
window width that caught a real clipping was never exercised against them. Goes first of the
four. Full acceptance criteria in `backlog.yml`.

### WORK-040 - Decide each outstanding test-debt entry on its merits, and write the ones that earn it
Source: REQ-037
Type: audit | Priority: medium | Status: done
The substance of the owner's request, and the largest item here. 517 lines, 39 entries, judged
one at a time against a single bar: does this catch something the suite would otherwise miss?
Write those, drop the rest with the reason recorded, and confirm rather than trust the sections
already marked resolved. The owner's framing sets the bar - the list was a device for reaching
a proof of concept without any single test holding up the build-out, and a standing test
engineer removes that reason - so this is not a backlog to clear but a habit to end. Full
acceptance criteria in `backlog.yml`.

### WORK-041 - Retire the test-debt list and clear what points at it
Source: REQ-037
Type: chore | Priority: low | Status: done
The completion of the same request. Three backend test modules and the active-release record
point at the file by name and need editing by hand; `docs/adr/0012` also cites it and is
deliberately left alone. The deletion itself comes last, after the owner has removed the path
from `project.yml` and re-run `/work-init`, because no agent may edit the manifest and deleting
a path the manifest still claims leaves the roster wrong. Depends on WORK-040. Full acceptance
criteria in `backlog.yml`.

### WORK-029 - Record that a bare pytest run resets whichever database is listening on the development port
Source: v0.3.5 (release finding, no request)
Type: chore | Priority: low | Status: done
Carried since 0.3.5 and blocked for want of a writer until this session. WORK-024 gave the
database probe a fallback to the development database, which means a direct `pytest` with the
test URL unset now resets the public schema of whatever is on the development port instead of
skipping. That is defensible - the port is non-standard and the credentials must match - but it
is recorded only in a module docstring, where nobody looking for the project's testing rules
will find it. A paragraph in `CONTRIBUTING.md`. Note the item's own standing exclusion: a test
asserting the probe constant equals the Makefile's URL was proposed and declined with reasons
during 0.3.5 and must not be added without reversing that decision explicitly.

## Decisions

- **WORK-029 is unblocked and is in this release because the blocker resolved, not because it
  was waived.** `docs/work/project.yml` now lists `CONTRIBUTING.md` under principal-architect's
  `owns`, recorded in the manifest as the owner's decision of December 2026. The item's
  `blocked_on` is removed and its agent is principal-architect.
- **WORK-039 runs before WORK-040, and the two entries it closes are not judged twice.**
  `docs/TEST_DEBT.md` already carries entries for both of WORK-039's gaps - a P1 entry on badge
  and row-height layout and a P2 entry on the untested Drawer and Modal overrides. WORK-039
  closes them by doing the work; WORK-040 records them as closed rather than re-deciding them.
- **WORK-040 is not blocked on REQ-038, and entries that need a browser cite it rather than
  disappearing.** Whether to build the Playwright layer `TECHNICAL_ARCHITECTURE.md` §11 already
  specifies is an open question for the owner, raised this session. An entry whose only honest
  answer is a browser-driven test is dropped with REQ-038 named as the reason, so the decision
  stays visible. If the owner answers before the release runs, those entries are judged against
  the answer instead.
- **`docs/adr/0012`'s reference to the test-debt file stays as written.** An ADR records what
  was decided at the time. Editing it to remove a file that existed then falsifies the record
  rather than tidying it.
- **No retired copy of `docs/TEST_DEBT.md` is kept.** The owner's decision, given with the
  request: the file is deleted outright rather than archived.
- **This release ships no user-facing change, and that is deliberate.** It was chosen over the
  0.4 Planning work for one cycle because the 0.3.10 release found two gaps in its own
  verification and the owner's most recent direct request is this one; a release about
  verification is worth more before the largest feature milestone than after it.

## Decisions needed

- **REQ-038 - whether to build the Playwright end-to-end layer §11 specifies.** The owner's, and
  it changes the verdict on an unknown number of WORK-040's 39 entries. It blocks nothing here;
  an answer during the release improves the result.
- **The owner's manifest step in WORK-041.** Removing `docs/TEST_DEBT.md` from
  `docs/work/project.yml` and re-running `/work-init` is the owner's by construction, must
  happen before the file is deleted, and is the one thing in this release that can stall it.
- **Nothing else is open.** No item here needs a product decision or an unrun spike.

## Out of scope

- Building the browser-driven test layer itself. The geometry check in WORK-039 is performed by
  hand and recorded, exactly as 0.3.10 did it; whether that stops being necessary is REQ-038.
- Editing `docs/work/project.yml`, or regenerating the agent briefs under `.claude/agents`. Both
  are the owner's, through `/work-init`, and WORK-041 waits for them rather than working around
  them.
- Any new test the 39 entries do not name. WORK-040 judges what is on the list; it is not a
  mandate to raise coverage generally, and treating it as one would make the item unfinishable.

## Required agents

- **test-engineer** - WORK-039, WORK-040 and WORK-041. Three of the four items, and all of the
  substance. Every path these items touch is already this agent's: `backend/tests`,
  `frontend/tests`, `fixtures` and `docs/TEST_DEBT.md` itself.
- **principal-architect** - WORK-029, as the owner of `CONTRIBUTING.md` since the December 2026
  roster refresh; this is the item that ownership unblocked. Also consulted if WORK-040 concludes
  that an entry's right answer needs a new dependency, which is a `consult_before` trigger - the
  likely case being a browser-driven runner, which is REQ-038 and should be routed there rather
  than decided inside the item.
- **backend-developer and frontend-developer** - not required. WORK-039 and WORK-040 write tests
  and fixtures, not application code. If judging an entry turns up a defect in the code under
  test, that is a finding for the deferred block, not a licence to fix it here.
- **devops-engineer** - not required. No workflow, Compose file, Makefile or environment change.

## Verification bar

`<testing.policy_document>` is `CONTRIBUTING.md`, and its Definition of done applies to every
item: `make verify` passes and was actually run, tests cover the new behaviour including its
failure paths, documentation matches the code, `CHANGELOG.md` carries the release entry, this
section records executed results rather than impressions, and no secrets, credentials or real
music are committed. No item changes the schema, and that absence is to be confirmed rather
than assumed, by `alembic check` reporting no new upgrade operations at the end of the release.
Per item, additionally:

- **WORK-039** - The Drawer and Modal override tests are shown to be load-bearing the way
  0.3.10 showed its own harness fix was: removing the theme from the harness must fail them. The
  four previously unreachable badge states are demonstrated reachable by a test that establishes
  them, not by assertion that they could be. The manual check at 1440, 1024, 768 and 390 pixels
  is performed and its numbers recorded here, with the same method 0.3.10 used stated alongside
  them so the two are comparable. Fixture provenance is accountable per
  `TECHNICAL_ARCHITECTURE.md` §11 - generated by a committed script - and no real music is added.
- **WORK-040** - The report is a count and a list, not a summary: entries in, tests written,
  entries dropped, entries confirmed already covered, and every one of the 39 appearing exactly
  once. Backend and frontend test counts are recorded before and after. For each entry marked
  resolved or closed by a release, the test that covers it is named, or it is judged like the
  rest. A dropped entry carries its reason in the record; "not worth it" alone is not a reason.
  No entry is left undecided, and that is checked by count rather than by impression.
- **WORK-041** - The three backend modules and the active-release record are shown to no longer
  point at the file, and any real information their comments carried is shown to have survived
  the removal of the pointer. `docs/adr/0012` is confirmed unchanged. The owner's manifest step
  is confirmed done - `docs/work/project.yml` no longer names the path - before the deletion,
  and the order is recorded here rather than assumed. No copy of the file is left in the
  repository or in either archive.
- **WORK-029** - The paragraph is in `CONTRIBUTING.md`, names the port and the credentials the
  fallback targets and says why the port is non-standard, so a reader can tell whether their own
  database is at risk. The comments in `backend/tests/database_probe.py` and the `Makefile` point
  at it rather than repeating it. No test is expected for this item, and the declined test named
  in its summary is confirmed still absent.

## Blockers

None at proposal. One thing can stall WORK-041 mid-release and is named rather than discovered:
the owner's removal of `docs/TEST_DEBT.md` from `docs/work/project.yml` and the `/work-init`
re-run, which must happen before the file is deleted. WORK-039, WORK-040 and WORK-029 depend on
nothing outside the repository. No item depends on an unrun spike.

## Scope added during verification

One change in this release was not proposed in its scope. It is recorded here rather than
folded silently into the items above.

**A concurrency defect in `acquire()`, found by WORK-040's own race test.** The test raced six
callers at one library's reservation. It passed on macOS throughout development and failed on
Linux CI, where the threads genuinely collided: two losers received
`InvalidRequestError` wrapping the constraint violation instead of `LibraryBusyError`, because
`acquire()` recovered from a lost insert with `session.rollback()`, which discards the
caller's transaction. Both production call sites — `analysis/engine.py:337` and
`jobs/scan_handler.py:101` — call it inside a transaction they own, so the loser's transaction
was dead before `acquire()` could ask who had won. In production that is a 500 on one of two
simultaneous scan requests.

Fixed in `backend/trackledger/analysis/reservations.py` with a `begin_nested()` savepoint, so
only the rejected insert is rolled back. Verified by reproducing the CI error deterministically
against the unfixed code and confirming it is gone against the fix.

A second test went in alongside it, because the threaded test cannot be relied on to reach this
path: on this Mac the unfixed code still passed it. The new test blinds the pre-insert check for
one call, so the loss is certain whatever the scheduler does, and asserts that the loser gets
`LibraryBusyError` and keeps a usable transaction. Checked in both directions — it fails against
the unfixed code and passes against the fix. Backend tests: 1382 passing, one skipped on macOS,
one strict expected failure.

The alternative was a strict expected-failure test pinning the defect and shipping without the
fix, as this release did for the double-Retry defect. It was not taken: this one is reachable
from the API on a concurrent path, and the fix is small and provable. The owner was told the
scope had grown and that the pin remained available.

For the PM at closeout: this is the second finding in this release where a green test's reach
was narrower than its name implied, and the first where the narrowness was the operating system
rather than the fixtures. A test that can only fail on one platform is worth treating as a
category.

## Deferred items for PM

- **The changelog's `(Released)` marker stopped at 0.3.9 and is documented nowhere.** Entries
  0.3.5 through 0.3.9 carry `(Released)` in their heading; 0.3.10 and 0.3.11 do not, though both
  shipped. Nothing in `CONTRIBUTING.md` or the manifest asks for it, so there is no rule to
  follow and no way to tell a missing marker from an unreleased version. Not fixed here: adding
  it to 0.3.11 alone would have implied 0.3.10 never shipped, and amending released entries is
  not a release-time call. Either mark every shipped entry or drop the marker from the older
  ones and let the tag be the record — the second is cheaper and already how 0.3.10 and 0.3.11
  read.
- **0.3.10 was never set to `Status: released`.** Its last status write was
  `c6f6bf6 docs(release): mark 0.3.10 verified and ready for release`, and closeout followed
  without the transition. 0.3.11 has it. Worth knowing because the status line is what anything
  outside the release session reads, so a release that ships while still reading
  `ready-for-release` is indistinguishable from one that stalled.

- **`frontend/package-lock.json` records version `0.3.9` and is not a declared version mirror.**
  Found by the release coordinator while writing the 0.3.11 bump. `docs/work/project.yml` lists
  `version.mirrors` as `backend/trackledger/__about__.py` and `frontend/package.json`, so the
  lockfile's own `version` field — present twice, at the document root and under `packages[""]` —
  is written by nobody and has drifted: 0.3.10 shipped with it reading `0.3.9`. It was left
  untouched this release because an undeclared mirror is a manifest decision rather than a
  release-time judgement call. Two things to weigh. The drift is currently harmless: `npm ci`
  compares the dependency tree, not the root version, so nothing fails and no image is wrong —
  which is also why it went unnoticed for a release. But the release workflow's `validate` job
  asserts three files agree with the tag precisely so that there is one version and one check,
  and a fourth file carrying a stale copy of the same fact is the drift that convention exists to
  prevent. The decision is whether to add it to `version.mirrors` (it is a generated file, so a
  release would need to regenerate rather than hand-edit it — `npm version --no-git-tag-version`
  updates both occurrences), or to record deliberately that the lockfile's version field is not
  maintained, which is a defensible position many projects take. Either way the current state —
  undeclared and silently stale — is the one option that states nothing.

- **This release's `## Required agents` block contradicted a selected item's own acceptance
  criteria, and the criteria were right.** The block states "devops-engineer - not required. No
  workflow, Compose file, Makefile or environment change." WORK-029's fourth criterion names the
  `Makefile` explicitly, and `docs/work/project.yml` gives the `Makefile` to devops-engineer. So
  the item needed three owners, not one: `CONTRIBUTING.md` (principal-architect, the item's
  assigned agent), `backend/tests/database_probe.py` (test-engineer) and the `Makefile`
  (devops-engineer). The release coordinator surfaced it rather than resolving it, and the owner
  chose to bring devops-engineer in for the one comment block; the alternative on the table was
  dropping that half of the criterion. Recorded as a scoping check rather than as a fault: an
  item whose summary reads as small - "a paragraph in `CONTRIBUTING.md`" - can still span
  ownership boundaries through a single criterion about keeping cross-references in step, and
  that is the kind of item where the required-agents list is easiest to get wrong. Worth a look
  at whether refinement should derive the required agents from the paths the criteria name, which
  would have caught this before approval.

- **The catalogue files table has no horizontal scroll container, so at 390 pixels its state
  badge column cannot be reached at all — and `docs/adr/0028` says otherwise.** Found by
  WORK-039's manual check and confirmed against the source by the release coordinator. The table
  at `frontend/src/pages/CataloguePage.tsx:357` sits in a `Card` with `<Table>` directly inside
  and no `Table.ScrollContainer`; the jobs table at `frontend/src/pages/JobsPage.tsx:147` has one
  (`minWidth={760}`), which is what makes the absence here look like an oversight rather than a
  choice. Measured at 390: the table is 584 pixels wide inside a Card of client width 348, which
  clips with `overflow: hidden` and no way to scroll, so every column past "Time" — the state
  badge column included — is unreachable. ADR-0028 states the catalogue table "already scrolls
  horizontally there" and reasons from it that growing a badge inside an already-scrolling
  table is not a new failure. The claim is at line 74 after the ADR rewrite of 2026-12-07,
  which moved it from line 94 and left it unchanged — so the rewrite is not a fix and the
  correction is still outstanding. That premise is false. To the ADR's credit, the
  same paragraph tells the implementer to measure rather than take the arithmetic as
  verification, which is how this surfaced.
  Two consequences worth separating. The defect is for frontend-developer: the badges themselves
  are intact and do not overflow their own boxes, so this is a container problem, not a badge
  problem. The second is about verification rather than code, and is the more interesting one:
  0.3.10 recorded "0/52 clipped" for the catalogue at 390 and that figure was correct by its own
  test, which compared each badge's `scrollWidth` against its `clientWidth` and therefore could
  not see a badge clipped by a non-scrolling ancestor. WORK-039 added exactly that check. So
  WORK-036's criterion "every badge renders its full label at 390 pixels" passed against a test
  blind to the case that actually fails. The ADR's factual error is principal-architect's to
  correct, and whether to correct an ADR in place or supersede it is that role's call, not this
  release's.

- **The candidate pair card clips the "Choose a keeper" button at 390 pixels**, rendering as
  "Choose a keepe". Found by the same manual check. A button rather than a badge, so outside
  WORK-039's criteria, and not fixed. For frontend-developer.

- **`CheckState.DEGRADED` is unreachable: it is defined, ranked, rendered, and never produced.**
  `backend/trackledger/api/status.py:64` defines it and line 115 ranks it in `_worst()`'s
  precedence between FAILED and UNKNOWN, and `frontend/src/components/StateBadge.tsx:15` renders
  it as the label "Degraded" with a yellow "!" glyph. But every one of the twenty-one `state=`
  assignments in `status.py` is `OK`, `FAILED` or `UNKNOWN`, and the aggregate at line 442 can
  only return a state its inputs carry — so the DEGRADED branch of `_worst()` is dead and no
  deployment can ever show that badge. Verified by the release coordinator, not merely reported.
  This is a product decision rather than a defect: either some check should report degraded
  (a partially working subsystem is a real condition, and the status page's own docstring at
  lines 11-12 promises to say *which part* is degraded), or the state should be removed from all
  three places. Leaving it is the option that keeps a badge in the design that no user can see.
  Note for refinement: WORK-039's criterion called this "a degraded quality verdict", which
  conflates two unrelated vocabularies — `QualityVerdict` in `backend/trackledger/analysis/
  keeper.py:88` is `BETTER | WORSE | EQUAL | INCOMPARABLE` and has no degraded member at all.
  The criterion was unsatisfiable as written on both counts, which is why it was met by rendering
  a supplied payload rather than by reaching the state.

- **`backend/tests/test_badge_state_reach.py` shares fixtures by importing them from another test
  module**, carrying a file-level `# ruff: noqa: F811` to silence what ruff reads as
  redefinition. It works and the exception is commented, but the cleaner shape is to move
  `api_settings`, `client` and `seeded` into `backend/tests/conftest.py` so both modules take
  them from there and the suppression goes away. Small, self-contained, and test-engineer's.

- **Refinement estimated 39 test-debt entries; there were 148.** A four-fold undercount of a
  517-line file, found when WORK-040 established the count itself rather than accepting the
  figure. The counting rule it used is stated in the file's audit header and in commit
  `34b11ce`: every top-level bullet is one entry, giving 118 open, 26 ticked and 4 "not a test
  gap" notes. Recorded not as a reproach but because the item's own criterion was "no entry is
  left undecided, checked by count rather than by impression" - an item whose scope figure is
  wrong by that margin would have been reported complete against the wrong denominator had the
  implementer been told to reconcile to 39. Worth considering whether refinement should count
  rather than estimate whenever a criterion is expressed as a count.

- **A second Retry of a cancelled scan returns 200 and leaves two queued scans.** Found by
  WORK-040 and pinned by a strict xfail at
  `backend/tests/test_catalogue_api.py::TestJobControl::test_retrying_a_cancelled_scan_twice_never_leaves_two_scans_live`.
  Strict means the test fails the moment the endpoint refuses the second Retry or returns the
  existing job, so the marker cannot outlive the defect - but it also means this release ships
  a known bug recorded rather than fixed. backend-developer's. The owner was told during the
  release rather than discovering it in the suite.

- **`TRACKLEDGER_ANALYSIS_CONCURRENCY` is declared and documented but read by nothing.** It
  exists in `backend/trackledger/config.py` and is described in `.env.example`, and no code in
  `trackledger` consults it. So an operator can set it, see it accepted, and get no effect -
  which is worse than its absence. Two owners: backend-developer for the setting,
  devops-engineer for the `.env.example` entry. Either implement it or remove both halves; the
  one thing not to do is leave a documented knob that does nothing.

- **`pk_uuid_column` in `backend/trackledger/persistence/base.py` is dead code**, referenced
  nowhere. backend-developer's to delete.

- **The JSON log renderer raises `RecursionError` before redaction runs** on a structure around
  5,000 deep. WORK-040 covered `_redact_value` directly instead, so redaction itself is tested,
  but the renderer's own depth limit is not defended. Whether that is reachable in practice is
  the question to settle before deciding it matters - nothing in the application is known to
  build structures that deep. backend-developer's.

- **The Overview's unreadable-directory list stops at five with no "and N more".** A reader with
  six unreadable directories is told about five and cannot tell there are others.
  frontend-developer's.

- **The dev stack and the disposable test database both still default to port 55432** - `Makefile`
  line 16 and `compose.dev.yaml` line 104. WORK-040 improved the symptom, so wrong credentials
  now fail with a clear message rather than 280 unexplained errors, but the collision itself
  stands and is the direct cause of the hazard WORK-029 had to write up in `CONTRIBUTING.md`.
  devops-engineer's. Worth fixing at the root now that two separate items have paid for it.

- **The route-guard test was vacuous and is now not.** The previous `test_auth.py` guard saw 6 of
  46 operations, because FastAPI 0.165 hides routes included from sub-routers in the place that
  test was looking. WORK-040 replaced it with an inventory derived from the OpenAPI schema, which
  now also drives the filesystem-safety test. Recorded for the same reason as the 0.3.10 badge
  measurement above: the test passed throughout, so nothing failed to tell anyone that
  forty operations were unguarded by assertion. Both findings this release are of that shape - a
  green test whose reach was smaller than its name implied - and that pattern is worth a look in
  its own right rather than two separate fixes.

- **One test cannot run on macOS and has never run on this machine.**
  `backend/tests/test_scanner_branches.py:639` needs a non-UTF-8 filename, which APFS refuses
  ("Illegal byte sequence"). It skips with that message, which is what `CONTRIBUTING.md` requires
  rather than a silent pass, and WORK-040 confirmed the behaviour in a Linux container. It runs
  on Linux CI, so the coverage exists - but no local `make verify` on a Mac will ever exercise it,
  and that is worth knowing when reading a local run as complete.

- **Left undone, deliberately and by agreement:** the `# ruff: noqa: F811` fixture sharing in
  `backend/tests/test_badge_state_reach.py` was offered to WORK-040 as an optional cleanup and
  declined for want of time. Moving `api_settings`, `client` and `seeded` into
  `backend/tests/conftest.py` removes the suppression. test-engineer's, small, self-contained.
