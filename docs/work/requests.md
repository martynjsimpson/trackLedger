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
| `partially-done` | Some outcome shipped; meaningful scope remains. Reviewed every planning session — file under `### REQ-046
Request ID: REQ-046
Title: Should saying no to a tag value apply to every copy that offers it?
Type: improvement
Status: needs-refinement
Priority: medium
Summary: When you decline a suggested value, such as the genre "House" from one copy, TrackLedger remembers it for that copy only. If a different copy offers "House" for the same file, or the first copy changes, you are asked again and a simulation may propose it again. Remembering the value would mean fewer repeat questions, but would also hide it if a better source later suggested the same thing. Should a decline apply to the value wherever it comes from, or only to the copy it came from?
Notes: Found while fixing WORK-052 in 0.4.1. The decline is matched on target and source revision in backend/trackledger/analysis/inheritance.py and planning/evaluate.py. A rejected proposal behaves differently: it stays rejected only while its evidence is unchanged (ADR-0033).
Work items: none yet
Source: 0.4.1 release finding
Parked since: 0.4.1
Reviewed: 0

---

### REQ-047
Request ID: REQ-047
Title: The security check blocks publishing over a flaw that has no fix yet
Type: maintenance
Status: needs-refinement
Priority: high
Summary: The automated security check now fails on every branch because of a newly published flaw in Pillow, the library that makes cover-art thumbnails. We are on the newest version and no fix has been released. The flaw is in a feature TrackLedger never uses, so it looks unreachable, but a tagged release cannot be published until the check passes. Should we wait for a fixed Pillow, or accept this one flaw by name until there is one?
Notes: CVE-2026-137940, GHSA-rr9w-vmjp-9cg9, Pillow 13.0.0. It needs an ImageMath divide or modulo by -1. TrackLedger uses Pillow only in backend/trackledger/catalogue/artwork.py, to open and thumbnail. Accepting it means adding --ignore-vuln GHSA-rr9w-vmjp-9cg9, with the reason, to the pip-audit step in .github/workflows/ci.yml (devops-engineer), and removing it once a fix ships. Left alone by the 0.4 crunch because loosening a security gate is the owner's decision.
Work items: none yet
Source: 0.4.0 pull request, CI
Parked since: 0.4.1
Reviewed: 0

---

## Refined requests`, and record what's left in `Notes:`. |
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

### REQ-038
Request ID: REQ-038
Title: Several things can only be checked by hand, because the browser test layer was never built
Type: improvement
Status: needs-refinement
Priority: medium
Summary: A growing class of things about this product cannot be checked automatically at all, and the pattern is now clear enough to decide about. Anything to do with how the interface actually lays out - whether a label is cut off, whether a row got taller, whether a control is reachable - has to be checked by a person driving a browser, and then the result is written into a release record where it is true of one moment and never re-checked. The 0.3.10 release is the clearest case: its two headline guarantees about badges and row heights were proven by one person taking measurements at four window widths, and nothing will notice if a later change breaks them. The technical architecture has specified the answer since the beginning - a Playwright journey covering login, scan, review, simulation and approval - and it has never been built, so every release pays the cost again and a whole class of tests gets written down as undoable instead. Building it means a new dependency and continuous-integration work. Is it worth doing now, and if not now, then when?
Notes: Raised by product-manager during the 0.3.10 planning session, from evidence in three places that turned out to be the same finding. docs/TECHNICAL_ARCHITECTURE.md §11 specifies the layer under "E2E" - Playwright, login to scan to review to simulation to approve with no writes, then explicit execute on a disposable fixture, verify and restore, with the rule that a real media element exists only there - so this is planned architecture that was never built rather than a new proposal, and §11 is also where the decision to build it would be recorded as satisfied. The 0.3.10 release record states the limitation directly: frontend/vitest.config.ts sets environment node with jsdom opted into per file, jsdom performs no layout, and frontend/tests/playback/player.test.tsx therefore stubs getBoundingClientRect with a literal DOMRect. docs/TEST_DEBT.md already carries entries whose stated answer is this layer, including the 0.3.10 P1 entry naming Playwright and §11 explicitly, and an older entry recording that a browser journey is outside CI. The bearing on work already queued is why this is asked now rather than later: WORK-040 has to decide 39 test-debt entries on their merits, and for an entry that can only be covered in a browser the verdict depends entirely on this answer - dropped as undoable, or written against a layer that exists. WORK-040 is deliberately not blocked on it and proceeds either way, dropping those entries with this request cited as the reason, so the decision stays visible rather than being absorbed as a silent refusal. A new dependency is a principal-architect consult trigger per docs/work/project.yml, so the shape is the architect's to specify once the ambition is chosen; the ambition is the owner's.
Work items: none yet
Source: product-manager, during the 0.3.10 planning session, from docs/TECHNICAL_ARCHITECTURE.md §11 and the 0.3.10 release verification record
Parked since: 0.3.10
Reviewed: 2 - last 0.3.11, still waiting on the decision asked at the end of the Summary. One thing changed in its favour and one against. In favour: 0.3.11's WORK-039 found a defect that only a browser could have caught - the catalogue table's state badge column is unreachable at 390 pixels, which a layout-blind test recorded as "0 of 52 clipped" - so the cost of not having this layer is now a concrete shipped defect rather than a projection. Against: nothing, except that 0.3.11 dropped the entries that needed it with this request cited, so the decision stayed visible exactly as intended and nothing is silently stuck. Note the adjacent request raised this session, REQ-045, on tests whose reach is narrower than their name; the layout half of that pattern is this question, and answering this one answers part of that.

