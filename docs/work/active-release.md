# Active Release

Version: 0.6.3
Branch: release/trackledger-0.6.3
Status: ready-for-release

## Release goal

Make the clean-up something the owner can follow from start to finish: duplicate groups can be accepted, the
Overview shows the stages in order and leads to the next one, the menu follows the same order, and on/off
settings are in one place. WORK-084 stands alone and goes first. WORK-086 comes before WORK-087 and WORK-088,
which use what it returns. WORK-085 goes before WORK-087 and WORK-088, because they link to its switches and
change the same pages. The three clean-up items can go in at any point.

## Selected work items

Full acceptance criteria are in `backlog.yml`.

### WORK-084 — Accept a duplicate group when the copies it removes have the same audio as the copy it keeps
Source: REQ-052
Type: bug | Priority: high | Status: done
The review check looks at each overlapping group alone, so it refuses removals the wider group makes safe. Bring
it into line with ADR-0031, and make sure a copy kept earlier in a smaller group is not then held back from removal.

### WORK-085 — Put every on/off setting on the Settings page as a switch
Source: REQ-050
Type: improvement | Priority: medium | Status: done
Moves MusicBrainz, AcoustID, the Cover Art Archive and Credit tidying to Settings, with the text about what each
service is sent. The routes already exist, so frontend work only is expected.

### WORK-086 — Work out the clean-up stages, their state and the next one
Source: REQ-053
Type: feature | Priority: high | Status: done
The backend returns the ordered stages, what is left in each and the one next step, from one definition. Some
stages can be skipped, and that choice is remembered.

### WORK-087 — Show the clean-up stages in order on the Overview, with one button to continue
Source: REQ-053
Type: feature | Priority: high | Status: done
Replaces the "What to do next" card. Needs WORK-086.

### WORK-088 — Group the menu in clean-up order, and say on each page what it is for and what comes next
Source: REQ-053
Type: improvement | Priority: high | Status: done
Menu groups are Library, Clean up, Approve and System, with a short introduction on each page. Needs WORK-086.

### WORK-089 — Remove the analysis concurrency setting that does nothing
Source: REQ-044
Type: chore | Priority: low | Status: done
Removes the setting from the configuration, `.env.example` and the test exception for it.

### WORK-045 — Move the shared API test fixtures into conftest.py and drop the F811 suppression
Source: v0.3.11
Type: refactor | Priority: low | Status: done
A move only. No test changes its meaning.

### WORK-046 — Delete the dead pk_uuid_column helper
Source: v0.3.11
Type: chore | Priority: low | Status: done
A deletion only. No migration may result.

## Decisions

- The stages guide and never lock. Every page and action stays available whatever a stage says (PLAN-07).
- The order is scan, remove duplicates, identify tracks, tidy albums, artist names and problems, covers and tempo
  and key, name and folder, approve proposals, confirm the batch.
- MusicBrainz, AcoustID, covers, and tempo and key can be skipped. No other stage can.
- A skipped stage is remembered with the library, not in one browser.
- Groups with a suggested keeper do not keep the duplicates stage open.
- The backend works out the stages and the next step. The frontend only shows them.
- Byte, payload and decoded groups count as identical audio when checking for a surviving copy. A pair the owner
  confirmed does not.
- Accepting the wider group by hand replaces an earlier Keep in a smaller group. A bulk accept never replaces a
  Keep the owner chose by hand.
- Credit tidying moves to Settings with the three online services.
- The analysis concurrency setting is removed, not built.

## Decisions needed

- How an earlier decision in a smaller group gives way to the wider one — principal-architect, before WORK-084 starts.
- Where skipped stages are stored, and the change to ADR-0047 — principal-architect, before WORK-086 starts.

## Out of scope

- Entering API keys on the Settings page (REQ-051). AcoustID's switch still depends on keys set in Portainer.
- Carrying out any change to files. The last stage ends at a confirmed batch.

## Required agents

- principal-architect — the two decisions above, any schema change, and the ADR updates.
- backend-developer — WORK-084, WORK-086, WORK-089, WORK-046.
- frontend-developer — WORK-085, WORK-087, WORK-088, and the refusal message in WORK-084.
- test-engineer — tests for WORK-084 to WORK-088, the exception in WORK-089, and WORK-045.
- devops-engineer — `.env.example` in WORK-089.

