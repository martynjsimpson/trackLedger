# Active Release

Version: 0.3.10
Branch: release/trackledger-0.3.10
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

Make the catalogue and the app's other tables workable on a fifty-thousand-file library.
Six changes to how the owner reads and drives a table: search that finds a track when the
words come from different fields, sorting by clicking the column you are looking at,
columns you choose and keep, playback controls that read last instead of first, one
control that clears a filter row, and badges that never cut their label off. Every item
here is a defect or a friction the owner reported on 5 December 2026 against a product
that already works, and none of it changes what the application knows about a file.

Sequencing matters because four of the six touch the same table. WORK-033 is backend and
independent, so it can run at any point. WORK-032 comes before WORK-023 and WORK-034: it
extracts the shared sortable-header component those two then build on, and doing it after
either would mean teaching a second copy about configurable columns. WORK-036 comes last
of the frontend items, because its measured row-height criterion can only be checked
against the final table.

## Selected work items

### WORK-033 — Catalogue search matches all of the words, wherever each one appears
Source: REQ-029
Type: bug | Priority: high | Status: done
Searching for "Prince purple" returns nothing although the library holds several copies of
Purple Rain by Prince. The whole query string becomes one LIKE pattern matched separately
against artist, title, album and path, so two words only match where they sit adjacent
inside one field. Split on whitespace; require every term to match; match each term against
any of the four fields. Escape LIKE's own `%` and `_`, which are unescaped today, and bound
the number of terms. Single-term behaviour, including the existing case and Unicode-form
normalisation, must be provably unchanged. Backend only, no schema change. Full acceptance
criteria in `backlog.yml`.

### WORK-032 — Sort the catalogue by clicking a column header
Source: REQ-028
Type: improvement | Priority: medium | Status: done
Sorting already works but is only reachable from a dropdown above the table, so the field is
chosen in one place while being looked at in another. The jobs table already has the exact
interaction — click to sort, click again to reverse, new column starts descending, page
resets, direction arrow and `aria-sort` on the cell. Extract that helper into one shared
component and use it in both tables, removing the local copy. The existing "Sort by"
dropdown stays and must agree with the headers in both directions. Sorting remains
server-side. Goes first of the frontend items. Full acceptance criteria in `backlog.yml`.

### WORK-023 — Configurable catalogue columns
Source: REQ-020
Type: feature | Priority: medium | Status: done
The half of CAT-09 that can be specified without a product decision, carried since 0.3.1
and restated by the owner on 5 December. The table's eight columns are fixed; on a
fifty-thousand-file library the useful column depends entirely on what is being reviewed.
Add, remove and reorder, from an offerable set driven by what the catalogue actually holds
and covering the field groups the file detail panel already shows — metadata, format, audio
measured from the file, identity. The chosen set and its order persist client side, through
a refresh and a browser restart, not only the session. Today's columns and order are the
default, so a user who changes nothing sees exactly what they see now. Hiding a column must
never narrow a query, and must not disturb pagination, cross-page selection scope or exact
counts. Full acceptance criteria in `backlog.yml`.

### WORK-034 — Playback controls read last in a catalogue row and sit inline in the drawers
Source: REQ-031
Type: improvement | Priority: medium | Status: done
The play and add-to-queue pair leads every catalogue row in a Playback column before Artist,
so a row reads as its actions before its content, and in the two drawers the same pair sits
on a line of its own. Move the column to last, after State, keeping every other column in
its current relative order, and inline the pair with the text it belongs to in the group and
file detail drawers. Row height is a measured criterion, not a mechanism: no greater than
today at 1440, 1024, 768 and 390 pixels, measured and recorded. Whether that comes from
smaller controls or deliberate row sizing is the implementer's call. Every WORK-003 behaviour
survives — no navigation, selection or drawer opening as a side effect, and identity still
resolved on catalogue file ID. Full acceptance criteria in `backlog.yml`.

### WORK-035 — One control returns a table's filters to unfiltered
Source: REQ-032
Type: improvement | Priority: medium | Status: done
Four filter rows, not one: the catalogue, the duplicate groups table, the duplicate pairs
table, and the jobs table, whose filter set changes with the mode shown. Each gets a reset
placed last among that row's filter controls. The real work is in the jobs row, whose
`NativeSelect`s are uncontrolled and would keep displaying the old option after a reset; they
become controlled here. Sorting, column configuration and any cross-page selection are not
filters and must survive a reset. Full acceptance criteria in `backlog.yml`.

