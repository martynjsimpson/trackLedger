# Requests

Human-facing intake — ideas, bugs, annoyances, improvements, security concerns, docs gaps,
tech debt. Requests may be rough; they don't need to be implementation-ready.

Status here tracks the ask, not delivery — detailed progress lives in `backlog.yml` and
`active-release.md`.

| Status | Meaning |
|---|---|
| `inbox` | Captured, not yet reviewed. |
| `needs-refinement` | Needs clarification, scoping, or splitting before work items exist. |
| `refined` | Work items exist; none are yet selected for delivery. |
| `in-active-release` | A derived work item is selected in `active-release.md`. |
| `partially-done` | Some outcome shipped; meaningful scope remains. Reviewed every planning session — file under `## Refined requests`, and record what's left in `Notes:`. |
| `done` | The ask is satisfied. |
| `blocked` | Needs a `Blocked on:` field naming the dependency. Reviewed every planning session. |
| `deferred` | Parked, no specific dependency. Reviewed only via `/work-review-deferred`. |
| `rejected` / `duplicate` | Whichever fits. |

Valid `Type:` values: feature, bug, improvement, maintenance, chore, spike
Valid `Priority:` values: critical, high, medium, low

Each request is an H3 heading with its ID, followed by plain `Key: value` lines — not
bullets, not a table, not YAML. Do not invent additional fields.

```text
### REQ-001
Request ID: REQ-001
Title: <short title>
Type: <type>
Status: <status>
Priority: <priority>
Summary: <one or more sentences describing the ask>
Notes: <optional>
Work items: <backlog item IDs once they exist>
Source: <where the request came from>
Done in: <version, or SPIKE: <ITEM-ID> — only when done or partially-done>
Blocked on: <named dependency — only when blocked>
Parked since: <version or date it first stalled — only while parked>
Reviewed: <count> — last <version>, <why it is still open> (replaced each review, never appended)
```

`Title:` and `Summary:` are written for a person who has not read the code. State the
effect, not the mechanism; put rule ids, paths and symbol names in `Notes:`; and where the
request asks the human a question, end the `Summary:` with it.

Once `Reviewed:` reaches 5, the next planning session stops restating the item and asks for
a decision — do it, reject it, or park it against a named trigger.

---

## Inbox / needs refinement

### REQ-034
Request ID: REQ-034
Title: Two people, or two agents, running the tests at once corrupt each other's run
Type: improvement
Status: needs-refinement
Priority: medium
Summary: Running the test suite twice at the same time against the same machine makes both runs fail, with a scatter of unrelated integration errors rather than anything that says "something else is already running". It cost an hour during the 0.3.5 release, where the natural reading of the failures was that the change under test had broken something. It is not only an agent problem: two people on one machine, or one person running the suite while an editor's test runner does the same, hit it identically, and an unattended planning-and-delivery loop driving sessions concurrently would hit it every time. Three ways out were identified, and they differ by about an order of magnitude in both effort and effect — give each run its own schema or database so concurrent runs simply work; take an advisory lock so the second run waits instead of interleaving; or detect another run and fail loudly with an explanation, which is the cheapest and would have saved the hour on its own. Which of those three should we build?
Notes: Mechanism, for whoever picks it up. backend/tests resets the public schema to get a clean database (`_reset_schema` in conftest.py), so two concurrent runs will always corrupt each other — the observed symptom was `UniqueViolation on pg_type_typname_nsp_index ... alembic_version` with two `make verify` runs and a separate pytest invocation live at once, producing 58 failures and 54 errors unrelated to any change under test. Nothing warns and nothing prevents it. Related to WORK-024 in subject but not in scope: that item made `make verify` meaningful when run once, and said nothing about running it twice, and it should not be stretched to cover this. Raised as a decision rather than refined straight into a work item because the 0.3.5 release coordinator judged the choice between the three approaches a genuine one for the owner, and a recommendation is on the record alongside it: the loud failure is the cheapest and recovers most of the cost, while a per-run database is the only option that makes concurrency actually work and would be needed before `/work-crunch` could be used. The mechanism itself is principal-architect's to specify once the ambition is chosen.
Work items: none yet
Source: docs/work/active-release.md 0.3.5 deferred item "Integration tests share one development database and cannot be run concurrently"
Parked since: 0.3.9
Reviewed: 0 — last 0.3.9, raised at closeout of 0.3.5's deferred items and waiting on the choice of approach asked at the end of the Summary.

### REQ-035
Request ID: REQ-035
Title: Nothing can update CONTRIBUTING.md, because no agent owns it
Type: maintenance
Status: needs-refinement
Priority: medium
Summary: CONTRIBUTING.md is the document this project nominates as its testing and verification policy, and four of the six agents are told to read it — but none of them owns it, so no agent is permitted to change it. The first piece of work to need that has already arrived: a note about how the test harness behaves is specified, agreed and has nowhere to be written, so it is sitting blocked on a question about the roster rather than on anything technical. The same gap covers the other documents at the repository root that no agent claims — SECURITY.md and NOTICE among them, though CHANGELOG.md and VERSION are written by the release coordinator and are not affected. Which agent should own CONTRIBUTING.md, and should the other unowned root documents go to the same one?
Notes: Established by reading the roster in docs/work/project.yml rather than inferred. The `owns` lists cover docs/PRD.md, the two docs/FEAT_ briefs, README.md and docs/work (product-manager); docs/TECHNICAL_ARCHITECTURE.md, docs/adr and docs/spikes (principal-architect); backend minus backend/tests; frontend minus its tests; backend/tests, frontend/tests, vitest.config.ts, fixtures and docs/TEST_DEBT.md (test-engineer); and the repo-level infrastructure files (devops-engineer). CONTRIBUTING.md appears in four agents' `reads` lists and in no agent's `owns`. docs/archive is also unowned, but deliberately and for a stated reason — it is frozen history and the one thing that must never happen to it is a write — which is why that case does not generalise. This cannot be fixed from inside a planning session: the roster is a manifest fact and the work model forbids editing project.yml as a side effect of anything else, so the change is `/work-init --repair` once the owner has decided. WORK-029 is blocked on this and is the concrete cost of leaving it open; it is a low-priority chore, so the cost today is small, but the next policy change to CONTRIBUTING.md hits the same wall.
Work items: none yet
Source: product-manager, during the 0.3.9 planning session
Parked since: 0.3.9
Reviewed: 0 — last 0.3.9, raised this session and waiting on the ownership decision asked at the end of the Summary.

### REQ-036
Request ID: REQ-036
Title: Release branches are named one way in practice and another way in the configuration
Type: chore
Status: needs-refinement
Priority: low
Summary: The last four releases were cut on branches named `0.3.6`, `0.3.7`, `0.3.8` and `0.3.9`, while the release tooling produces `release/trackledger-<version>` and 0.3.5 used exactly that. So the next release will create a branch in a shape the previous four did not use, and anyone reading the branch list will find two conventions with no way to tell which is current. Nothing breaks either way — the tag, not the branch, is what the release pipeline watches — so this is about the repository being legible rather than about a failure. Should the project adopt the tooling's `release/trackledger-<version>` form, or is the short version-only name the one to keep?
Notes: Raised by the 0.3.5 release coordinator while reconciling the work files, as a thing to decide alongside the four unrepresented releases. Worth knowing before answering: the short form is what the owner has actually been using, and the long form is what the release command generates and cannot be configured away from the project side — docs/work/project.yml carries no branch-name template, only `delete_branch`, so adopting the short form means renaming each release branch by hand or asking for a template field in the tooling. Keeping the long form costs nothing and makes the next four releases consistent with 0.3.5 and with the documentation; adopting the short form matches recent practice and is what the branch list mostly shows today. Either answer is cheap to apply going forward and neither is worth rewriting history for: existing branches are kept rather than deleted on this project, so both shapes will remain visible whichever is chosen.
Work items: none yet
Source: docs/work/active-release.md, release coordinator's reconciliation note of 5 December 2026
Parked since: 0.3.9
Reviewed: 0 — last 0.3.9, raised at closeout and waiting on the naming decision asked at the end of the Summary.

### REQ-037
Request ID: REQ-037
Title: Settle the outstanding test debt and retire the list that records it
Type: maintenance
Status: inbox
Priority: medium
Summary: The project keeps a standing list of tests it knows it has not written, and that list has become a place things are added to rather than taken off. The ask is to go through it once and decide, entry by entry, which of those tests would actually catch something worth catching and which only exist because they were easy to name — then write the ones that earn their place and drop the rest with the decision recorded. Once that is done the list itself goes: the owner has approved deleting the file outright, so there is no need to keep an emptied copy in the archive. The point is to end the habit of deferring a test by writing it down, not to clear a backlog for its own sake.
Notes: The list is docs/TEST_DEBT.md, 517 lines and 39 entries ranked P0/P1/P2 — a scheme that is its own and deliberately not mirrored in the work model's priorities. Retiring it is not just a file deletion: it is named as an owned path in docs/work/project.yml, referenced by all six generated agent files under .claude/agents, cited by name in docs/adr/0012, in docs/work/active-release.md and in three backend test modules (test_long_fingerprint.py, test_jobs_integration.py, test_compose_safety.py), so clearing those references is part of this request. The owner expects to handle the agent briefs by removing the path from docs/work/project.yml and re-running /work-init, which regenerates .claude/agents from the manifest; the ADR, the active-release note and the three backend comments are not generated and need editing by hand, and docs/adr/0012 is a decision record, so the reference there may be better left as history than rewritten. Note also that the working tree already carries uncommitted frontend tests and an edit to docs/TEST_DEBT.md from the 0.3.10 branch, so some entries may already be addressed. On why the list exists at all, from the owner: it was a device for reaching a proof of concept quickly — agents were told to log a test there instead of stopping to write it, so that no single test could hold up the build-out. With a standing agent team that reason has gone, because the test engineer is expected to write whatever tests it judges normal and necessary as part of the work it does. That makes the list superfluous rather than merely overdue, which is why deleting it is acceptable and no retired copy needs keeping.
Work items: none yet
Source: human request (direct, via /work-capture), with the disposal decision and the file's original purpose given by the owner in the same conversation