---

### REQ-034
Request ID: REQ-034
Title: Two people, or two agents, running the tests at once corrupt each other's run
Type: improvement
Status: needs-refinement
Priority: medium
Summary: Running the test suite twice at the same time against the same machine makes both runs fail, with a scatter of unrelated integration errors rather than anything that says "something else is already running". It cost an hour during the 0.3.5 release, where the natural reading of the failures was that the change under test had broken something. It is not only an agent problem: two people on one machine, or one person running the suite while an editor's test runner does the same, hit it identically, and an unattended planning-and-delivery loop driving sessions concurrently would hit it every time. Three ways out were identified, and they differ by about an order of magnitude in both effort and effect — give each run its own schema or database so concurrent runs simply work; take an advisory lock so the second run waits instead of interleaving; or detect another run and fail loudly with an explanation, which is the cheapest and would have saved the hour on its own. Which of those three should we build?
Notes: Mechanism, for whoever picks it up. backend/tests resets the public schema to get a clean database (`_reset_schema` in conftest.py), so two concurrent runs will always corrupt each other — the observed symptom was `UniqueViolation on pg_type_typname_nsp_index ... alembic_version` with two `make verify` runs and a separate pytest invocation live at once, producing 58 failures and 54 errors unrelated to any change under test. Nothing warns and nothing prevents it. Related to WORK-024 in subject but not in scope: that item made `make verify` meaningful when run once, and said nothing about running it twice, and it should not be stretched to cover this. Raised as a decision rather than refined straight into a work item because the 0.3.5 release coordinator judged the choice between the three approaches a genuine one for the owner, and a recommendation is on the record alongside it: the loud failure is the cheapest and recovers most of the cost, while a per-run database is the only option that makes concurrency actually work and would be needed before `/work-crunch` could be used. The mechanism itself is principal-architect's to specify once the ambition is chosen. Checked again on 2026-12-06 and nothing has changed in the repository: backend/tests still resets the public schema in `_reset_schema`, nothing warns and nothing prevents a second concurrent run. One new data point for whoever answers - the 0.3.10 release was delivered by several agents working in sequence rather than in parallel, so the hour this cost in 0.3.5 has not recurred, which is evidence that the cheapest option would have been sufficient so far rather than evidence that the problem has gone.
Work items: none yet
Source: docs/work/active-release.md 0.3.5 deferred item "Integration tests share one development database and cannot be run concurrently"
Parked since: 0.3.9
Reviewed: 3 - last 0.3.11, still waiting on the choice between the three approaches asked at the end of the Summary, and still deliberately not refined on a recommendation: they differ by about an order of magnitude in both effort and effect, so picking one is a call about ambition rather than mechanism. Checked again and the repository is unchanged - backend/tests still resets the public schema in _reset_schema, nothing warns and nothing prevents a second concurrent run. One new data point, and it cuts against the cheapest option for the first time: 0.3.11 is the release where WORK-049 was raised to separate the dev stack's port from the disposable test database's, and that item and this request are two halves of the same hazard. If WORK-049 is built, the loud-failure option becomes less necessary and the per-run database option becomes easier to reach. Worth answering this before WORK-049 is scheduled rather than after, so the two are not solved twice.