### WORK-036 — A badge shows its whole label at every window width
Source: REQ-033
Type: improvement | Priority: medium | Status: done
Twenty-eight badges across nine files clip their labels inside narrow flex parents, because
Mantine's own Badge sets nowrap with hidden overflow and an ellipsis and the frontend has no
stylesheets of its own. Answer it once in the central theme in `main.tsx`, which already
overrides Drawer and Modal, rather than at twenty-eight call sites. Two criteria constrain
the answer and they pull against each other deliberately: every badge renders its full label
at 1440, 1024, 768 and 390 pixels, and no table's row height increases as a result. No label
may be shortened, abbreviated or replaced by a tooltip. `StateBadge` must keep both halves of
ADR-0026's guarantee — distinct glyph and full text — so a state survives into a pasted
screenshot. Goes last of the frontend items. Full acceptance criteria in `backlog.yml`.

## Decisions

- **The sortable-header helper becomes one shared component, and the local copy in
  `JobsPage.tsx` is removed rather than left beside it.** Two copies of an interaction this
  specific will drift, and WORK-023 is adding configurable columns to the same table in this
  release — a second copy would have to be taught about them too.
- **Catalogue search requires every term and matches each term against any field.** Not
  any-term, which would loosen search into noise, and not phrase matching, which is what it
  does today and what fails. A term from the artist plus a term from the title finds the
  file; a query with one term that matches nothing returns nothing.
- **LIKE escaping is fixed in WORK-033 rather than carried forward.** `%` and `_` are
  unescaped in the same expression being changed. It is a pre-existing hazard, it is one
  line, and leaving it would mean touching this code twice.
- **WORK-033's priority is high, raised from the medium it was captured at.** A defect
  against a P0 requirement whose failure mode actively misleads — an empty result reads as an
  empty library — and the fix is small and contained.
- **Column configuration is stored client side, not server side.** The owner asked for
  persistence beyond the session; a per-user server-side preference store is a larger
  decision this release does not need to take, and client-side storage delivers what was
  asked. It does not follow the owner to another browser or device, which is stated as out of
  scope below rather than left to be discovered.
- **The filter reset goes last among each row's filter controls, not rightmost in the row.**
  On the catalogue the two rightmost controls are the sort-direction button and "Select all
  matching", which are actions rather than filters. "Last of the filters" holds on all four
  rows; "rightmost in the row" would put the reset in a different relative position on each,
  which defeats the consistency being asked for.
- **Row height is a measured criterion in WORK-034 and WORK-036, and the mechanism is the
  implementer's.** The controls are default-size ActionIcons at roughly 28px and that is what
  sets the catalogue row height today, so moving a column changes reading order and not
  height. Stating the number rather than the method is what stops the two items fighting:
  WORK-036's obvious fix is to let labels wrap, which makes rows taller, and WORK-034 exists
  to make them shorter.
- **WORK-036 stays an improvement and cites ADR-0026, not PRD §7.** "Status is never conveyed
  by colour alone" is not in the PRD — §7's accessibility section sets no compliance target
  at all — and the requirement actually lives in ADR-0026 and in the `StateBadge`,
  `DockedPlayer` and `mediaState` docstrings. The capture's note said this call belonged to
  refinement; this is it.
- **The existing "Sort by" dropdown is kept and must stay in agreement with the headers.**
  Whether it is eventually removed is a separate question and is not decided here.

## Decisions needed

- **Nothing blocks implementation.** Every open question the captures raised has been
  answered above or converted into a measured criterion.
- **principal-architect must be consulted before WORK-023 and WORK-036 begin**, as recorded
  under Required agents. Neither is a blocker: both are patterns to agree, not facts to
  discover.
- **REQ-020's other half is still unanswered and is not part of this release.** A cross-page
  catalogue selection can be made but nothing can be done with it, and in a read-only product
  the only candidate operations already exist as bulk review or arrive with 0.4's proposals.
  The question — what a cross-page selection should actually perform — is the owner's, it is
  at the end of REQ-020's `Summary:`, and WORK-023 proceeds regardless of the answer.

## Out of scope

- Column configuration following the owner to another browser, another device or another
  session on a cleared browser. It is stored client side only.
- The bulk-operations half of CAT-09. A cross-page catalogue selection still performs nothing
  it cannot perform today; only which columns are shown and how they are sorted changes.
- Removing the catalogue's existing "Sort by" dropdown and direction toggle. Click-to-sort is
  added alongside them and the two stay in agreement.