---

## Refined requests

### REQ-020

Request ID: REQ-020
Title: Choose which catalogue columns you see, and act on a selection in bulk
Type: feature
Status: in-active-release
Priority: medium
Summary: CAT-09 asks for reusable combined filters, sorting, grouping and configurable columns, together with selecting all matching records across all pages and acting on them. Most of it shipped in 0.2 — filters, sorting, cross-page selection with exact scope and counts, and artist and album browsing with drill-down all work. Two parts never did. Configurable columns do not exist: the catalogue table has a fixed set of Artist, Title, Album, Format, Time, Rate, Size and State, and the user cannot add, remove or reorder them, which matters on a 50,000-file library where the useful column depends entirely on what is being reviewed. Bulk operations, as distinct from bulk review, also do not exist: a selection can be made across pages but nothing can be done to it. The columns half is now specified as WORK-023 and needs nothing further. The bulk-operations half cannot be: in a read-only product the only things that can be applied to a catalogue selection are duplicate review decisions, which already exist as bulk review, and from 0.4 the generation of proposals from a filtered set, which WORK-008 already covers. So — which operation should a cross-page catalogue selection actually perform that it cannot today?
Notes: Recorded as unbuilt in two places: docs/archive/PROGRESS.md states "configurable columns and bulk operations (as opposed to bulk review) are still unbuilt", and docs/archive/RELEASE_0.2_PLAN.md lists CAT-09's configurable columns under "Not done, and not claimed". Honest provenance: this requirement was missed by the /work-ingest verification pass, which classified PRD §5.1 as built from the presence of a working catalogue without reading the project's own record of what 0.2 did not finish. Priority lowered from high to medium at refinement, against the PRD's P0 label: the request's own note flags that the label and the actual urgency disagree, and the evidence supports the note — three releases have shipped without this blocking anything, and the missing half is a usability improvement on a library that is already reviewable. Raise it back if column choice is in practice what makes a 50,000-file review session workable. Kept at needs-refinement rather than refined because the bulk-operations half is a real product question, asked at the end of the Summary; WORK-023 can proceed regardless of the answer. Restated as a direct human request on 2026-12-05, which added two specifics the item does not currently pin down: the offerable set should cover any metadata, format, "Audio, measured from the file" or Identity field — the field groups the UI already shows per file — and the chosen set and its order should be stored client side rather than only for the session. Click-to-sort column headers were asked for in the same breath and are captured separately as REQ-028, since sorting itself already works. Refined further on 2026-12-05: the two specifics the owner added — the offerable set covering the file detail panel's own field groups, and client-side rather than session-only persistence — are now explicit acceptance criteria on WORK-023 rather than only prose here. Parked since and Reviewed are kept while the request is in a release, because the half that is parked is the unanswered question, not the work item.
Work items: WORK-023
Source: docs/PRD.md §5.1 CAT-09
Parked since: 0.3.1
Reviewed: 1 — last 0.3.9, the columns half is selected as WORK-023 in the proposed release; the bulk-operations question at the end of the Summary is still unanswered and is what keeps the ask open.

### REQ-026

Request ID: REQ-026
Title: Review completed duplicate groups while analysis continues
Type: improvement
Status: refined
Priority: medium
Summary: Let the owner review a duplicate group and its suggested keeper as soon as the evidence needed for that group is ready. Show which results are ready while analysis continues elsewhere in the library.
Notes: Preserve review decisions if later evidence changes a group. Review records the owner's intent and leaves the source files in place. Refined on 2026-12-05 as a spike rather than directly into feature work, because the obstacle turned out to be the shape of the analysis run rather than a guard that can be lifted. Nothing in backend/trackledger/api/duplicate_routes.py blocks reading groups while a run is in flight, so the ask looked small — but backend/trackledger/analysis/engine.py computes evidence in stage 3 and only groups the transitive equality relations in stage 4, so no group exists at all until the evidence stage has finished for the whole library. Transitivity is the deeper problem: a group cannot honestly be called complete while evidence is still arriving, since a file analysed later can join it and change which copy should be kept. That makes "which results are ready" a question about the run's structure, which is principal-architect's to answer, and the answer may be that per-group readiness is not truthfully available. WORK-030 establishes that before any interface work is specified.
Work items: WORK-030
Source: human request (direct)

### REQ-027

Request ID: REQ-027
Title: See how hard each container is working, to spot bottlenecks and stuck jobs
Type: feature
Status: refined
Priority: low
Summary: Show per-container CPU and memory usage in the UI, as part of the System status pane under Settings, covering each service in the stack separately — the job/worker container, the database, the API, and the others. Two things motivate it. First, finding bottlenecks: when the app feels slow it is not currently possible to tell from the UI which part of the stack is the constraint. Second, reassurance that a long-running job is progressing rather than hung — if the relevant container's CPU is high, the job is working, and the owner does not have to decide between waiting and restarting it.
Notes: Explicitly a nice-to-have, not urgent and not critical. The System status pane is named as the intended home rather than a new page. Refined on 2026-12-05 as a spike, WORK-031. PRD.md is silent on per-container resource metrics, so this is new scope rather than an unbuilt requirement, and the owner asked for it directly — but the obvious implementation is not available to an implementer to choose. Reading per-container figures from the Docker API means mounting the Docker socket into a service, which is effectively root on the host, runs against PRD §7's least-privilege containers, and is a change to container capabilities that project.yml makes a principal-architect consult trigger. There is a route needing no privilege at all that the spike should price first: under cgroup v2 a container can read its own CPU and memory accounting from its own filesystem, and the workers already report heartbeats, so each TrackLedger service could report its own usage through a path that exists. That does not cover PostgreSQL, which is not our image, so a partial answer is the likely outcome and the spike should say what it would look like. Priority kept at low, matching the owner's "nice-to-have".
Work items: WORK-031
Source: human request (direct)

### REQ-028

Request ID: REQ-028
Title: Sort the catalogue by clicking a column header
Type: improvement
Status: in-active-release
Priority: medium
Summary: Clicking a column header in the catalogue table should sort by that column, and clicking it again should reverse the direction. Sorting already works, but the only way to reach it is the separate "Sort by" dropdown and direction toggle above the table, which means choosing a field in one place while looking at it in another.
Notes: The headers are currently plain, non-interactive cells in frontend/src/pages/CataloguePage.tsx. Sorting is server-side, so this is about how the existing sort is driven rather than new sorting behaviour. Asked for alongside configurable columns; that half is REQ-020, already specified as WORK-023. Priority set to medium to match REQ-020 — no urgency was stated either way. The pattern already exists in this codebase and the catalogue is the odd one out: the jobs table has click-to-sort headers, via a local header(key, label) helper in frontend/src/pages/JobsPage.tsx that wraps each Table.Th label in an UnstyledButton, toggles direction when the same column is clicked again, starts a newly chosen column descending, resets to page 1, appends a down or up arrow to the active column, and sets aria-sort on the cell so the accessible version is already solved there. Worth following rather than reinventing, and worth deciding whether the helper becomes shared. Noted after REQ-032's survey of the table filter rows turned it up, not from the original request. Refined on 2026-12-05 and selected. The open question the capture left — whether the JobsPage header helper becomes shared — is settled in WORK-032: it is extracted into a shared component and both tables use it. Two copies of an interaction this specific would drift, and WORK-023 is adding configurable columns to the same table in the same release, which a second copy would have to be taught about too.
Work items: WORK-032
Source: human request (direct)

### REQ-029

Request ID: REQ-029
Title: Catalogue search finds nothing when the words come from different fields
Type: bug
Status: in-active-release
Priority: high
Summary: Searching the catalogue for "Prince purple" returns no results, even though the library holds several copies of Purple Rain by Prince. Typing the artist and something from the title together is a natural way to find a specific track, and it currently finds nothing at all rather than fewer or worse matches. Searching for just "prince" or just "purple" does find them, so the data is there and reachable — it is the multi-word query that fails.
Notes: The search filter in backend/trackledger/api/catalogue_routes.py takes the entire query string as one substring and matches it against artist, title, album and path separately, so "prince purple" only matches if those two words appear next to each other inside a single one of those fields. Priority set to medium: no urgency was stated, and single-word search still works, but this is the main way into a 50,000-file library and a search that returns nothing looks like an empty library rather than a missed match. Refined on 2026-12-05. The diagnosis in this note was confirmed against the code: catalogue_routes.py:293-304 builds one LIKE pattern from the whole query string. Priority raised from medium to high at refinement — this is a defect against a P0 requirement (PRD §5.1 CAT-05, searchable catalogue), the fix is small and contained, and the failure mode actively misleads, since an empty result reads as an empty library. Decision recorded in WORK-033 so it is not re-litigated: split the query on whitespace and require every term to match, with each term matched against any of artist, title, album or path, so a term from the artist and a term from the title together still find the file. A pre-existing hazard in the same expression is fixed alongside it: LIKE's own `%` and `_` are not escaped today.
Work items: WORK-033
Source: human request (direct)