### REQ-035
Request ID: REQ-035
Title: SECURITY.md and NOTICE have no owner, so no agent may change them
Type: maintenance
Status: needs-refinement
Priority: low
Summary: The half of this that was actually costing something is resolved: CONTRIBUTING.md now has an owner, so the piece of work that was stuck for want of a writer can proceed. What is left is the same gap on two smaller documents at the repository root - SECURITY.md and NOTICE - which no agent owns and therefore no agent may change. Nothing is currently waiting on either, so this is housekeeping rather than a blockage, but it will bite the first time one of them needs a line changed. Should SECURITY.md and NOTICE go to the same owner CONTRIBUTING.md went to, or somewhere else?
Notes: Established by reading the roster in docs/work/project.yml rather than inferred. The `owns` lists cover docs/PRD.md, the two docs/FEAT_ briefs, README.md and docs/work (product-manager); docs/TECHNICAL_ARCHITECTURE.md, docs/adr and docs/spikes (principal-architect); backend minus backend/tests; frontend minus its tests; backend/tests, frontend/tests, vitest.config.ts, fixtures and docs/TEST_DEBT.md (test-engineer); and the repo-level infrastructure files (devops-engineer). CONTRIBUTING.md appears in four agents' `reads` lists and in no agent's `owns`. docs/archive is also unowned, but deliberately and for a stated reason — it is frozen history and the one thing that must never happen to it is a write — which is why that case does not generalise. This cannot be fixed from inside a planning session: the roster is a manifest fact and the work model forbids editing project.yml as a side effect of anything else, so the change is `/work-init --repair` once the owner has decided. WORK-029 is blocked on this and is the concrete cost of leaving it open; it is a low-priority chore, so the cost today is small, but the next policy change to CONTRIBUTING.md hits the same wall. Updated on 2026-12-06: the CONTRIBUTING.md half of this request is answered and applied. docs/work/project.yml now lists CONTRIBUTING.md under principal-architect's `owns`, with a manifest comment recording it as the owner's decision of December 2026 and naming WORK-029 as the item it unblocked. WORK-029 is accordingly moved from `blocked` to `ready` this session and now names principal-architect as its agent. Priority lowered from medium to low at the same time, because the medium was justified by WORK-029 being stuck and nothing is stuck now. CHANGELOG.md and VERSION remain unaffected - they are written by the release coordinator rather than by any agent in the roster. Whoever answers this should know the same constraint as before: the fix is `/work-init --repair` once the owner has decided, since the roster is a manifest fact and no command may edit project.yml as a side effect of something else.
Work items: none yet
Source: product-manager, during the 0.3.9 planning session
Parked since: 0.3.9
Reviewed: 3 - last 0.3.11, unchanged: only the SECURITY.md and NOTICE question remains and nothing is waiting on it. The CONTRIBUTING.md half stayed answered and proved its worth this release - WORK-029 shipped in 0.3.11 precisely because principal-architect now owns that file, and WORK-049 will need the same ownership to correct the paragraph it added. Still housekeeping rather than a blockage. Note for whoever answers that there is now a second manifest decision waiting alongside this one, REQ-042 on whether the frontend lockfile is a version mirror; both need `/work-init --repair` and both are the owner's, so they are cheaper answered together than separately.

### REQ-036
Request ID: REQ-036
Title: Release branches are named two different ways, and one of them is now the tooling default
Type: chore
Status: needs-refinement
Priority: low
Summary: Release branches exist in two shapes in this repository. Four releases were cut on branches named after the version alone - `0.3.6` through `0.3.9` - while 0.3.5 and now 0.3.10 used `release/trackledger-<version>`, which is what the release tooling produces and the only shape it can produce from the project side. Nothing breaks either way, since the tag rather than the branch is what the release pipeline watches, so this is about the branch list being legible rather than about a failure. Since both of the last two releases used the long form and the tooling cannot be configured away from it, the recommendation is to adopt it and leave the older short-named branches as they are. Is that agreed?
Notes: Raised by the 0.3.5 release coordinator while reconciling the work files, as a thing to decide alongside the four unrepresented releases. Worth knowing before answering: the short form is what the owner has actually been using, and the long form is what the release command generates and cannot be configured away from the project side — docs/work/project.yml carries no branch-name template, only `delete_branch`, so adopting the short form means renaming each release branch by hand or asking for a template field in the tooling. Keeping the long form costs nothing and makes the next four releases consistent with 0.3.5 and with the documentation; adopting the short form matches recent practice and is what the branch list mostly shows today. Either answer is cheap to apply going forward and neither is worth rewriting history for: existing branches are kept rather than deleted on this project, so both shapes will remain visible whichever is chosen. Updated on 2026-12-06, and the factual position has moved since this was written. At capture, the four most recent releases used the short form and the long form was the one about to appear; 0.3.10 has since been cut on `release/trackledger-0.3.10`, so the long form is now what the two most recent releases of record used and is current practice rather than a prediction. That removes the only argument the short form had, which was that it matched what the owner was actually doing. Nothing is being asked for in work terms: the tooling already produces the long form, `delete_branch: never` means existing branches of both shapes stay visible whichever way this goes, and adopting the short form would mean renaming a branch by hand every release or asking for a branch-name template the plugin does not offer. The question is narrowed to a yes or no for that reason - it is cheaper to answer than the original either-or, and a no is still a real answer that would mean asking for the template field.
Work items: none yet
Source: docs/work/active-release.md, release coordinator's reconciliation note of 5 December 2026
Parked since: 0.3.9
Reviewed: 3 - last 0.3.11, still open and narrowed further by evidence rather than by argument: 0.3.11 was cut on release/trackledger-0.3.11, so the long form is now what the three most recent releases of record used. The short form's only remaining argument - that it matched what the owner was actually doing - has been gone for two releases. This is a yes or no, no work follows from yes, and a no means asking for a branch-name template the plugin does not offer. Of the four standing questions in this intake it is the cheapest to answer and the least consequential either way; it is recorded again rather than escalated because two checks is not yet five, but it would be reasonable to simply say yes and close it.