## Required agents

- **backend-developer** — WORK-033 alone: the search condition, its term splitting, its LIKE
  escaping and its bound. No other item has backend work and there is no schema change in
  this release.
- **frontend-developer** — WORK-032 the shared sortable header, WORK-023 the configurable
  columns and their client-side persistence, WORK-034 the control placement, WORK-035 the
  four filter resets and the controlled jobs selects, WORK-036 the theme-level badge answer.
  Five of the six items, which is why the sequencing above is stated rather than implied.
- **test-engineer** — every item. Specifically: the cross-field match, all-terms-required,
  escaping and unchanged-single-term cases on WORK-033; the repeat-click reversal, page reset,
  `aria-sort` value and unchanged jobs table on WORK-032; the hidden-column sort and the
  selection-survives-reconfiguration cases on WORK-023; the no-side-effect activation and the
  two-rows-one-recording identity case on WORK-034; a reset on each of the four rows plus the
  controlled selects and the selection-survives-reset case on WORK-035; and the full-label
  assertion across every `StateBadge` state on WORK-036.
- **principal-architect** — consulted before two items start, both on the `consult_before`
  trigger for a new cross-cutting pattern. WORK-023 introduces the project's first persisted
  client-side user preference, which is a pattern every later preference will copy. WORK-036
  introduces the first app-wide component override in the central theme beyond the two
  structural ones already there. Neither is a data-model change and neither adds a dependency;
  the consultation is about the shape, not about permission.
- **devops-engineer** — not required. No workflow, Compose file, Makefile or environment
  variable changes in this release.

## Verification bar

`<testing.policy_document>` is `CONTRIBUTING.md`, and its Definition of done applies to every
item in full: `make verify` passes and was actually run, tests cover the new behaviour
including its failure paths, documentation and `.env.example` match the code, `CHANGELOG.md`
carries the release entry, this section records what was actually verified as executed
results rather than impressions, and no secrets, credentials or real music are committed. No
item in this release changes the schema, so the migration round-trip is not applicable — and
that absence is itself to be confirmed rather than assumed, by `alembic check` reporting no
new upgrade operations at the end of the release. Per item, additionally:

- **WORK-033** — Backend tests, against a real database, prove each of: an artist term plus a
  title term finds the file; an artist term plus an album term finds it; a path-only term plus
  a tag-only term finds it; one matching and one non-matching term returns nothing; term order
  and repeated whitespace change nothing. A test asserts a single-term search returns exactly
  what it returns today, so the normalisation behaviour is pinned rather than trusted. A query
  containing `%` or `_` searches for those characters. The term bound is tested at its limit.
  An artist or album browse drill-down combined with a multi-term search is tested, since that
  path shares the query builder. The reported numbers must include the test count added.
- **WORK-032** — Frontend tests prove the first click sorts, the repeat click reverses, a
  newly chosen column starts descending, the page resets to 1, and the header cell's
  `aria-sort` carries the right value in each state. A test proves the jobs table's behaviour
  is unchanged by the extraction — this is the regression the shared component risks. A test
  proves the dropdown and the headers agree in both directions. A column the server cannot
  sort on is not clickable.
- **WORK-023** — A test proves sorting and filtering still work on a column that is currently
  hidden, so hiding never silently narrows a query. A test proves a cross-page selection
  survives a column reconfiguration with its scope and count intact. A test proves the default
  configuration is today's columns in today's order. A test proves the last column cannot be
  removed. The persisted configuration is shown to survive a reload in a test rather than by
  inspection. A column whose value is unavailable, not applicable, not analysed or malformed
  renders that state distinctly, per CAT-04.
- **WORK-034** — Catalogue row height is **measured** at 1440, 1024, 768 and 390 pixels,
  before and after, and both numbers are recorded here. A description of the improvement is
  not acceptance. Frontend tests prove the Playback column is last, that activating a control
  neither navigates, selects, toggles a checkbox nor opens a drawer, that two rows for the
  same recording never both light up, and that the drawer controls are inline. The existing
  WORK-003 tests pass unmodified, or each modification is justified here.
- **WORK-035** — A reset is exercised on each of the four rows, including the jobs row in each
  of its modes and its history-only Finished since filter. A test proves the jobs selects
  display their unfiltered option after a reset, which is the case that would silently look
  broken. A test proves a cross-page selection and the current sort survive a reset. The reset
  is inert when nothing is filtered.