### REQ-031

Request ID: REQ-031
Title: Play and queue buttons crowd every row instead of sitting at the end
Type: improvement
Status: in-active-release
Priority: medium
Summary: The play and add-to-queue buttons currently take the leading position in the catalogue table, in a Playback column before Artist, which reads badly and costs vertical space in every row. They should move to the last column instead, so a row reads as its content first and its actions last. The same applies wherever else the pair appears: in the duplicate group drawer and the file detail drawer they sit on a line of their own, stacked above or below the text they belong to, which is the same wasted-height problem in a different shape - there they want to be inline with that text rather than on their own line. Vertical space matters here because the catalogue is how a 50,000-file library gets browsed, and taller rows mean fewer files on screen at once.
Notes: One shared component, frontend/src/components/FileControls.tsx, renders the pair in all four places, so the placement decision is per call site: CataloguePage.tsx (first Table.Td of Row, header "Playback" at w=90), GroupDetailDrawer.tsx (inside a Stack, under the path), FileDetailDrawer.tsx (inside a Stack, above the title) and DuplicatesPage.tsx (pair side). One observation worth recording so it is not assumed away: the buttons are default-size Mantine ActionIcons at roughly 28px, which is what sets the catalogue row height, so moving the column from first to last changes the reading order but not the height on its own - the height part may need the controls to be smaller or the row to be sized deliberately. Which of those to do is a refinement question, not settled here. Priority set to medium to match REQ-028, the other catalogue table interaction request; no urgency was stated. Refined on 2026-12-05 and selected. The open question the capture left — whether the height saving comes from smaller controls or from sizing the row deliberately — is deliberately still open in WORK-034, but it is no longer a question anyone has to answer in prose: the item carries a measured criterion instead, that catalogue row height is no greater than today at four widths, with the measurements recorded in the release verification. The mechanism is the implementer's call against that number. Sequenced after WORK-032, since both change the catalogue's header row.
Work items: WORK-034
Source: human request (direct)

### REQ-032

Request ID: REQ-032
Title: Clear all the filters on a table in one click
Type: improvement
Status: in-active-release
Priority: medium
Summary: Every table that has filters above it should offer a button that puts them all back to their unfiltered state, placed as the last item on the right of the filter row so it is in the same spot on every page. Today each filter has to be returned to its "any" or "all" option one at a time, and the catalogue has six controls to walk back, which is slow and makes it easy to leave one set and then misread the result as the whole library. There are four such filter rows, not one: the catalogue, the duplicate groups table, the duplicate pairs table, and the jobs table, whose filter set also changes depending on whether you are looking at queued, running or historical jobs.
Notes: Where they live: CataloguePage.tsx (search, Issue, Format, Codec, Sort by, direction), DuplicatesPage.tsx twice - the groups filters (Evidence, Review state, Suggestion) and the pairs filters (what the evidence suggests, your verdict) - and JobsPage.tsx (Task, Mode, Status, Coverage, and Finished since on history only). Two things to settle at refinement rather than assume. First, "last item on the right" is unambiguous on the duplicates and jobs rows but not on the catalogue, where the two rightmost controls today are the sort-direction button and "Select all matching", which are actions rather than filters - so it needs deciding whether reset goes last among the filters or last in the row overall. Second, the jobs NativeSelects are uncontrolled, with an onChange but no value prop, so clearing the underlying filter state would leave them still displaying the old option; they would need to become controlled for a reset to look like it worked. Priority set to medium, in line with the other table UI requests REQ-028 and REQ-031; no urgency was stated. Refined on 2026-12-05 and selected. Both things the capture left open are settled in WORK-035. Placement: the reset goes last among each row's filter controls, so the sort-direction button and "Select all matching" stay to its right on the catalogue — the consistency being promised is "last of the filters", which holds on all four rows, rather than "rightmost in the row", which would put it in a different relative position on each. Controlled selects: the jobs NativeSelects become controlled as part of the item, which is why the jobs row carries the real work rather than a fifth copy of a button.
Work items: WORK-035
Source: human request (direct)

### REQ-033

Request ID: REQ-033
Title: Badges cut their text off instead of showing the whole label
Type: improvement
Status: in-active-release
Priority: medium
Summary: A badge should always show its label in full, at every window width, rather than clipping it with an ellipsis when the space around it gets tight. Badges are used throughout the app to say what state something is in, and a clipped one either loses the word entirely or leaves a fragment that has to be guessed at. The longest ones are the most exposed: "Automatically matched" and "you judged: <verdict>" on the duplicate pairs, "changed since reviewed" in the group drawer, and "Degraded" on the system status indicators. The ask is an app-wide guarantee, not a fix to one screen.
Notes: 28 badges across nine files - DuplicatesPage, GroupDetailDrawer, CataloguePage, OverviewPage, DockedPlayer, JobsPage, SettingsPage, FileDetailDrawer and StateBadge. The frontend has no stylesheets of its own at all, so Mantine's own Badge styling governs: its label sets nowrap with hidden overflow and an ellipsis, and its root is capped at max-width 100%, which is what produces the clipping inside a narrow flex parent. There is a single central theme in frontend/src/main.tsx that already overrides Drawer and Modal through its components map, so an app-wide answer has one obvious home rather than 28 call sites; what that answer should be - wrap, size down, keep full width, or something per context - is a refinement question and is not settled here. One consequence worth weighing at refinement: StateBadge carries the PRD §7 requirement that status is never conveyed by colour alone, and its own docstring says the text label exists so the state survives into a screenshot pasted into a bug report. A truncated label removes the text half of that guarantee. The glyph is rendered before the label so it survives the clipping, which means the states stay distinguishable and this is not a correctness failure, but where it touches StateBadge this may be better classified as a bug against PRD §7 than as an improvement - that call belongs to refinement. Type recorded as improvement because the request is an invariant to establish app-wide rather than a single observed defect, and no specific screen was reported. Priority set to medium, in line with the other UI requests captured alongside it; no urgency was stated. Refined on 2026-12-05 and selected, with one correction to this note. "Status is never conveyed by colour alone" is attributed above to PRD §7; it is not there. PRD §7's accessibility section sets no compliance target and no dedicated workstream at all, and the requirement actually lives in docs/adr/0026 and in the StateBadge, DockedPlayer and mediaState docstrings. So the classification question the note raises is answered: this stays an improvement rather than becoming a bug against the PRD, and the invariant it protects is ADR-0026's, which WORK-036 cites instead. The mechanism question — wrap, size down, keep full width, or per context — is also left open on purpose, because the obvious answer of letting labels wrap fights WORK-034 in the same release, which is buying vertical space back in the catalogue. Both constraints are stated as measured criteria on WORK-036 and the mechanism is the implementer's.
Work items: WORK-036
Source: human request (direct)

---

### REQ-007

Request ID: REQ-007
Title: Simulate a cleanup plan and approve it before anything runs
Type: feature
Status: refined
Priority: high
Summary: Nothing today turns duplicate and metadata evidence into a reviewable plan. The product needs to preview three distinct library states — observed, approved projected, and all-proposed projected — where projections are derived from actions rather than mutations of observed records. Define versioned rules for duplicate eligibility, keeper ranking, metadata preference and path naming, simulate them against real catalogue data, and show files affected, before and after values, and unresolved conflicts; storage savings projections are explicitly not required, because the goal is library quality and organisation. A simulation generates persistent proposals, and rerunning the same policy against unchanged evidence must be idempotent rather than multiplying actions. Each proposal shows its reasons, evidence class or score, dependencies and current status, and supports manual and bulk approve or reject against an exact selection preview. Approvals stay separate from execution and can be revoked before it; any change to input revision, policy or relevant evidence invalidates affected approvals, and conflicting proposals must be resolved before a plan can run. Before execution the user reviews a frozen batch with estimated operations, affected files and conflicts, and confirms explicitly — default unattended work is analysis only. Approved projected state must then inform everything downstream: approved quarantine candidates are excluded from routine enrichment, and approved tag changes are used in later metadata analysis and path previews, while observed state and evidence stay unchanged. Revocation or stale approvals recompute affected projections and flag dependents for revalidation.
Notes: PRD priorities P0 throughout; target release 0.4 per PRD §8, whose gate is "plans match fixture data; downstream projected state and revocation verified; full planning and approval on read-only mount; zero writes". The P level is product importance, not delivery order. Also covers PLAN-07's guided cleanup — recommend the next useful step from available evidence while letting the user work in any order, with no mandatory up-front wizard — and PLAN-08's workspace states: ready for automated analysis, processing, ready for bulk approval, ambiguous or manual review, approved awaiting execution, and unresolved exceptions. PLAN-09 requires the entire plan be completable and approvable while the library is mounted read-only, with proposals, approvals and projected state surviving permission changes, execution lock changes and stack redeployments; a permission change alone must never discard approvals or trigger execution. Refinement split this along the PRD's own seams into six items and made PLAN-09 an audit (WORK-012) rather than a feature, because its deliverable is evidence that the other five hold the read-only property, plus whatever that audit turns up. WORK-010 builds the frozen batch and its confirmation gate in 0.4 even though no executor exists until 0.7; the batch is persisted and left waiting.
Work items: WORK-007, WORK-008, WORK-009, WORK-010, WORK-011, WORK-012
Source: docs/PRD.md §5.5 PLAN-01..PLAN-09

### REQ-008