### REQ-041
Request ID: REQ-041
Title: The changelog stopped saying which versions actually shipped
Type: chore
Status: needs-refinement
Priority: low
Summary: The changelog used to mark a shipped version with `(Released)` in its heading, and it stopped doing so after 0.3.9. Entries 0.3.5 through 0.3.9 carry the marker; 0.3.10 and 0.3.11 do not, although both shipped. The effect is that the changelog can no longer be read to tell a released version from an unreleased one — a missing marker and a version that never went out look identical. Nothing in the contribution guide or the manifest asks for the marker, so there is no rule anyone broke and no rule to follow. There are two ways out and they point in opposite directions: mark every shipped entry and keep the marker as a real signal, or drop it from the five older entries and let the git tag be the record of what shipped. The second is cheaper, needs no rule, and is already how the two most recent entries read. Which would you like?
Notes: Raised by the 0.3.11 release coordinator at closeout, having found it while writing that release's entry. Not fixed during the release for a stated reason worth keeping: adding the marker to 0.3.11 alone would have implied 0.3.10 never shipped, and amending already-released entries is not a release-time call. Worth knowing for whichever answer is chosen — the tag is already an unambiguous record, since the release workflow triggers on a `v*` tag push and refuses a tag that disagrees with VERSION, so a tag existing is strong evidence a version shipped. If the marker is kept, it needs a line in CONTRIBUTING.md saying who adds it and when, or it will lapse again the same way; that document is principal-architect's. If it is dropped, the five older entries are edited once and nothing further is owed. Either answer is a small, self-contained piece of work.
Work items: none yet
Source: docs/work/active-release.md 0.3.11 deferred item on the `(Released)` marker
Parked since: 0.3.11
Reviewed: 1

---

### REQ-042
Request ID: REQ-042
Title: A fourth file carries the version number and nobody keeps it current
Type: maintenance
Status: needs-refinement
Priority: low
Summary: The release process keeps three files agreeing with the version tag, and the release workflow refuses to build if any of them disagrees. There is a fourth file carrying the same number that nobody maintains: `frontend/package-lock.json` records its version twice and currently reads 0.3.9, so it has been stale since 0.3.10 shipped. Nothing is broken by this today and no image is wrong — the lockfile's version field is not what `npm ci` compares — which is also why it went unnoticed for a release. The question is whether that is an acceptable state. The project's own convention is that there is one version and one check, so a fourth file holding a stale copy of the same fact is exactly the drift the three-file check exists to prevent. Should the lockfile be brought into the maintained set, or should it be recorded deliberately as a file whose version field is not maintained?
Notes: Found by the 0.3.11 release coordinator while writing the version bump, and left untouched because an undeclared mirror is a manifest decision rather than a release-time judgement call. The mechanics differ between the two answers and are worth knowing before choosing. Adding it to `version.mirrors` in docs/work/project.yml means a release must regenerate rather than hand-edit it — `npm version --no-git-tag-version` updates both occurrences correctly — and changing the manifest is the owner's step through `/work-init --repair`, since no agent may edit it. Recording it as unmaintained is a defensible position many projects take, costs nothing, and needs only a line saying so where a reader would look. What is not defensible is the current state, which is the one option that states nothing: undeclared and silently stale. Note that this is the second manifest decision waiting on the owner alongside REQ-035, and both are cheap to apply once answered.
Work items: none yet
Source: docs/work/active-release.md 0.3.11 deferred item on frontend/package-lock.json
Parked since: 0.3.11
Reviewed: 1

---

### REQ-043
Request ID: REQ-043
Title: There is a status badge in the design that no deployment can ever show
Type: improvement
Status: needs-refinement
Priority: medium
Summary: The system status page has a "Degraded" state. It is defined in the backend, ranked in the precedence that decides the overall verdict, and drawn in the interface as a yellow warning badge — and nothing in the application can ever produce it. Every check reports OK, FAILED or UNKNOWN, so the degraded branch is unreachable and no user will see that badge however the system is behaving. This matters more than a piece of dead code, because a partially working subsystem is a real condition and the status page's own description promises to say which part is degraded. So either something should report it — a subsystem that is up but impaired, reported as impaired rather than as working — or the state should come out of all three places. Leaving it is the only option that keeps a promise the product cannot keep. Which would you like: should some check start reporting degraded, and if so which conditions count as degraded rather than failed?
Notes: Verified rather than reported — the 0.3.11 release coordinator confirmed it in the source. CheckState.DEGRADED is defined at backend/trackledger/api/status.py:64 and ranked at line 115 in `_worst()`'s precedence between FAILED and UNKNOWN; frontend/src/components/StateBadge.tsx:15 renders it as "Degraded" with a yellow "!" glyph. All twenty-one `state=` assignments in status.py are OK, FAILED or UNKNOWN, and the aggregate at line 442 can only return a state its inputs carry. The status page docstring at lines 11-12 is what makes this a product question rather than a cleanup: it promises to say which part is degraded. Routed here rather than straight to the backlog because answering it means deciding what "degraded" means for this product — which conditions are impaired rather than broken — and that is product intent, not mechanism. One refinement note to carry forward: WORK-039's criterion called this "a degraded quality verdict", which conflated two unrelated vocabularies — QualityVerdict in backend/trackledger/analysis/keeper.py:88 is BETTER, WORSE, EQUAL or INCOMPARABLE and has no degraded member at all. That criterion was unsatisfiable as written on both counts, which is why it was met by rendering a supplied payload rather than by reaching the state. Whichever way this is answered, the two vocabularies must not be conflated again.
Work items: none yet
Source: docs/work/active-release.md 0.3.11 deferred item on CheckState.DEGRADED
Parked since: 0.3.11
Reviewed: 1