- **WORK-036** — Every badge's rendered label is checked against its full label at 1440, 1024,
  768 and 390 pixels, with the longest labels named in REQ-033 — "Automatically matched", "you
  judged: <verdict>", "changed since reviewed" and "Degraded" — checked by name. Row heights
  for the catalogue, duplicate groups, duplicate pairs and jobs tables are **measured** at
  those widths and recorded here, proving no increase. A test asserts the rendered text equals
  the full label for every state `StateBadge` can show. Any named per-context exception is
  stated here with its reason.

## Verification results — measured geometry

How these numbers were obtained. "Before" is a `git worktree` at the release base
`46bb2d6` (its `package.json` reads 0.3.9), served by Vite on `localhost:5173` with `/api`
proxied to the running dev stack. "After" is that same dev stack's web container, built
from this branch, on `127.0.0.1:8080`. Both therefore ran against one PostgreSQL instance,
the same 50 `fixtures/music` files and the same account, so only the frontend differs. Every
pair below was taken in a single pass with one script reading
`getBoundingClientRect()` / `offsetHeight`, at emulated widths confirmed by reading
`window.innerWidth` and `documentElement.clientWidth` on each measurement rather than
trusting the emulator. The 390 px case needs the mobile preset applied before 390x844, or
the emulator silently reports a wider viewport. The before worktree's `vite.config.ts` had
`server.proxy['/api'].changeOrigin` flipped to `false` so the backend's `Origin == Host`
CSRF check would accept a proxied login; that touches the dev proxy only and nothing that
renders.

Maximum row height in pixels, before → after:

| Width | Catalogue | Duplicate groups | Jobs |
| ----- | --------- | ---------------- | ---- |
| 1440  | 43 → 43   | 56 → 56          | 58 → 58 |
| 1024  | 56 → 56   | 76 → 76          | 145 → 145 |
| 768   | 56 → 56   | 76 → 76          | 145 → 145 |
| 390   | 56 → 56   | 76 → 76          | 145 → 145 |

No row in any of the three tables grew at any width; every figure is identical to its
baseline. Duplicate pairs are cards rather than table rows, so the comparable figure is the
page's `scrollHeight` with the Candidates view selected, before → after: 1440 7640 → 7640,
1024 7913 → 7961, 768 12761 → 12761, 390 14210 → 14117. The 25 candidate cards' individual
heights are identical before and after at 1440, 1024 and 768.