Request ID: REQ-008
Title: Preview where every file would end up, before moving anything
Type: feature
Status: refined
Priority: high
Summary: The user needs to see the library they would get before agreeing to it. Provide configurable, deterministic library-wide folder and filename templates, independently selectable, with built-in presets and custom templates. Offer an artist-centric form rendering as `Artist/Artist - Title (feat. Guest) (Version).mp3`, alphabetical artist grouping, and traditional release-centric alternatives; support flat, artist, alphabetical-artist and artist/album folder shapes with configurable filename patterns, numbering, special-character handling and leading-article treatment. Use explicit fallback values where artist or album is unknown rather than inventing them. Show a live sample as the template is edited, and a full-library projected path preview computed from approved metadata, with bulk planning and explicit approval. Preserve the file extension, sanitise names, and detect case and Unicode collisions rather than silently overwriting.
Notes: PRD priority P0; target release 0.4 per PRD §8, which lists "organisation templates/previews" under Planning while the execution of those moves is 0.7. Split from the rest of PRD §5.6 for that reason — this half is read-only preview work and needs no write access. The execution half is REQ-011. Templates must not be able to target reserved or excluded paths, including the quarantine subtree. Refinement split this into WORK-013 (the engine) and WORK-014 (the editor and preview); WORK-014 depends on WORK-009, since the preview is specified to compute from approved metadata rather than observed tags.
Work items: WORK-013, WORK-014
Source: docs/PRD.md §5.6 EXEC-01

### REQ-009

Request ID: REQ-009
Title: Fill in missing and wrong metadata from authoritative sources
Type: feature
Status: blocked
Priority: high
Summary: There is no provider integration of any kind today — no HTTP client exists anywhere in the backend, and the AcoustID reference in the fingerprinting code is only Chromaprint's algorithm selector, not a lookup. The product needs a provider adapter interface, with MusicBrainz and AcoustID/Chromaprint as first integrations and optional further providers behind explicit terms and credentials, using existing identifiers before textual or fingerprint lookup and caching positive and negative results with expiry and provider provenance. Model artist credits, title, version or remix, recording identity, release identity, release track and disc number, release date, genre and identifiers independently, keeping recording and release matches separate; the single-track workflow is first-class and album matching is never forced. Retain ranked candidates, source IDs, evidence, match reasons, competing candidates and uncertainty, leaving a missing or ambiguous release unresolved, and support manual correction, rejection, field locks and per-field approval. Propose changes at field level against old values, preserving untouched frames and respecting policies such as fill-blanks-only, normalise-case or prefer-confirmed-sources, and never replacing a useful tag with an empty value by default. Identify missing, placeholder, malformed, conflicting, inconsistent and potentially incorrect metadata rather than merely empty fields, escalating through tags, filename and path hints, external textual search and acoustic identification only as needed.
Notes: PRD priorities P0 for META-01..04 and META-07..12, P1 for META-05 (optional Discogs or other lawfully accessible services, subject to their terms; no scraping by default) and META-06 (batch enrichment with provider throttling, backoff, retry budgets and progress, where one provider outage does not stop unrelated processing). Target release 0.5 per PRD §8, gated on "rate limits, provenance, portability of proposed tags and ambiguity tests". Three substantial sub-policies are specified in detail and should survive refinement intact: META-08 artist identity and alias resolution, MusicBrainz preferred, never merging homonymous artists on string similarity alone, remembering approved mappings with scope and allowing revocation; META-09 album policy, preserving a valid existing album, correcting verified formatting errors, inheriting from equivalent duplicates, otherwise preferring the earliest verified artist album containing the same recording or version and falling back to a verified single or EP, and never replacing a valid compilation merely because an original artist album exists; META-10 portable credit formatting, primary artist in Artist and the featured credit appended once to Title as `(feat. Guest Artist)` followed by version or remix in parentheses, rendering as Artist `David Guetta` and Title `Titanium (feat. Sia) (Extended Mix)`, normalising `ft`, `ft.`, `feat` and `featuring` to `feat.`, written into standard interoperable tags with no dependency on database-only credit relationships. META-12 requires a decision to apply to the current item, an explicitly previewed matching set, or a scoped, editable, revocable reusable rule — with no implicit learning from a one-off decision. Not refined into work items this session: WORK-018 may find that a provider's terms forbid the caching model META-01 assumes, or require a registered application key, which would change the adapter's shape rather than merely its configuration. Writing acceptance criteria before that answer would be guessing at the design, so the request waits.
Work items: none yet
Source: docs/PRD.md §5.3 META-01..META-12
Blocked on: WORK-018 — the metadata provider terms spike. Its findings determine whether META-01's cache-positive-and-negative-with-expiry model is permitted, and what credentials, attribution and rate limits each provider imposes on the adapter design.
Parked since: 0.3.1
Reviewed: 1 — last 0.3.9, still blocked; WORK-018 is still `ready` and unrun, and docs/spikes is empty, so nothing has changed. The spike has not been selected into a release since it was written.

### REQ-010

Request ID: REQ-010
Title: Fetch missing cover art, and measure BPM and key locally
Type: feature
Status: blocked
Priority: medium
Summary: Partially built. The artwork inventory half shipped in 0.2 and works: embedded artwork is read across ID3 `APIC` frames, FLAC `PICTURE` blocks and MP4 `covr` atoms, with hashes, MIME type, dimensions and size, retaining native picture type, description and order where the format provides them and recording absence rather than asserting a front cover where it does not, stored content-addressed and deduplicated with bounded thumbnails. What remains is everything that reaches outside the file or analyses the audio. Retrieve release-linked cover candidates, initially from the Cover Art Archive, showing thumbnails, source, dimensions and release confidence, never labelling unrelated artwork as a confirmed cover; prefer embedded front art for portable files and allow keep, replace and remove decisions, with bounded image size and safe decoding. Analyse BPM and musical key locally, recording algorithm and version and uncertainty, showing standard key notation and optionally Camelot, preserving existing DJ values until approved, and making tempo half and double ambiguities visible rather than silently picking one. Optionally derive spectral bandwidth, clipping and suspected-transcode indicators, treated as heuristics and never as authoritative quality scores, and never altering the audio stream to improve quality.
Notes: PRD priority P0 for ART-01, which is built; the remaining ART-02, AUD-01 and AUD-02 are all P1, hence medium. Target release 0.6 Enrichment per PRD §8, gated on "local analysis and candidate workflows verified". Evidence for the built half: `FileDetail.artwork` in `frontend/src/api.ts` carries sha256, mime_type, width, height, size_bytes, picture_type, source as id3-apic / flac-picture / mp4-covr, and has_thumbnail, with an `artworkUrl` endpoint. Note a trap for refinement: `bpm` and `musical_key` columns already exist in the catalogue (`backend/trackledger/catalogue/scanner.py:581`) but are read from tags, not calculated — so the fields being populated is not evidence that AUD-01 is done. Depends on the key and BPM library licensing spike; the PRD records that Essentia remains unassessed. Not refined into work items this session for the same reason as REQ-009: AUD-01 has no chosen library, so its acceptance criteria cannot name one, and ART-02's permitted caching and attribution are a Cover Art Archive terms question. AUD-02 (spectral, clipping and suspected-transcode heuristics) is the one part that depends on neither spike and could be refined separately if the owner wants it brought forward — FFmpeg is already available as a separate process under ADR-0016.
Work items: none yet
Source: docs/PRD.md §5.4 ART-01, ART-02, AUD-01, AUD-02
Blocked on: WORK-017 — the BPM and key library licensing spike, which must name a library before AUD-01 can be specified; and WORK-018 for the Cover Art Archive half of ART-02.
Parked since: 0.3.1
Reviewed: 1 — last 0.3.9, still blocked; WORK-017 and WORK-018 are both still `ready` and unrun, and docs/spikes is empty.

### REQ-011