## Verification bar

- All items: every acceptance criterion is met, and `make verify` passes and was run.
- WORK-084: tests are required for the refused shape (shown failing first), the smaller group accepted earlier and
  then simulated, the second-step removal of the surviving copy, and the confirmed pair. After deployment the owner
  accepts one of the 287 groups, simulates, and sees the removals proposed.
- WORK-085: tests are required for the switch states. Checked in a browser that what is sent can be read before
  turning a service on.
- WORK-086: the order and states are tested without a database, and that nothing is locked is tested through the
  API. Load time with 50,000 files is measured before and after.
- WORK-087 and WORK-088: tests are required as listed in the backlog. Checked in a browser at the sizes given there,
  following the stages from the first to the last.
- WORK-089, WORK-045, WORK-046: no new tests. The searches they ask for are recorded.

## Blockers

None.

## Deferred items for PM

- **Some tests use the database without being marked `integration`.** `pytest -m 'not integration'`, and so
  `make test-unit`, still connects to the shared test database and resets it when it is reachable. During this release
  that broke another run. Candidates, not confirmed one by one: test_api_filesystem_safety.py, test_auth.py,
  test_catalogue_api.py, test_catalogue_search.py and test_media_streaming.py in backend/tests. Related to WORK-090.
  Looks like specified work for test-engineer.
- **CI's side-by-side test parts share two database roles.** test_roles_integration.py and test_metadata_bulk.py both
  call ensure_roles, which sets passwords on the server-wide roles trackledger_api and trackledger_worker, with different
  values. scripts/test-backend-in-parts.py can put them in different parts, so CI could fail now and then. Found by
  reading, not reproduced. Keeping both files in one part would fix it. Looks like specified work.
- **A duplicate group whose kept copy has gone is never asked about again.** If only Not wanted answers remain, the
  group is listed as decided. Nothing is removed, but only the simulation's held count shows it. It was so before 0.6.3.
- **The apply_decisions docstring promises a check that is not there.** It says a decision is refused when a file has
  changed since the review was loaded. Only the background keeper job checks that. Either the check or the docstring is
  wrong, which is a decision.
- **Remove duplicates and tidy cannot be skipped (ADR-0111).** An owner who means to leave some possible duplicates or
  tag problems alone will be pointed at them until they are settled, though everything else stays open. Needs the
  owner's view after using it.
- **A bulk accept asks the database several questions per group.** bulk_acceptable and _group_row in the duplicates code
  already did, and 0.6.3 adds one or two more. Accepting up to 20,000 groups in one request makes many thousands of
  queries. Not timed on a real library. Reading them together would fix it. Looks like specified work.
- **The Duplicates page does not show the results of a check when it finishes.** The page keeps its old figures and empty
  list until it is reopened or reloaded. DuplicatesPage.tsx watches the running job but reloads nothing when it ends. Seen
  in a browser during 0.6.3; the code is unchanged since 0.6.2. It matters more now that Continue leads there. Looks like
  specified work for frontend-developer.
- **`make verify` takes about 30 minutes because it runs the backend tests one at a time.** 2,729 tests took 29 minutes 35
  seconds on the owner's Mac on 2026-12-30, with the test process using about 20% of one core. CI had the same problem and
  now uses scripts/test-backend-in-parts.py, which runs four parts side by side, each with its own database: its last run took
  15 minutes against 20 to 30 before. The Makefile's verify-backend target could use the same script. Expected, not timed: 10
  to 15 minutes. It needs more Docker disk space while it runs, and the shared-roles item above should be fixed first or
  with it. The owner asked for this to be planned. Looks like specified work for devops-engineer.
- **The smoke test stops on a stack where a wider duplicate group has already been decided.** scripts/smoke-test.sh withdraws
  earlier decisions on the matching-files group only, and since 0.6.3 a wider group's answers settle it, so the bulk preview
  has nothing to apply. A new stack passes, and so does running it twice, so CI and the release are not affected. It would
  stop `make smoke` on a development stack that has been used by hand. Looks like specified work for devops-engineer.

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