Badges whose label or root overflows its box — the programmatic test for "no ellipsis and no
clipped overflow", `label.scrollWidth > label.clientWidth + 1 || root.scrollWidth >
root.clientWidth + 1` — before → after:

| Width | Catalogue | Duplicate groups | Jobs | Candidate pair cards |
| ----- | --------- | ---------------- | ---- | -------------------- |
| 1440  | 7/52 → 0  | 0/9 → 0          | 4/4 → 0 | 0/25 → 0 |
| 1024  | 10/52 → 0 | 0/9 → 0          | 4/4 → 0 | 0/25 → 0 |
| 768   | 10/52 → 0 | 0/9 → 0          | 4/4 → 0 | 0/25 → 0 |
| 390   | 10/52 → 0 | 0/9 → 0          | 4/4 → 0 | 20/25 → 0 |

The clipped labels in the baseline were `unsupported`, `lossless` and `malformed` in the
catalogue and `succeeded` in jobs. Not one badge clips anywhere after the change, which is
WORK-036's acceptance criterion met as a measurement rather than as a description.

At 390 the candidates page is 93 px **shorter** after the change, not taller. Five cards
drop 19 px each (one 485 → 466, four 522 → 503) because a badge that was being squeezed and
clipped now takes its natural single-line width, and the text beside it stops wrapping an
extra line. Removing the clipping therefore reduced height rather than adding any.

One measured increase, and it is not WORK-036's. At 1024 the candidates page grew 48 px.
Located precisely: the candidates filter bar, a `Group` of height 55 → 103, because
WORK-035's new "Reset filters" button no longer fits on one line at that width and wraps the
bar to a second row. The 25 card heights at 1024 are byte-identical before and after, and
everything above the filter bar — header, stat tiles, segmented control — is unchanged to
the pixel. At 768 and 390 the bar already wraps in both builds (103 → 103 and 170 → 170), so
the button costs nothing there; at 1440 it fits on the single row (55 → 55). This is the
expected cost of a new control, not a regression in badge layout.

WORK-034's column order was confirmed in the browser rather than inferred. Before, the
catalogue headers read Playback, Artist, Title, Album, Format, Time, Rate, Size, State.
After, they read Artist, Title, Album, Format, Time, Rate, Size, State, Playback — Playback
last, as the item requires.

Limitations, stated rather than papered over:

- These numbers cannot come from the test suite and were never going to.
  `frontend/vitest.config.ts` sets `environment: 'node'` with jsdom as a per-file opt-in, and
  jsdom performs no layout — `frontend/tests/playback/player.test.tsx` has to stub
  `getBoundingClientRect` with a literal `DOMRect` for exactly this reason. Geometry is
  therefore verified in a real browser and recorded here; the frontend tests assert label
  text, not pixels. Adding a browser-driven test runner would have meant a new dependency
  and CI work by a role this release does not require, so it was not done.
- The fixture library produces the badge states `unsupported`, `lossless`, `malformed`,
  `succeeded`, `not reviewed`, `N decided`, `Identical audio`, `Identical files`,
  `Identical when decoded`, `suggested`, `competing values`, `Probably the same recording`,
  `Related` and `Similar tags`. It does **not** produce `Automatically matched`,
  `you judged: <verdict>`, `changed since reviewed` or `Degraded` — the four longest labels
  REQ-033 names, which need pair and file states these 50 files do not reach. Those four
  were therefore **not** verified in the browser, only by the frontend test that asserts
  rendered text equals the full label for every state `StateBadge` can show. Confirming them
  visually needs fixtures that reach those states, which is a fixture gap rather than a
  defect in this work.

## Verification results — executed tests

`make verify` was run in full and exited 0. It covers backend, frontend lint, typecheck,
tests and the production build, and Compose. Not covered by it, and not run: the container
stack smoke test (`make stack` then `make smoke`), which the target itself names as outside
its scope.

- **Backend: 1086 passed, 0 skipped**, up 98 from the 988 at the release base. WORK-033's
  cross-field cases were proven against a real PostgreSQL instance rather than a double, so
  the `LIKE ... ESCAPE` behaviour that the change turns on is exercised by the database that
  will run it.
- **Frontend: 228 passed across 19 files**, up 131 from 97 across 12. Re-run independently of
  the agent that wrote them, at the committed tree, with the same result.
- **`alembic check` reports "No new upgrade operations detected."** No item in this release
  changes the schema, and that absence is now confirmed rather than assumed, which is what
  the bar above asks for.

The single most consequential change in the test work is not one of the 131. The harness at
`frontend/tests/support/app.tsx` mounted `MantineProvider` with no `theme` prop while its own
docstring claimed to supply "a provider stack matching main.tsx", so every theme override in
the application had been shipping untested, and a WORK-036 test written against that harness
would have passed over an unthemed badge and proved nothing. The harness now imports the same
`theme` module the app does. This was verified to be load-bearing rather than cosmetic:
removing the prop again fails five badge tests while the pre-existing 97 continue to pass.
Those 97 also passed unmodified immediately after the change, so the `Drawer` and `Modal`
overrides came under test without any of them needing adjustment.

Two WORK-034 criteria could not be tested as written, and were not quietly marked passing.
"Activating a control neither navigates, selects, toggles a checkbox nor opens a drawer"
names a checkbox the catalogue does not have — there is no row-selection control in that
table — so the equivalent was covered in the group review drawer, where play, Enter and Add
change no radio choice and issue no POST. Navigation, selection and drawer-opening were all
tested directly. WORK-023's "hiding never silently narrows a query" was tested through the
request parameters and the query key, and by the absence of any request when columns change,
rather than through a column the server cannot sort on, because the registry cannot offer
one — that case is unreachable by construction rather than untested.

## Blockers

None. No item depends on an unrun spike, an owner check, or anything outside the repository.
The three requests raised at this release's planning — REQ-034, REQ-035 and REQ-036 — are
open questions for the owner and block nothing selected here.

## Deferred items for PM

Raised during the 0.3.10 architect consultation. Each is out of this release's scope and
was deliberately not absorbed. Detail is recorded here so it can be triaged without this
session.

- **The Identity column group is only partly deliverable, and WORK-023's criterion
  overstates it.** WORK-023 requires the offerable column set to cover the four field
  groups the file detail panel shows. Metadata, Format and "Audio, measured from the file"
  are all available from the `/files` list payload. Identity is not: `FileDetailDrawer.tsx`
  shows SHA-256, metadata format (`tag_versions`), first seen, revision count and reader
  version, but `frontend/src/api.ts` has `FileDetail extends CatalogueFile` adding
  `first_seen_at`, `tag_versions`, `raw_frames` and `artwork` — only `sha256` is on
  `CatalogueFile`. Offering the rest as columns needs the list response widened, which is
  backend work on a 50,000-row payload and is excluded by this release's own Required
  agents section ("no other item has backend work"). **WORK-023 therefore ships Identity as
  SHA-256, path and state.** A separate item should decide whether `/files` carries the
  rest; it has a payload-size cost worth weighing on its own, and it is the one finding
  here that changes what "done" means for a selected item.
- **WORK-023's "a field the scanner records becomes offerable without a UI change listing
  it by hand" is not literally satisfiable.** A column needs a label, width, formatter,
  CAT-04 unavailable-value treatment and ADR-0015 codec context, none of which is derivable
  from the payload. It has been implemented as a compile-time exhaustiveness check instead:
  the registry is keyed on the payload's own field names, so adding a field to
  `CatalogueFile` fails `tsc` — and therefore `make verify` — until the registry declares
  how to show it. Suggested rewording, for the PM rather than the coordinator: "a field
  added to the API payload fails type-checking until the column registry declares how to
  show it", which is testable where the present wording is not.
- **Two ad-hoc `localStorage` call sites were deliberately left alone.**
  `frontend/src/components/RecordingRulePanel.tsx:18` (`recordingReviewJob`) and
  `frontend/src/pages/DuplicatesPage.tsx:189` (`keeperBatch`) use bare unnamespaced keys with
  no version and no validation on read. They are not preferences — they are in-flight job
  handles with a different failure mode and a different correct recovery, so ADR-0027 does
  not govern them. Renaming the keys now would lose the handle: anyone upgrading to 0.3.10
  with a keeper batch or recording review in flight would find its progress panel gone, for
  no benefit in this release. Doing it properly means a dual read — read the old key, write
  the new, delete the old — plus a test per site, and it would drag WORK-023's diff into the
  duplicates workflow, which this release does not otherwise touch. Suggested shape: bring
  both under `trackledger:job:<name>` with a one-release dual read, add validation on read,
  and remove the dual read in the following release.
- **Pre-existing test gap: nothing exercises the `Drawer` and `Modal` theme overrides.** The
  footer-offset behaviour in `frontend/src/main.tsx` has never been under test, because
  `frontend/tests/support/app.tsx` mounted `MantineProvider` with no `theme` prop while
  claiming in its own docstring to match `main.tsx`. WORK-036 makes these testable by
  exporting the theme and having the harness import it, and the harness docstring becomes
  true for the first time — but WORK-036 does not add those tests, which would be scope
  creep. Belongs in `docs/TEST_DEBT.md`, which is test-engineer's to write; recorded here so
  it reads as a known remaining gap rather than something 0.3.10 closed.
- **In scope and proceeding, but not acknowledged in the recorded decisions: WORK-032
  changes the catalogue "Sort by" dropdown's behaviour.** Today
  `onChange={(value) => setSort(value ?? 'path')}` neither resets the page nor touches
  direction, so a user on page 40 of a path sort who picks "Artist" lands on page 40 of an
  artist sort. Making the dropdown and the headers agree — which the release requires —
  means the dropdown adopts the header's transition rule: a newly chosen column starts
  descending and the page resets to 1. The alternative is two different semantics and
  "agree" shrinking to "display the same active column". The former was taken, as one rule
  rather than two. This is a visible behaviour change rather than a pure extraction, so it
  needs a `CHANGELOG.md` line of its own and is noted here for the PM.
- **Fixture gap: four of the badge states REQ-033 names cannot be reached by the fixture
  library.** WORK-036's verification bar names "Automatically matched", "you judged:
  <verdict>", "changed since reviewed" and "Degraded" as the longest labels to check by
  name. The 50 files in `fixtures/music` produce fourteen other badge states but none of
  these four: they need duplicate pairs that have been auto-matched or hand-judged, a file
  whose review has gone stale, and a degraded-quality verdict. They were verified by a
  frontend test asserting rendered text equals the full label for every state `StateBadge`
  can show, which is the stronger check for text, but no one has seen them laid out at 390
  pixels — and the one genuine clipping this release fixed only showed up as a measurement
  at 390. A fixture set, or a seeded review state, that reaches those four states would let
  the visual check actually cover the labels the requirement singles out. Fixtures are
  test-engineer's to own; recorded here because it is a gap in what the release could
  verify, not in what it built.