Request ID: REQ-011
Title: Carry out an approved plan against the real library, reversibly
Type: feature
Status: blocked
Priority: high
Summary: This is the first and only release where TrackLedger writes to the music library, and the requirements are overwhelmingly about refusing to do so unsafely. Execute only approved actions, in explicit batches, after a preflight of source revisions, dependencies, destination paths, permissions, disk capacity and backup availability, revalidating immediately before each operation so that a stale operation is blocked rather than silently adjusted. Write tags and artwork on temporary copies, preserving unmodified frames and verifying both the intended change and an unchanged audio payload; block writes outright where a format's round trip is unsupported or lossy. Quarantine unwanted files by moving them into a reserved subdirectory inside the mounted library root, default `_quarantine`, configurable in Settings without an additional host mount or redeployment, preserving original relative paths and an exportable recovery manifest, supporting reviewed restoration with collision checks, and never removing the last approved keeper. There must be no permanent deletion UI, API, scheduled expiry, purge or bypass in any release. Moves and renames are no-clobber; cross-filesystem operations require a verified copy before a recoverable source removal, and old-to-new path mappings are exported without rewriting external playlists or DJ databases. An execution journal records before and after state, timestamps, outcome, verification and backup references, recovers interrupted operations, retries safely, pauses on ambiguous filesystem state, and makes individual failures and partial batch success explicit. Rollback runs as a new reviewed plan that verifies current state and backup availability and reports when rollback is impossible; atomicity across database and filesystem is never claimed.
Notes: PRD priorities P0 throughout. Target release 0.7 Execution per PRD §8 — the one milestone requiring an explicit separate owner go/no-go after backup, restore and fault-injection tests, per TECHNICAL_ARCHITECTURE §12. Covers EXEC-02 through EXEC-13. Four 0.7-specific safety requirements deserve to survive refinement as distinct work: EXEC-09 Settings must show detected library read access, executor mount mode as read-only, read-write or unknown, effective write-access status, worker availability and the application execution lock, distinguishing a writable mount from effective filesystem permissions and never inferring executor access from the read-only API mount, with diagnostics that modify nothing and an application that never remounts the library; EXEC-10 an independent persistent execution lock enabled by default, which only explicit owner action unlocks, where a writable mount never auto-unlocks and unlocking never starts a batch; EXEC-11 enforcement in the backend and execution worker rather than the UI, rechecking before accepting a batch and immediately before every mutation including rollback and restore, blocking on unknown or insufficient access, stopping safely if access changes mid-batch, and letting the user return to a read-only deployment without losing the catalogue or the approved plan; EXEC-13 capacity as a safety requirement, conservatively estimating peak additional space per affected filesystem including temporary outputs and backup copies, explicitly not charging same-filesystem renames the full file size, rechecking before and during execution and preserving recoverable files and journal state on disk-full. EXEC-08 requires committed metadata be portable and independently readable: losing the database must not lose the musical meaning of committed tags. Not refined into work items this session, and this is the clearest case of the three: WORK-019 asks directly whether the NAS supports the move, rename and capacity guarantees EXEC-02 through EXEC-13 depend on, "and if not, which requirements have to change?". Writing acceptance criteria now would mean writing criteria that spike is commissioned to invalidate.
Work items: none yet
Source: docs/PRD.md §5.6 EXEC-02..EXEC-13
Blocked on: WORK-019 — the NAS write, rename and capacity spike. Its findings determine whether the filesystem guarantees EXEC-02 through EXEC-13 assume actually hold on the target hardware, and which requirements change if they do not.
Parked since: 0.3.1
Reviewed: 1 — last 0.3.9, still blocked; WORK-019 is still `ready` and unrun, and docs/spikes is empty.

### REQ-012

Request ID: REQ-012
Title: Pick up new tracks on a schedule, and get the data back out
Type: feature
Status: refined
Priority: medium
Summary: Partially built. The durable job system shipped in 0.1 and 0.2 and covers the first three requirements: jobs have queued, running, paused, completed, failed and cancelled states with progress counts, stage, elapsed time and errors; independent worker pools run per pool with configurable limits and checkpointing; retries and cancellation are restart-safe at safe boundaries, failures can be retried explicitly, and nothing depends on a browser session. What remains is recurring work and data egress. Add scheduled incremental scans and enrichment with ingestion of newly added tracks and configurable quiet hours, never auto-executing filesystem changes in initial releases. Add export of the catalogue, issues, decisions, path mapping and audit history as CSV and JSON, together with documented database and backup restore procedures.
Notes: PRD priority P0 for JOB-01..03, which are built; the remaining JOB-04 and JOB-05 are both P1, hence medium. Target release 0.8 Maintenance per PRD §8, gated on "stable recurring analysis; no unapproved changes". Evidence for the built half: `backend/trackledger/jobs/queue.py` and `jobs/worker.py` (one worker per pool, heartbeat so the API can report liveness), the `Job` contract in `frontend/src/api.ts` with state, attempts, progress and error, `cancelJob` and `retryJob`, and `backend/tests/test_jobs_integration.py`. Refined this session although 0.8 is distant, because neither half depends on an open question and both build on a job system that already exists — the items will not change shape while they wait. WORK-015 must respect the exclusive library reservation of ADR-0019, so a scheduled scan cannot collide with an owner-initiated one.
Work items: WORK-015, WORK-016
Source: docs/PRD.md §5.7 JOB-01..JOB-05

### REQ-014

Request ID: REQ-014
Title: Can we ship local BPM and key analysis without a licence problem?
Type: spike
Status: refined
Priority: medium
Summary: Local BPM and musical key analysis is required by AUD-01 for release 0.6, but no library has been chosen and the licensing question is open. The PRD records that FFmpeg and Chromaprint licensing is resolved for 0.3 in ADR-0016, and that Essentia specifically remains unassessed — Essentia is AGPL-3.0, which would be a material constraint on an Apache-2.0 project distributing container images. Establish what is actually available: which libraries can compute tempo and key to a usable standard, under what licence, whether they can be invoked as a separate process in the way ADR-0016 established for FFmpeg and Chromaprint rather than linked, what that means for the published GHCR images, and what the packaging cost is on the amd64 NAS target. Which library should release 0.6 use, and does its licence permit the distribution model TrackLedger already has?
Notes: Blocks REQ-010. The separate-process pattern in ADR-0016 exists precisely because it keeps a dependency's licence from reaching the application, so the first question is whether that pattern applies here too. Expect a new ADR either way — this is a dependency choice with a compatibility reason, which CONTRIBUTING.md names as an ADR trigger.
Work items: WORK-017
Source: docs/PRD.md §9 and docs/TECHNICAL_ARCHITECTURE.md §13

### REQ-015

Request ID: REQ-015
Title: What do the metadata providers actually permit us to do?
Type: spike
Status: refined
Priority: high
Summary: Release 0.5 depends on MusicBrainz, AcoustID and optionally Discogs, and nothing about their terms has been checked. Each has its own rules on credentials, attribution, rate limits, caching and redistribution, and those rules constrain the design rather than merely the deployment: whether negative results may be cached and for how long, whether retrieved metadata may be stored in the user's catalogue indefinitely, whether a self-hosted single-user application needs its own registered application key, what user-agent and contact identification is required, and what must be displayed as attribution. Cover Art Archive has separate terms again, and the PRD already warns that provider content and artwork are not covered by the project's own licence. Establish for each provider what is required, what is forbidden, and what must be shown to the user. Which providers can release 0.5 use, under what obligations, and do any of them rule out the caching model META-01 assumes?
Notes: Blocks REQ-009, and partially REQ-010 for the Cover Art Archive half. NOTICE already promises "See docs/ for provider terms and attribution requirements as integrations are added", so this spike has a documentation home waiting. The PRD's privacy requirement in §7 is a constraint on the answer: external queries transmit only what is necessary, and full audio is never uploaded to a metadata service by default. Priority raised from medium to high at refinement: of the three spikes that block a milestone, this one blocks the nearest (0.5), and it blocks the most work — REQ-009 is twelve PRD requirements that cannot be specified until it lands.
Work items: WORK-018
Source: docs/PRD.md §9 and docs/TECHNICAL_ARCHITECTURE.md §13

### REQ-016

Request ID: REQ-016
Title: Will writes to the NAS library actually behave as 0.7 assumes?
Type: spike
Status: refined
Priority: medium
Summary: Release 0.7 is the first to write to the music library, and its safety requirements assume filesystem behaviour that has never been tested on the target hardware. ADR-0005 and ADR-0007 settled read-only mount verification and access-mode detection, but the write path raises separate questions on a Synology NAS over a Docker bind mount: whether same-filesystem renames are genuinely atomic, how the share behaves when PUID and PGID own the files but the share has its own permission model, what happens to an interrupted move, whether extended attributes and timestamps survive, how a full volume reports itself, and whether free-space figures are trustworthy enough for the conservative capacity estimates EXEC-13 requires. Also establish what backup capacity a realistic batch needs, given that tag writes go via temporary copies and rollback keeps backup copies. Does the NAS filesystem support the move, rename and capacity guarantees EXEC-02 through EXEC-13 depend on, and if not, which requirements have to change?
Notes: Blocks REQ-011. Must be run against a disposable test share, never the owner's real library — CONTRIBUTING.md's safety rules forbid testing write permissions against a real library without exception, and this is exactly the investigation most tempted to breach that. The 0.7 milestone already requires a separate explicit owner go/no-go after backup and fault-injection tests (TECHNICAL_ARCHITECTURE §12), so this spike's findings feed that gate. Needs a disposable test share provisioned on the NAS before it can start, which is the one prerequisite the owner has to supply.
Work items: WORK-019
Source: docs/PRD.md §9 and docs/TECHNICAL_ARCHITECTURE.md §13

### REQ-017

Request ID: REQ-017
Title: Is the project actually clear to publish under its own name?
Type: spike
Status: refined
Priority: high
Summary: Two pre-launch clearance questions are open and grouped together in the PRD. First, the name: TrackLedger is described as the final product name, but the PRD states plainly that trademark availability has not been verified, and the GHCR images, the repository and the published documentation all carry it. Second, dependency licence compatibility: the project licence is approved as Apache-2.0 subject to dependency compatibility, and that compatibility has not been established. The NOTICE file currently asserts that "Third-party dependency licences are inventoried as part of the release process", and no such inventory exists — there is no licence-scanning step in either workflow and no licence tooling in the Python or Node dependency manifests, so the CI security job audits vulnerabilities only. Establish whether the name is usable in the relevant jurisdictions, produce the dependency licence inventory the NOTICE promises, and confirm nothing in the tree is incompatible with Apache-2.0. Is TrackLedger clear to publish under that name with its current dependency set?
Notes: Not blocking any release, but gated to public launch. The NOTICE claim is the part worth acting on soonest: a published file asserting an inventory that does not exist is a factual error in a legal notice, which is cheaper to fix than to explain. A licence-scanning step in the CI security job would make the claim true and keep it true; that would be devops-engineer work once this spike says what to scan for. Priority raised from medium to high at refinement for that reason — the incorrect NOTICE assertion is live in a published file today, which makes this the only spike here with a current defect attached rather than a future dependency.
Work items: WORK-020
Source: docs/PRD.md §9 and docs/TECHNICAL_ARCHITECTURE.md §13