---

### REQ-044
Request ID: REQ-044
Title: An operator can set the analysis concurrency limit and nothing happens
Type: improvement
Status: needs-refinement
Priority: medium
Summary: There is a documented setting for how many analysis jobs run at once. An operator can set it, the application accepts it without complaint, and no code reads it — so the value has no effect. That is worse than the setting not existing, because it invites someone to tune it and then to reason about behaviour from a number that does nothing. Two ways to resolve it, and they are genuinely different pieces of work: implement the limit so the setting means what it says, or remove both halves so nothing promises a control the product does not have. The one thing not to do is leave a documented knob that does nothing. Which would you like, and if it should be implemented, is bounding analysis concurrency actually wanted behaviour on the target hardware?
Notes: `TRACKLEDGER_ANALYSIS_CONCURRENCY` exists in backend/trackledger/config.py and is described in .env.example; nothing in the trackledger package consults it. Found during 0.3.11. Two owners either way: backend-developer for the setting itself, devops-engineer for the .env.example entry, so whichever answer is chosen the work spans an ownership boundary and needs both named. Routed here rather than refined on a recommendation because the choice is about ambition rather than mechanism — implementing a concurrency bound is real work with a real design question behind it (what the bound interacts with, and whether it belongs with ADR-0019's one-library-operation-at-a-time rule), while removing it is a few minutes. Worth weighing alongside WORK-025, the spike on analysis throughput and resource cost on the real 50,000-file library: if that spike is going to be run, it is likely to produce the evidence that says whether a concurrency bound is wanted and what its default should be, which would make answering this question cheaper and better-informed afterwards. That is a sequencing observation, not a dependency — removing the dead setting needs no spike.
Work items: none yet
Source: docs/work/active-release.md 0.3.11 deferred item on TRACKLEDGER_ANALYSIS_CONCURRENCY
Parked since: 0.3.11
Reviewed: 1

---

### REQ-045
Request ID: REQ-045
Title: Tests keep passing while blind to the thing they were named for
Type: improvement
Status: needs-refinement
Priority: medium
Summary: Three times now a test has passed for the whole life of a feature while being unable to see the failure it was written to catch, and in each case nothing failed to tell anyone. A badge-clipping check compared each badge against its own box and so could not see a badge clipped by a container that does not scroll, which is why 0.3.10 recorded "0 of 52 clipped" for a column that could not be reached at all. A route-guard test saw 6 of 46 operations, because the framework hides routes included from sub-routers in the place that test was looking — so forty operations were unguarded by assertion for as long as it existed. And one test has never run on this machine at all, because it needs a filename the Mac filesystem refuses; it runs on Linux, so the coverage exists, but no local verification run will ever exercise it. These are not three bugs to fix — two are already fixed and the third is working as intended. They are one pattern: a green test whose reach is narrower than its name, which is the one failure mode a test suite cannot warn about, because the signal it gives when blind is identical to the signal it gives when satisfied. Is it worth adopting a practice against this, and if so which — requiring that a new test be shown to fail against the unfixed behaviour before it is accepted, or something lighter?
Notes: Raised by product-manager at 0.3.11 closeout, grouping three entries from that release's deferred block and the note the release coordinator addressed to this step directly. Worth knowing that the project already does the strongest version of this in places and calls it out when it does: WORK-039's Drawer and Modal tests were required to be shown load-bearing by removing the theme and watching them fail, and 0.3.11's concurrency fix was verified by reproducing the CI error against the unfixed code first. So the practice exists as a habit in the best work and is absent as a rule, which is exactly the shape of thing worth deciding about rather than hoping for. Three things bear on the answer. CONTRIBUTING.md gained a "What earns a test" section in 0.3.11 which sets an admission test for whether a test is worth writing — this is the adjacent but different question of whether it does what it claims, and that section is the natural place for an answer to live; the document is principal-architect's. REQ-038, the open question of whether to build the Playwright layer, overlaps for the layout half specifically: the badge case is unreachable without a browser, so an answer there changes what is possible here but does not settle the general pattern, which is not about layout. And the macOS case is a third category again — not a blind test but a test that cannot run where it is most often run, which argues for knowing which tests a local verification run does not cover rather than for changing any test. An answer may reasonably be "no practice, this is what review is for"; that is a real answer and cheaper than the alternatives.
Work items: none yet
Source: docs/work/active-release.md 0.3.11 deferred items on the badge measurement, the vacuous route-guard test, the macOS-only test, and the release coordinator's closing note
Parked since: 0.3.11
Reviewed: 1

---

## Refined requests

### REQ-039
Request ID: REQ-039
Title: A failed job tells you nothing about why it failed
Type: improvement
Status: refined
Priority: medium
Summary: When a job fails, the job activity log shows that it failed and nothing more — the details it would need to be diagnosable are either absent or never reached the screen. The motivating case is waveform generation failing intermittently (REQ-040): the failure is visible, the cause is not, and there is nothing to copy out and act on. What is wanted is a failed job that explains itself: what it was working on, how far it got, and what went wrong, in enough detail that the failure can be investigated afterwards without going into PostgreSQL or the container logs. The practical test is whether a person can look at a failed job in the interface, copy what it says, and hand it to someone as the starting point of a diagnosis.
Notes: Grounding for whoever picks this up, from reading backend/trackledger/api/job_table.py as it stands. The `_ROWS` query builds a `result` column from a CASE expression whose arms are all success-shaped — "Waveform recorded", "Superseded", step and pair counts — so for a failed job none of them match and `result` comes back null. The only failure-side field is `error`, coalesced from `j.error` and `s.error`, which means whatever a worker happened to record there and nothing about progress or subject. Whether the gap is that workers record too little, that the query exposes too little, or that the interface does not show what exists is exactly what needs establishing first; this request should not be read as pre-judging that. REQ-040 is waiting on the outcome of this one for its evidence, so delivering this first is the point rather than an ordering preference. Priority set to medium rather than asked about: nothing is broken by the gap itself, but it is the thing standing between an intermittent failure and a diagnosis.
Work items: WORK-050
Source: human request (direct)
Notes (refinement, 0.3.11 closeout): Refined into WORK-050, one item rather than two. Checked against docs/PRD.md and the reference is not silent: §5.7 JOB-01 is P0 and asks for durable jobs carrying progress counts, stage, elapsed time and errors, so a failed job that shows none of those is an unmet P0 requirement rather than a new ask. That raises the standing of this request and is why it was refined rather than held for a decision. Not split into a backend and a frontend half, deliberately: this request's own framing is that where the gap sits has to be established first, and the frontend half cannot be specified before that answer exists, so splitting now would mean writing one item on a guess. The establishing step is the item's first acceptance criterion rather than a spike - it is bounded, needs no document, and a release that establishes something and fixes nothing is not what was asked for. Three agents are named because the criteria name paths in backend/trackledger/api, in the frontend and in the test tree; derived from the criteria rather than assumed from the request's subject, after 0.3.11 found a required-agents list that contradicted a selected item's own criteria.

---

### REQ-040
Request ID: REQ-040
Title: Waveform generation sometimes fails, and nobody knows why
Type: bug
Status: blocked
Priority: medium
Summary: Peak envelope generation — the job that produces a file's waveform — occasionally fails. It is intermittent rather than consistent, so some files get a waveform and some do not, and there is at present no account of what distinguishes the two. The cause is unknown because the failure leaves nothing diagnosable behind, which is the subject of REQ-039; the owner will supply an example of a failed job's details once that lands, and this request is expected to wait for it rather than be investigated speculatively beforehand.
Notes: The job kind in the code is `peak_envelope`, spelled that way in backend/trackledger/persistence/models.py and in backend/trackledger/api/job_table.py; it was reported as "peek_envelope", which is worth knowing so a search on the reported spelling finds this. The worker and the envelope itself live in backend/trackledger/media/peaks.py. Deliberately separate from REQ-039 rather than folded into it: one is a gap in what the system reports and is actionable now, the other is a defect whose cause is not yet known and whose investigation depends on the first. Do not start this without the example log — guessing at an intermittent failure is how the wrong thing gets fixed. Priority set to medium rather than asked about, on the reasoning that the frequency and the blast radius are both unknown; it is worth revisiting once the example arrives and says how often and for which files this happens.
Work items: none yet
Source: human request (direct)
Blocked on: WORK-050 shipping, and the owner then supplying the details of a failed peak_envelope job. The request's own instruction is not to investigate this speculatively beforehand, and until a failed job records what it was doing there is nothing to investigate - so this is a named dependency rather than a parked preference.
Parked since: 0.3.11
Reviewed: 0
Notes (refinement, 0.3.11 closeout): Classified bug / medium as captured and moved from inbox to blocked rather than refined, because the blocker is real and named: nothing can be specified about an intermittent failure whose cause is unrecorded. WORK-050 is the dependency and is `ready`, so this unblocks itself as soon as that ships and the owner pastes one failed job's details. Deliberately not refined into a speculative work item - the request says so in terms, and guessing at an intermittent failure is how the wrong thing gets fixed. Being `blocked` rather than `deferred` is the correct distinction here and means this is re-checked every planning session, which is what should happen: the moment WORK-050 ships, this becomes actionable.

---

### REQ-020

Request ID: REQ-020
Title: Choose which catalogue columns you see, and act on a selection in bulk
Type: feature
Status: partially-done
Priority: medium
Summary: CAT-09 asks for reusable combined filters, sorting, grouping and configurable columns, together with selecting all matching records across all pages and acting on them. Most of it shipped in 0.2 — filters, sorting, cross-page selection with exact scope and counts, and artist and album browsing with drill-down all work. Two parts never did. Configurable columns do not exist: the catalogue table has a fixed set of Artist, Title, Album, Format, Time, Rate, Size and State, and the user cannot add, remove or reorder them, which matters on a 50,000-file library where the useful column depends entirely on what is being reviewed. Bulk operations, as distinct from bulk review, also do not exist: a selection can be made across pages but nothing can be done to it. The columns half is now specified as WORK-023 and needs nothing further. The bulk-operations half cannot be: in a read-only product the only things that can be applied to a catalogue selection are duplicate review decisions, which already exist as bulk review, and from 0.4 the generation of proposals from a filtered set, which WORK-008 already covers. So — which operation should a cross-page catalogue selection actually perform that it cannot today?
Notes: Recorded as unbuilt in two places: docs/archive/PROGRESS.md states "configurable columns and bulk operations (as opposed to bulk review) are still unbuilt", and docs/archive/RELEASE_0.2_PLAN.md lists CAT-09's configurable columns under "Not done, and not claimed". Honest provenance: this requirement was missed by the /work-ingest verification pass, which classified PRD §5.1 as built from the presence of a working catalogue without reading the project's own record of what 0.2 did not finish. Priority lowered from high to medium at refinement, against the PRD's P0 label: the request's own note flags that the label and the actual urgency disagree, and the evidence supports the note — three releases have shipped without this blocking anything, and the missing half is a usability improvement on a library that is already reviewable. Raise it back if column choice is in practice what makes a 50,000-file review session workable. Kept at needs-refinement rather than refined because the bulk-operations half is a real product question, asked at the end of the Summary; WORK-023 can proceed regardless of the answer. Restated as a direct human request on 2026-12-05, which added two specifics the item does not currently pin down: the offerable set should cover any metadata, format, "Audio, measured from the file" or Identity field — the field groups the UI already shows per file — and the chosen set and its order should be stored client side rather than only for the session. Click-to-sort column headers were asked for in the same breath and are captured separately as REQ-028, since sorting itself already works. Refined further on 2026-12-05: the two specifics the owner added — the offerable set covering the file detail panel's own field groups, and client-side rather than session-only persistence — are now explicit acceptance criteria on WORK-023 rather than only prose here. Parked since and Reviewed are kept while the request is in a release, because the half that is parked is the unanswered question, not the work item. Partially done in 0.3.10, and what remains is two things rather than one. First, the original open question, unchanged: a cross-page catalogue selection can be made but nothing can be done with it, and which operation it should perform is the owner's to answer — it is the question at the end of the Summary and nothing in the repository settles it. Second, a narrowing that 0.3.10 introduced: WORK-023 shipped the Identity column group as SHA-256, path and state only, because the other Identity fields the file detail panel shows — metadata format, first seen, revision count, reader version — are not on the /files list payload and widening it is backend work on a 50,000-row response. That is a specified piece of work rather than a question, and it is captured as WORK-037 so this request is not the only record of it.
Work items: WORK-023
Source: docs/PRD.md §5.1 CAT-09
Done in: v0.3.10
Parked since: 0.3.1
Reviewed: 3 - last 0.3.11, and the two halves of what remains have now genuinely diverged, so this check records them separately. The Identity narrowing is covered and moving: WORK-037 was promoted from needs-refinement to ready this session without a criterion changing, so it is selectable for a release rather than waiting on a planning step. The bulk-operations question at the end of the Summary is not covered and cannot be, because it is a product decision and three sessions have now asked it without an answer - which is itself worth reading as evidence. The honest position after three checks is that a cross-page catalogue selection may simply have nothing useful to do in a read-only product: bulk review already exists, and from 0.4 generating proposals from a filtered set is WORK-008's. If that is right, the answer is to close this half as rejected rather than to keep asking, and the owner is being offered that explicitly rather than at the five-check escalation. Nothing is waiting on it either way - WORK-037 proceeds regardless.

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

### REQ-007

Request ID: REQ-007
Title: Simulate a cleanup plan and approve it before anything runs
Type: feature
Status: in-active-release
Priority: high
Summary: Nothing today turns duplicate and metadata evidence into a reviewable plan. The product needs to preview three distinct library states — observed, approved projected, and all-proposed projected — where projections are derived from actions rather than mutations of observed records. Define versioned rules for duplicate eligibility, keeper ranking, metadata preference and path naming, simulate them against real catalogue data, and show files affected, before and after values, and unresolved conflicts; storage savings projections are explicitly not required, because the goal is library quality and organisation. A simulation generates persistent proposals, and rerunning the same policy against unchanged evidence must be idempotent rather than multiplying actions. Each proposal shows its reasons, evidence class or score, dependencies and current status, and supports manual and bulk approve or reject against an exact selection preview. Approvals stay separate from execution and can be revoked before it; any change to input revision, policy or relevant evidence invalidates affected approvals, and conflicting proposals must be resolved before a plan can run. Before execution the user reviews a frozen batch with estimated operations, affected files and conflicts, and confirms explicitly — default unattended work is analysis only. Approved projected state must then inform everything downstream: approved quarantine candidates are excluded from routine enrichment, and approved tag changes are used in later metadata analysis and path previews, while observed state and evidence stay unchanged. Revocation or stale approvals recompute affected projections and flag dependents for revalidation.
Notes: PRD priorities P0 throughout; target release 0.4 per PRD §8, whose gate is "plans match fixture data; downstream projected state and revocation verified; full planning and approval on read-only mount; zero writes". The P level is product importance, not delivery order. Also covers PLAN-07's guided cleanup — recommend the next useful step from available evidence while letting the user work in any order, with no mandatory up-front wizard — and PLAN-08's workspace states: ready for automated analysis, processing, ready for bulk approval, ambiguous or manual review, approved awaiting execution, and unresolved exceptions. PLAN-09 requires the entire plan be completable and approvable while the library is mounted read-only, with proposals, approvals and projected state surviving permission changes, execution lock changes and stack redeployments; a permission change alone must never discard approvals or trigger execution. Refinement split this along the PRD's own seams into six items and made PLAN-09 an audit (WORK-012) rather than a feature, because its deliverable is evidence that the other five hold the read-only property, plus whatever that audit turns up. WORK-010 builds the frozen batch and its confirmation gate in 0.4 even though no executor exists until 0.7; the batch is persisted and left waiting.
Work items: WORK-007, WORK-008, WORK-009, WORK-010, WORK-011, WORK-012
Source: docs/PRD.md §5.5 PLAN-01..PLAN-09
Done in: v0.4.0, v0.4.1, v0.4.2 (part)
Remaining: WORK-010 to WORK-012 - the frozen batch, guided cleanup and the read-only audit. WORK-007 shipped in 0.4.0, WORK-008 in 0.4.1 and WORK-009 in 0.4.2.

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
Reviewed: 3 - last 0.3.11, still blocked and nothing has changed in the repository: WORK-018 is still `ready`, still unrun, and docs/spikes is still empty. Three checks, three identical answers. The reason is now worth stating plainly rather than recording again - this spike has never been selected into a release, and it is the single blocker on the highest-priority unbuilt feature in the PRD. It is not waiting on anything external; it is waiting on being chosen. The owner's instruction this session is that every release must carry a feature from the PRD, which makes running it the cheapest way to make META-01..META-12 specifiable at all. Escalation at five checks is two sessions away and would offer reject as a real option; raising it now instead, because rejecting a high-priority PRD feature for want of a spike nobody has scheduled would be the wrong answer to the wrong question.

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
Reviewed: 3 - last 0.3.11, still blocked; WORK-017 and WORK-018 are both still `ready` and unrun and docs/spikes is still empty. Unchanged for the third check running. The split named at the last two checks is now the actionable part and is being put to the owner rather than noted again: AUD-02, the spectral and clipping heuristics, depends on neither spike, is a PRD feature in its own right, and can be specified and built without either licensing or provider answer. If the owner wants this request's value brought forward without waiting on a spike, that is the half to take, and it would need splitting into its own request first.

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
Reviewed: 3 - last 0.3.11, still blocked; WORK-019 is still `ready` and unrun and docs/spikes is still empty. Unchanged, and still the least urgent of the three spike-blocked features for the reason given at the last check: this is the 0.7 milestone, the roadmap gates it on a separate owner go/no-go, and nothing downstream is waiting on it yet. Worth keeping that distinction in view when scheduling the spikes - WORK-018 unblocks work the PRD wants soon, WORK-019 unblocks work that is gated anyway, so they are not equally urgent despite looking alike in the backlog.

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
Reviewed: 3 - last 0.3.11, still blocked on the same owner check, now across five releases. Nothing in the repository can resolve it and no agent can read that page, so there is no version of this that gets answered by work. It remains about a minute of the owner's time at github.com/users/martynjsimpson/packages. Stated once more because the cost is asymmetric rather than to nag: if the packages are private then the published images cannot be pulled by anyone the project is published for, which would make the open-source release incomplete in a way nothing else would reveal. Two checks from escalation, where reject becomes one of three options offered - and reject would mean deciding the project does not need to know, which is a defensible answer the owner has not yet been asked for directly.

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