### REQ-018

Request ID: REQ-018
Title: Do the fingerprint thresholds hold up on the real 50,000-file library?
Type: spike
Status: refined
Priority: medium
Summary: ADR-0021 set the acoustic fingerprint thresholds and coverage rules that release 0.3 shipped, and the PRD records that it did so on synthetic fixtures and is to be revisited against the real collection. Synthetic fixtures are built to exercise known cases; a real former-DJ library of roughly 50,000 files contains radio edits, extended mixes, bootlegs, live versions, video rips and historical re-encodes in proportions nobody has measured. The question is whether the current thresholds produce a usable candidate set at that scale or bury the owner in false pairs — and equally whether they miss matches a human would call obvious. Measure the real distribution of fingerprint scores, the false-positive and false-negative character of the current cutoffs, how often the documented conflict cases such as alternate edits and remix markers actually fire, and what the blocking index costs at this size. Should the ADR-0021 thresholds change, and if so to what?
Notes: Read-only investigation against the real library, which is permitted — the prohibition in CONTRIBUTING.md is on testing write permissions, not on reading. No real music may be committed as a fixture; any case worth keeping must be reproduced synthetically, and findings should name the synthetic fixture needed rather than attaching the file. If thresholds change, ADR-0021 is superseded rather than edited, and the existing duplicate decisions in the database must be considered — changing a threshold after decisions exist is itself a migration question.
Work items: WORK-021
Source: docs/PRD.md §9

### REQ-019

Request ID: REQ-019
Title: Should any audio format beyond MP3, FLAC and M4A be supported?
Type: spike
Status: refined
Priority: medium
Summary: Support is deliberately narrow: MP3, FLAC and M4A containing AAC or ALAC are first-class, and everything else is inventoried and counted but not parsed. The PRD lists "whether to support other formats" as an open decision, and the architecture document requires that any additional format get its own threat model and acceptance criteria, because each one needs a verified reader, its own native-metadata mapping and, before any write, its own writer and readback verification. The evidence to decide this now exists and has not been looked at: the catalogue has inventoried the real library, so the actual counts of WAV, WMA, AIFF, OGG and anything else are already recorded, as is how much of the collection they represent. Establish what unsupported formats are actually present and in what quantity, what each would cost to support to the same standard as the existing three, and which if any are worth it. Which additional formats, if any, should be scheduled, and for which release?
Notes: A rare spike that can be largely answered from data the project already holds — the format distribution endpoint built for CAT-06 reports every inventoried extension, not only the analysed ones. Start there rather than from first principles. ADR-0014's per-format reader versions and the 0.2.5 promotion mechanism mean a format added later is reprocessed by the next incremental scan without re-reading existing files, so the upgrade path is already solved; the question is purely whether the reader work is justified.
Work items: WORK-022
Source: docs/PRD.md §9

### REQ-021

Request ID: REQ-021
Title: Confirm whether the published container images are actually public
Type: chore
Status: blocked
Priority: medium
Summary: The deployment model assumes the GHCR packages are public, so that Portainer on the NAS pulls them with no registry credentials. That has never been confirmed, and the available evidence is contradictory: an anonymous manifest request returns 404, which is what GHCR returns for a private package, yet the NAS pull succeeds. Either the packages are public and the probe is misleading, or they are private and Portainer is holding registry credentials nobody has written down. Both readings have consequences — the second means a fresh deployment on another machine would fail in a way that looks like a broken image. Check the package settings directly and record which it is, then either make them public or document the registry authentication the deployment depends on.
Notes: Open since 0.2.0. Needs the owner to look at github.com/users/martynjsimpson/packages; it cannot be settled from inside the repository. Tracked as K6. Not refined into a work item at refinement because the two possible answers produce different work — flipping a visibility setting, or documenting registry authentication in .env.example and the deployment docs — and writing criteria for both would mean specifying work that will half be thrown away. The owner check is a minute's work and unblocks it immediately.
Work items: none yet
Source: docs/archive/PROGRESS.md §8 K6
Blocked on: The owner inspecting the GHCR package settings at github.com/users/martynjsimpson/packages and reporting whether the packages are public or private. No agent can read that page.
Parked since: 0.3.1
Reviewed: 1 — last 0.3.9, still blocked on the same owner check; nothing in the repository can resolve it and no result has been reported.

### REQ-023

Request ID: REQ-023
Title: How long does analysis take on the real 50,000-file library?
Type: spike
Status: refined
Priority: medium
Summary: Scan throughput is measured on the owner's real library — 131 ms per MP3 on a full scan, 37 ms per file on an incremental that finds nothing. Analysis throughput is not measured at all. Release 0.3 added fingerprinting, payload hashing and decoded-audio comparison, none of which has been timed at scale, there is no 50,000-row scale test, and no figure has been published. Without it there is no way to say whether a full analysis run takes an hour or a weekend, whether the 31-minute incremental scan floor is still the dominant cost or has been overtaken, or whether resource limits on the NAS are adequate. Measure a full analysis run and an incremental one against the real collection, record wall-clock time, per-file cost by mechanism, peak memory and CPU, and state plainly which figures are owner-reported from the NAS rather than from a development machine. What does analysis actually cost at this scale, and is it acceptable as the library grows?
Notes: Tracked as K9, which PROGRESS.md describes as narrowed by 0.2's measurements and then widened again by 0.3. Partially overlaps WORK-021, the ADR-0021 fingerprint threshold spike derived from REQ-018, which must run against the real library and will produce timing data as a by-product — worth sequencing the two together rather than running the collection twice. Read-only work; the prohibition in CONTRIBUTING.md is on testing write permissions. Refined as a separate spike rather than merged into WORK-021, because the two answer genuinely different questions and merging would bury the performance answer inside a thresholds document. The shared cost is handled instead by making WORK-025 depend on WORK-021 and take its measurements from that same single pass over the real collection.
Work items: WORK-025
Source: docs/archive/PROGRESS.md §8 K9

### REQ-024

Request ID: REQ-024
Title: The refusal path for DRM and video MP4 files is untested against a real file
Type: maintenance
Status: refined
Priority: low
Summary: TrackLedger must refuse DRM-protected and video MP4 files rather than mis-parsing them, and that refusal is currently covered only by a unit test of the codec-family mapping — not by exercising a real file. The difficulty is genuine rather than neglect: a DRM-protected file cannot be synthesised without the DRM, and a video MP4 fixture is redistributable only if its content is. So the question is whether a lawful fixture can be constructed at all, and if not, what the next best evidence is. Options worth establishing include generating a video MP4 from synthetic frames with a permissive licence, constructing a container whose atoms declare an encrypted or video track without carrying real protected content, or accepting the mapping test as the limit and recording that plainly.
Notes: Tracked as K10, recorded as open and accepted. Low priority deliberately — it guards a refusal rather than a behaviour, and the failure mode is a file being rejected that should have been rejected anyway. Worth resolving before any release that writes to files, since a misidentified container is more dangerous once writes exist. Refined without needing a human decision, because the request already enumerates the candidate approaches and names recording the limit as an acceptable outcome; WORK-026 makes that explicit, so the item cannot stall on being unable to build a fixture. The DRM case and the video case are kept separate in the criteria, since a verdict on one does not cover the other.
Work items: WORK-026
Source: docs/archive/PROGRESS.md §8 K10

---

---

## Done

### REQ-001

Request ID: REQ-001
Title: Play a file directly from the row you are looking at
Type: feature
Status: done
Priority: high
Summary: Reviewing a catalogue or a duplicate group raises simple questions — what is this song, how does it start, is this the version I remember — and answering them should not mean leaving the page. Add a play/pause icon and a separate `+` add-to-queue icon to playable physical-file rows, immediately after State where practical, without redesigning the table or dropping any of the existing Artist, Title, Album, Format, Time, Rate, Size and State columns. Provide the same actions in duplicate review, file details and other views that expose individual playable files; artist and album aggregate views need not gain bulk playback. Play on a different file starts it immediately from the beginning without clearing the upcoming queue; play on the same paused file resumes it; pause on the current row pauses it. Explicit play and add-to-queue stay distinct actions. Identify the current file and its real playback state wherever it appears using stable file identity, never title, artist or recording-group identity, so one playing file does not light up every copy of the same recording. Controls must not trigger row navigation or selection as a side effect, and unsupported, unavailable, excluded or non-audio entries must not offer playable controls at all.
Notes: Depends on REQ-005 for media delivery. Browser codec limitations are to be reported honestly rather than inferred from the file extension. Refined against PRD §5.1 CAT-07 P1 ("browser preview of supported audio, served via authorised range requests"), which is the PRD's only authority for playback — see REQ-005's note on how CAT-07's "no streaming-service feature creep" was read.
Work items: WORK-003
Source: .work-ingest-backup-20261202-1044/docs/RELEASE_0.3.5_KICKOFF.md §3 PLAY-01
Done in: v0.3.5

### REQ-002

Request ID: REQ-002
Title: Playback that keeps going as you move around the app
Type: feature
Status: done
Priority: high
Summary: Audio should continue while the user navigates, filters, pages and opens detail views. Mount the player and its state at the authenticated application-shell level so it survives client-side navigation, catalogue page and filter changes, duplicate group selection and detail views without restarting the underlying audio element. Dock it across the bottom of the viewport, ideally spanning the full app width including the navigation column, and reserve layout space so it never obscures rows, paging controls or dialogs; keep it to roughly one horizontal bar at normal desktop sizes and adapt sensibly for narrower screens. Show embedded artwork thumbnail where available and a fallback otherwise, title and artist falling back to filename, elapsed time and duration, and format/codec plus a bitrate or lossless indicator so it is clear which physical copy is being auditioned. Include play/pause, previous/next, volume/mute, current position, waveform seeking and a queue toggle, with accurate loading, buffering, paused, ended and error states. Keep the bar hidden until first playback is requested. A dismiss action stops audio and clears the current item while preserving the upcoming queue for the session; pausing alone must neither hide the bar nor lose position. Signing out or losing authentication stops playback and clears all playback state including the queue.
Notes: The owner's visual reference is the Beatport web player — adopt its interaction and spatial arrangement, not its branding, commerce controls or visual identity; use TrackLedger's existing dark styling and accent colours. Continuity is required across SPA routes only; persistence across refresh, browser restart, devices or accounts is explicitly not required.
Work items: WORK-002
Source: .work-ingest-backup-20261202-1044/docs/RELEASE_0.3.5_KICKOFF.md §3 PLAY-02
Done in: v0.3.5

### REQ-003

Request ID: REQ-003
Title: A real waveform of the whole track, that you click to seek
Type: feature
Status: done
Priority: high
Summary: The source calls this a core 0.3.5 requirement rather than a decorative enhancement, and it must represent the actual audio of the whole selected file — not an animation of the currently playing sound, a placeholder pattern or an invented waveform. Display a compact full-track amplitude envelope across most of the player width, visually distinguishing played from unplayed portions, showing the current position, with elapsed and total duration nearby. Clicking anywhere seeks to that time in that physical file, repeatedly, and preferably by dragging too, without resetting the queue; seek across the actual duration rather than a fixed preview segment. Synchronise the display with real media events and currentTime, never a timer standing in for playback state. Generate the data from real decoded audio — a versioned min/max peak envelope over time buckets, optionally with RMS, is reasonable — using bounded sample decoding and compact summaries rather than full PCM in the API or the browser, preserving meaningful timing including leading and trailing silence, and documenting any channel reduction or scaling. Prefer lazy generation for requested tracks through a bounded worker; cache results by file content or revision plus algorithm version, never by artist, title or path alone; invalidate when audio inputs change and prevent duplicate work for concurrent requests for the same revision.
Notes: No full-library precompute and no automatic full-library waveform job — playback must be usable while waveform data is pending, falling back to a conventional seek bar until it arrives or if generation fails. An available waveform is nonetheless the normal experience for supported tracks, not an optional extra. Store bounded waveform data in application-managed storage or PostgreSQL; never create sidecars or cache files inside the music tree. Fingerprints from 0.3 are not waveforms and must not be assumed interchangeable. Consider reuse by REQ-006 without implementing it here. Refinement split this into WORK-005 (backend generation, caching and API) and WORK-006 (display and seeking), because the two have different owners and different acceptance criteria. Decoding should reuse the separate-process pattern ADR-0016 established for FFmpeg rather than introduce a new decoding dependency, subject to the architect's confirmation; the storage shape and the worker pool it runs in are open questions routed to principal-architect.
Work items: WORK-005, WORK-006
Source: .work-ingest-backup-20261202-1044/docs/RELEASE_0.3.5_KICKOFF.md §3 PLAY-03
Done in: v0.3.5

### REQ-004

Request ID: REQ-004
Title: A short upcoming queue for the current session
Type: feature
Status: done
Priority: high
Summary: Provide a client-side, session-scoped upcoming queue reachable from the player via an icon with a count, presented as a compact popover, drawer or panel consistent with the current UI rather than a permanent extra column or a dedicated queue page. The `+` action appends a physical file without interrupting what is playing, and an idle queue may stay idle until an explicit play request. Show the current track separately from upcoming ones, and allow selecting an item to play, removing items, reordering and clearing the upcoming list. Natural end of track advances to the next queued file if there is one and otherwise stops; previous and next navigate playback history and the upcoming queue consistently, with bounded history and documented semantics for restarting the current track. Deliberate repeat entries are allowed, but accidental double-click behaviour should not surprise the user. Handle unavailable, stale and unsupported items visibly — skip only with a clear indication, never loop indefinitely and never silently substitute a different physical copy.
Notes: Explicitly out of scope: saved playlists, a database-backed queue, shuffle, repeat, crossfade and gapless playback. Adding a whole duplicate group to the queue is optional and only if inexpensive and unambiguous, and must not allow unbounded queue expansion. Refinement kept this in the same release as REQ-001 and REQ-002 rather than treating it as separable: REQ-001's `+` control and REQ-002's queue toggle both point at it, so cutting it would leave two controls with nowhere to go.
Work items: WORK-004
Source: .work-ingest-backup-20261202-1044/docs/RELEASE_0.3.5_KICKOFF.md §3 PLAY-04
Done in: v0.3.5

### REQ-005

Request ID: REQ-005
Title: Serve audio safely to the browser, by file ID and byte range
Type: feature
Status: done
Priority: high
Summary: Playback and waveform generation both need a way to get audio out of a read-only library without exposing the filesystem, and no such path exists today — there is no range handling, no streaming response and no media endpoint anywhere in the backend. Serve files by authorised catalogue file ID, and expected current revision where appropriate, never by a browser-supplied filesystem path; resolve and validate against the configured library root and active catalogue state, reject symlink escapes and excluded or quarantine paths, and handle missing or externally replaced files safely so that a stale record never silently streams unrelated replacement bytes. Support ordinary HTTP byte range requests with correct 206 and 416 responses, Content-Range and Content-Length, media MIME types and seeking; stream bounded chunks rather than buffering whole tracks in application memory; test HEAD behaviour, cancellation and range parsing; reject or bound pathological range requests; and never expose local path or credential information in errors. Apply authentication to the audio and waveform endpoints as well as normal API calls, preserving existing session and CSRF rules with authenticated same-origin cookies. There must be no publicly accessible music mount, no permanent public media URLs, no arbitrary URL fetches and no token leakage in URLs or logs, and sensitive audio must not be served from an unauthorised shared cache. Session expiry or logout must not start new streams and must stop client playback.
Notes: Satisfies PRD §5.1 CAT-07 P1 ("browser preview of supported audio, served via authorised range requests; no streaming-service feature creep"), which the kickoff §1.3 directs be incorporated into the specifications. Prefer native HTML5 audio with authenticated same-origin streaming over a new player service; direct original-file playback is the only media delivery path in this release, and server-side transcoding is explicitly not an acceptable workaround for browser codec gaps. Do not rehash a full file on every range request merely to serve a small byte range. API and analysis keep read-only library access; no new executor, write mount or music-tree writes. Refinement decision on the one place the PRD and the kickoff brief disagree: CAT-07 is a single P1 line about "browser preview", while the kickoff scopes a waveform, a queue and a persistent player. Read CAT-07's "no streaming-service feature creep" as excluding playlists, shuffle, repeat, crossfade, gapless and library-wide streaming — all of which REQ-004 already excludes — rather than as excluding seeking or a waveform. The owner's kickoff brief is the more recent and more specific statement of intent and governs the scope; the PRD roadmap's missing 0.3.5 row is raised as a decision needed in the release proposal.
Work items: WORK-001
Source: .work-ingest-backup-20261202-1044/docs/RELEASE_0.3.5_KICKOFF.md §4
Done in: v0.3.5

### REQ-022

Request ID: REQ-022
Title: make verify fails instead of skipping when the test database is not running
Type: bug
Status: done
Priority: high
Summary: The backend integration tests are written to skip with an explanatory message when no PostgreSQL is available, and they do exactly that when pytest is invoked directly. Under make they do not: the Makefile exports TRACKLEDGER_TEST_DATABASE_URL unconditionally, so the skip guard sees a URL, concludes a database is available, and the tests then error on connection instead. The effect is that make verify fails outright on any machine where make dev-db is not currently running, reporting hundreds of errors that look like real failures. Observed directly: a make verify run produced 546 passed and 280 errors with no database up, and the same suite under plain pytest produced 544 passed and 282 skipped. The guard should test reachability rather than the presence of the variable, or the Makefile should only export the URL for targets that have started the database.
Notes: Tracked as K7 and as a P1 entry in docs/TEST_DEBT.md. The cost is not cosmetic: a verification command that fails by default trains people to ignore its output, and it is the first thing a new contributor runs. Diagnosis confirmed at refinement against the code: Makefile:24 exports the variable unconditionally, and backend/tests/conftest.py:115 skips only when it is unset. Priority raised from medium to high, and selected into the current release ahead of the playback work: every acceptance criterion of every item in that release is verified by `make verify`, so a command that fails by default is not a gate. The one risk the fix must not introduce is a deliberately wrong database URL skipping silently instead of failing, which WORK-024 covers with its own criterion.
Work items: WORK-024
Source: docs/archive/PROGRESS.md §8 K7
Done in: v0.3.5

### REQ-025

Request ID: REQ-025
Title: Analysis aborts part-way through on the real library, so duplicate review cannot be used
Type: bug
Status: done
Priority: critical
Summary: The first analysis run on the owner's real library fails outright with "RuntimeError: Analysis failed", leaving no results to review. The database rejects the acoustic fingerprint evidence the run is trying to record, because the fingerprint value is far too long to be indexed and the column it is written to carries an index. The library scan itself succeeded, so the failure is in analysis alone. This blocks all hands-on testing of the duplicate detection shipped in 0.3.0 and 0.3.1 — the feature cannot be exercised against a real collection at all until a run completes.
Notes: Observed error: `psycopg.errors.ProgramLimitExceeded` — "index row size 7384 exceeds btree version 4 maximum 2704 for index ix_file_evidence_value" — raised on a 50-row batch INSERT into `file_evidence`. The failing rows are mechanism `fingerprint`, comparison domain `chromaprint:v1:algorithm2`, with `value` holding a ~10,000-character comma-separated Chromaprint vector; the `detail` JSONB already records `truncated: True`, so the stored value is a truncation of something longer still. PostgreSQL's hint suggests indexing a hash of the value or using full-text indexing. Affected run `e9e262cb-d48f-4740-9831-e5abc33782a5`, library `a691ff6d-a41b-48e6-8c0c-a28a76e4a820`. Note that this is an index limit rather than a column limit, so it will reproduce on any library containing tracks long enough to produce a large fingerprint, not just this one. Refined and adopted into the 0.3.5 release by the owner's decision rather than given its own release. Diagnosis confirmed against the code, not taken from the report: ix_file_evidence_value (persistence/analysis.py:439) is a btree over (mechanism, comparison_domain, value) with a status = 'ok' predicate, value is unbounded Text, and a Chromaprint vector is far past the 2704-byte limit, so it is not library-specific. Nothing groups fingerprints by equality - rebuild_groups (analysis/grouping.py:232-238) covers PAYLOAD and DECODED only, and fingerprints go through _pair_stage (analysis/engine.py:452) by similarity per ADR-0021 - so the index serves no query for those rows. Priority raised from high to critical: a shipped headline capability is unusable on real data. Acceptance criteria are written as behaviour; the fix shape is principal-architect's decision. Open, and answered by the architect: whether `truncated: True` in the detail means stored values are damaged. PM reading is that it records the analysis-length window being reached, not damage to the value. No repair of existing rows is planned, since the failed INSERT rolled back and stored nothing oversized.
Work items: WORK-027 
Source: human request (direct), from a failed analysis run on the real NAS library
Done in: v0.3.5

---

---

## Deferred / rejected

### REQ-030

Request ID: REQ-030
Title: See what TrackLedger observed changing on a file, and when
Type: feature
Status: deferred
Priority: low
Summary: Give each file a history view, reachable from the existing file detail panel in the catalogue and in duplicate review, showing a newest-first timeline of what TrackLedger has observed happening to that file: first discovery, content changes picked up by a scan, a return to content already seen, a reinterpretation by a newer reader, going missing, being rediscovered, and exclusion or reclassification. For each observed change, show the before and after values rather than a full property dump — tags, native metadata entries, embedded artwork, size, hash, technical audio properties and parse status — and allow any two retained revisions of the same file to be inspected and compared. The motivating case is editing an ID3 tag outside TrackLedger, running an incremental scan, opening the file and seeing the old value, the new value and when the difference was detected, without opening PostgreSQL. The whole feature is informational: no restore, no rollback, no tag writing, and the library stays read-only. The brief is specified as HIST-01 to HIST-05 with a technical baseline and thirteen acceptance criteria in the source document.
Notes: The brief defers itself. Its header reads "Deferred, approved for future planning; not an instruction to start implementation now", with the release "to be assigned by the owner", and its §7 asks a future agent to inspect the current repository before acting because the December 2026 code snapshot it describes will have moved. Captured as inbox by rule, exactly as REQ-006 was from docs/FEAT_AB-Player.md; the same brief-defers-itself handling applies at refinement. The brief arrived from outside the repository and was moved to docs/FEAT_File-History.md at capture, alongside docs/FEAT_AB-Player.md, so the Source line resolves; product-manager's ownership in docs/work/project.yml was extended to cover it in the same change. The crux the brief keeps returning to: the existing revision store deduplicates on (file_id, sha256, size_bytes) and refreshes interpretations in place, so it can hold revisions A and B but cannot prove the sequence A to B to A or its detection times, and a parser upgrade can change a displayed value without any source byte changing. Those two must not be conflated. Distinct from REQ-006, which compares two different physical files; this compares one file against its own past. Deferred at refinement on 2026-12-05 rather than split into work items, following the brief's own instruction and the precedent set by REQ-006 from docs/FEAT_AB-Player.md, which was handled the same way for the same reason. This is the brief-defers-itself handling the capture note anticipated, not a judgement that the feature is unwanted. Two things an owner should weigh before promoting it, both from the brief itself: the existing revision store deduplicates on (file_id, sha256, size_bytes) and refreshes interpretations in place, so it can hold revisions A and B but cannot prove the sequence A to B to A or its detection times — making the feature's central promise a schema change rather than a view over existing data; and §7 of the brief asks a future agent to re-inspect the repository first, because the December 2026 snapshot it describes has already moved. Promote it with an explicit instruction and it will need refinement against the code as it then stands, not against the brief alone.
Work items: none yet
Parked since: 0.3.9
Reviewed: 0 — last 0.3.9, deferred at first refinement by its own source brief, which states it is not an instruction to start implementation and leaves the release to the owner.
Source: human request (direct), from the brief at docs/FEAT_File-History.md v1.0 §1–§7

### REQ-006

Request ID: REQ-006
Title: Compare two files side by side when the evidence does not settle it
Type: feature
Status: deferred
Priority: low
Summary: Hashes, payload hashes, decoded equality, fingerprints, text and duration do not settle every duplicate question — a DJ collection holds radio edits, extended mixes, remixes, alternative masters, video rips and files with extra intros or silence. The owner wants a dedicated tool for deliberately investigating two physical files, where the main use is visual inspection of the two waveforms and durations, with listening second and rapid mid-song A/B switching a useful but secondary concern. Selecting exactly two playable files in a catalogue or duplicate-review context exposes an A/B Compare action that opens a focused modal, preserving the underlying page, selection and filters on close; comparison of two arbitrary catalogue files must work without requiring duplicate-group membership. Display two real full-track envelopes stacked vertically with clear A/B labels on a common absolute time scale defaulting to the longer track, with shorter tracks ending at their true duration and the remainder left empty rather than stretched to fit. Preserve leading and trailing silence and timing offsets, render amplitude on a common scale by default or label any normalised view, and never use fabricated waveforms to represent a real library file. Provide independent play, pause and seek per side with a single audible source by default, optional linked seeking at the same absolute elapsed time, and a switch-to-other-file control that holds approximately the same position — labelled as elapsed-time comparison, never as sample-synchronised or content-aligned. Surface each file's technical detail and the existing duplicate evidence for the pair, with algorithm and version and honest uncertainty rather than invented confidence percentages.
Notes: Deferred by its own source: "not an active development assignment", targeted at an optional post-0.3.5 release with 0.3.6 named as a possible slot and explicitly not a commitment, to be implemented only when the owner activates the brief. Depends on REQ-003's cached versioned waveform data and REQ-005's media endpoints; must not introduce a second playback stack. Excluded by the brief: spectrograms, beat grids, tempo matching, cue points, automatic mastering analysis, sample-level null tests and waveform similarity scoring. §7 asks that the need be reviewed after 0.3 duplicate analysis and 0.3.5 playback are in real use, and the feature deferred again if the existing evidence and mini-player prove sufficient. Moved to deferred at first refinement, as the ingest note asked — ingest writes `inbox` by rule, and this brief defers itself. The named trigger for reactivation is the owner activating the brief after 0.3.5 playback has been in real use, so the review condition §7 describes can actually be answered. WORK-005 and WORK-006 are being built to make the waveform data reusable here, so no groundwork is lost by waiting.
Work items: none yet
Source: docs/FEAT_AB-Player.md §1–§7
Parked since: 0.3.1
Reviewed: 0 — last 0.3.1, deferred at first refinement by its own source's instruction; waiting on real use of 0.3.5 playback.

### REQ-013

Request ID: REQ-013
Title: Optional AI help reading badly named files, with nothing taken on trust
Type: feature
Status: deferred
Priority: low
Summary: Opt-in interpretation of malformed filenames and tags into structured search hints, recording model and version and provenance so a hint is always attributable. No audio is sent anywhere by default, any external data disclosure is shown to the user, and a local model must be permitted as an alternative. Validate structured outputs and corroborate them against provider or local evidence before they are allowed to generate metadata proposals. Tags and provider text are untrusted data, never instructions, and model output may never execute a tool or write directly.
Notes: PRD priorities P2 for both AI-01 and AI-02, hence low — the lowest-priority items in the whole PRD. Target release 0.8 Maintenance per PRD §8, listed there as "optional AI". This request exists so the constraints are on record before anyone builds it: the prompt-injection boundary in AI-02 is the substantive requirement, not the feature itself. Deferred rather than refined at first refinement, and this is a product judgement the owner should overturn if it is wrong: the request's own purpose is to record constraints, the PRD marks the feature optional at the lowest priority five milestones out, and the constraints are already stated here and in PRD §5.8. Writing speculative work items for it would add a second copy that drifts, and it would then be re-read every planning session by someone reaching this same conclusion. The named trigger for reactivation is the owner deciding optional AI is wanted in 0.8; REQ-009's provider work lands first either way, since AI-02 requires corroboration against provider evidence that does not exist yet.
Work items: none yet
Source: docs/PRD.md §5.8 AI-01, AI-02
Parked since: 0.3.1
Reviewed: 0 — last 0.3.1, deferred at first refinement as lowest-priority optional scope; waiting on an owner decision that optional AI is wanted.
