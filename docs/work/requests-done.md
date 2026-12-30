# Requests — done

The archive half of `requests.md`. A request lands here when its ask is fully satisfied
and `/work-plan`'s closeout moves it out of the live file.

Nothing reads this file during planning. The live `requests.md` holds only requests that
are still open — inbox, refined, in an active release, partially done, blocked, deferred
or rejected — so a planning session pays for live intake rather than for every ask the
project has ever answered.

Read it only when you need history: `/work-prune`'s cutoff and changelog verification, a
conformance check resolving a `source_request` or a `Work items:` line, a duplicate scan
reaching for whether something was already asked and answered, or a human asking what
happened to a request.

`partially-done` never lands here. That status means scope was deliberately left
unfinished, `/work-plan` checks it every session, and filing it as done is how the
remaining work gets lost.

Entries keep the exact shape they had in `requests.md` — an H3 heading carrying the
request ID, then plain `Key: value` lines — and are appended in closeout order, so the
last entry is the most recent. Removal is `/work-prune`'s job, not closeout's.

---

## Done

### REQ-028

Request ID: REQ-028
Title: Sort the catalogue by clicking a column header
Type: improvement
Status: done
Priority: medium
Summary: Clicking a column header in the catalogue table should sort by that column, and clicking it again should reverse the direction. Sorting already works, but the only way to reach it is the separate "Sort by" dropdown and direction toggle above the table, which means choosing a field in one place while looking at it in another.
Notes: The headers are currently plain, non-interactive cells in frontend/src/pages/CataloguePage.tsx. Sorting is server-side, so this is about how the existing sort is driven rather than new sorting behaviour. Asked for alongside configurable columns; that half is REQ-020, already specified as WORK-023. Priority set to medium to match REQ-020 — no urgency was stated either way. The pattern already exists in this codebase and the catalogue is the odd one out: the jobs table has click-to-sort headers, via a local header(key, label) helper in frontend/src/pages/JobsPage.tsx that wraps each Table.Th label in an UnstyledButton, toggles direction when the same column is clicked again, starts a newly chosen column descending, resets to page 1, appends a down or up arrow to the active column, and sets aria-sort on the cell so the accessible version is already solved there. Worth following rather than reinventing, and worth deciding whether the helper becomes shared. Noted after REQ-032's survey of the table filter rows turned it up, not from the original request. Refined on 2026-12-05 and selected. The open question the capture left — whether the JobsPage header helper becomes shared — is settled in WORK-032: it is extracted into a shared component and both tables use it. Two copies of an interaction this specific would drift, and WORK-023 is adding configurable columns to the same table in the same release, which a second copy would have to be taught about too.
Work items: WORK-032
Source: human request (direct)
Done in: v0.3.10

### REQ-029

Request ID: REQ-029
Title: Catalogue search finds nothing when the words come from different fields
Type: bug
Status: done
Priority: high
Summary: Searching the catalogue for "Prince purple" returns no results, even though the library holds several copies of Purple Rain by Prince. Typing the artist and something from the title together is a natural way to find a specific track, and it currently finds nothing at all rather than fewer or worse matches. Searching for just "prince" or just "purple" does find them, so the data is there and reachable — it is the multi-word query that fails.
Notes: The search filter in backend/trackledger/api/catalogue_routes.py takes the entire query string as one substring and matches it against artist, title, album and path separately, so "prince purple" only matches if those two words appear next to each other inside a single one of those fields. Priority set to medium: no urgency was stated, and single-word search still works, but this is the main way into a 50,000-file library and a search that returns nothing looks like an empty library rather than a missed match. Refined on 2026-12-05. The diagnosis in this note was confirmed against the code: catalogue_routes.py:293-304 builds one LIKE pattern from the whole query string. Priority raised from medium to high at refinement — this is a defect against a P0 requirement (PRD §5.1 CAT-05, searchable catalogue), the fix is small and contained, and the failure mode actively misleads, since an empty result reads as an empty library. Decision recorded in WORK-033 so it is not re-litigated: split the query on whitespace and require every term to match, with each term matched against any of artist, title, album or path, so a term from the artist and a term from the title together still find the file. A pre-existing hazard in the same expression is fixed alongside it: LIKE's own `%` and `_` are not escaped today.
Work items: WORK-033
Source: human request (direct)
Done in: v0.3.10

### REQ-031

Request ID: REQ-031
Title: Play and queue buttons crowd every row instead of sitting at the end
Type: improvement
Status: done
Priority: medium
Summary: The play and add-to-queue buttons currently take the leading position in the catalogue table, in a Playback column before Artist, which reads badly and costs vertical space in every row. They should move to the last column instead, so a row reads as its content first and its actions last. The same applies wherever else the pair appears: in the duplicate group drawer and the file detail drawer they sit on a line of their own, stacked above or below the text they belong to, which is the same wasted-height problem in a different shape - there they want to be inline with that text rather than on their own line. Vertical space matters here because the catalogue is how a 50,000-file library gets browsed, and taller rows mean fewer files on screen at once.
Notes: One shared component, frontend/src/components/FileControls.tsx, renders the pair in all four places, so the placement decision is per call site: CataloguePage.tsx (first Table.Td of Row, header "Playback" at w=90), GroupDetailDrawer.tsx (inside a Stack, under the path), FileDetailDrawer.tsx (inside a Stack, above the title) and DuplicatesPage.tsx (pair side). One observation worth recording so it is not assumed away: the buttons are default-size Mantine ActionIcons at roughly 28px, which is what sets the catalogue row height, so moving the column from first to last changes the reading order but not the height on its own - the height part may need the controls to be smaller or the row to be sized deliberately. Which of those to do is a refinement question, not settled here. Priority set to medium to match REQ-028, the other catalogue table interaction request; no urgency was stated. Refined on 2026-12-05 and selected. The open question the capture left — whether the height saving comes from smaller controls or from sizing the row deliberately — is deliberately still open in WORK-034, but it is no longer a question anyone has to answer in prose: the item carries a measured criterion instead, that catalogue row height is no greater than today at four widths, with the measurements recorded in the release verification. The mechanism is the implementer's call against that number. Sequenced after WORK-032, since both change the catalogue's header row.
Work items: WORK-034
Source: human request (direct)
Done in: v0.3.10

### REQ-032

Request ID: REQ-032
Title: Clear all the filters on a table in one click
Type: improvement
Status: done
Priority: medium
Summary: Every table that has filters above it should offer a button that puts them all back to their unfiltered state, placed as the last item on the right of the filter row so it is in the same spot on every page. Today each filter has to be returned to its "any" or "all" option one at a time, and the catalogue has six controls to walk back, which is slow and makes it easy to leave one set and then misread the result as the whole library. There are four such filter rows, not one: the catalogue, the duplicate groups table, the duplicate pairs table, and the jobs table, whose filter set also changes depending on whether you are looking at queued, running or historical jobs.
Notes: Where they live: CataloguePage.tsx (search, Issue, Format, Codec, Sort by, direction), DuplicatesPage.tsx twice - the groups filters (Evidence, Review state, Suggestion) and the pairs filters (what the evidence suggests, your verdict) - and JobsPage.tsx (Task, Mode, Status, Coverage, and Finished since on history only). Two things to settle at refinement rather than assume. First, "last item on the right" is unambiguous on the duplicates and jobs rows but not on the catalogue, where the two rightmost controls today are the sort-direction button and "Select all matching", which are actions rather than filters - so it needs deciding whether reset goes last among the filters or last in the row overall. Second, the jobs NativeSelects are uncontrolled, with an onChange but no value prop, so clearing the underlying filter state would leave them still displaying the old option; they would need to become controlled for a reset to look like it worked. Priority set to medium, in line with the other table UI requests REQ-028 and REQ-031; no urgency was stated. Refined on 2026-12-05 and selected. Both things the capture left open are settled in WORK-035. Placement: the reset goes last among each row's filter controls, so the sort-direction button and "Select all matching" stay to its right on the catalogue — the consistency being promised is "last of the filters", which holds on all four rows, rather than "rightmost in the row", which would put it in a different relative position on each. Controlled selects: the jobs NativeSelects become controlled as part of the item, which is why the jobs row carries the real work rather than a fifth copy of a button.
Work items: WORK-035
Source: human request (direct)
Done in: v0.3.10

### REQ-033

Request ID: REQ-033
Title: Badges cut their text off instead of showing the whole label
Type: improvement
Status: done
Priority: medium
Summary: A badge should always show its label in full, at every window width, rather than clipping it with an ellipsis when the space around it gets tight. Badges are used throughout the app to say what state something is in, and a clipped one either loses the word entirely or leaves a fragment that has to be guessed at. The longest ones are the most exposed: "Automatically matched" and "you judged: <verdict>" on the duplicate pairs, "changed since reviewed" in the group drawer, and "Degraded" on the system status indicators. The ask is an app-wide guarantee, not a fix to one screen.
Notes: 28 badges across nine files - DuplicatesPage, GroupDetailDrawer, CataloguePage, OverviewPage, DockedPlayer, JobsPage, SettingsPage, FileDetailDrawer and StateBadge. The frontend has no stylesheets of its own at all, so Mantine's own Badge styling governs: its label sets nowrap with hidden overflow and an ellipsis, and its root is capped at max-width 100%, which is what produces the clipping inside a narrow flex parent. There is a single central theme in frontend/src/main.tsx that already overrides Drawer and Modal through its components map, so an app-wide answer has one obvious home rather than 28 call sites; what that answer should be - wrap, size down, keep full width, or something per context - is a refinement question and is not settled here. One consequence worth weighing at refinement: StateBadge carries the PRD §7 requirement that status is never conveyed by colour alone, and its own docstring says the text label exists so the state survives into a screenshot pasted into a bug report. A truncated label removes the text half of that guarantee. The glyph is rendered before the label so it survives the clipping, which means the states stay distinguishable and this is not a correctness failure, but where it touches StateBadge this may be better classified as a bug against PRD §7 than as an improvement - that call belongs to refinement. Type recorded as improvement because the request is an invariant to establish app-wide rather than a single observed defect, and no specific screen was reported. Priority set to medium, in line with the other UI requests captured alongside it; no urgency was stated. Refined on 2026-12-05 and selected, with one correction to this note. "Status is never conveyed by colour alone" is attributed above to PRD §7; it is not there. PRD §7's accessibility section sets no compliance target and no dedicated workstream at all, and the requirement actually lives in docs/adr/0026 and in the StateBadge, DockedPlayer and mediaState docstrings. So the classification question the note raises is answered: this stays an improvement rather than becoming a bug against the PRD, and the invariant it protects is ADR-0026's, which WORK-036 cites instead. The mechanism question — wrap, size down, keep full width, or per context — is also left open on purpose, because the obvious answer of letting labels wrap fights WORK-034 in the same release, which is buying vertical space back in the catalogue. Both constraints are stated as measured criteria on WORK-036 and the mechanism is the implementer's.
Work items: WORK-036
Source: human request (direct)
Done in: v0.3.10

---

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
Work items: WORK-027
Source: human request (direct), from a failed analysis run on the real NAS library
Done in: v0.3.5

---

---

---

### REQ-037
Request ID: REQ-037
Title: Settle the outstanding test debt and retire the list that records it
Type: maintenance
Status: done
Priority: medium
Summary: The project keeps a standing list of tests it knows it has not written, and that list has become a place things are added to rather than taken off. The ask is to go through it once and decide, entry by entry, which of those tests would actually catch something worth catching and which only exist because they were easy to name — then write the ones that earn their place and drop the rest with the decision recorded. Once that is done the list itself goes: the owner has approved deleting the file outright, so there is no need to keep an emptied copy in the archive. The point is to end the habit of deferring a test by writing it down, not to clear a backlog for its own sake.
Notes: The list is docs/TEST_DEBT.md, 517 lines and 39 entries ranked P0/P1/P2 — a scheme that is its own and deliberately not mirrored in the work model's priorities. Retiring it is not just a file deletion: it is named as an owned path in docs/work/project.yml, referenced by all six generated agent files under .claude/agents, cited by name in docs/adr/0012, in docs/work/active-release.md and in three backend test modules (test_long_fingerprint.py, test_jobs_integration.py, test_compose_safety.py), so clearing those references is part of this request. The owner expects to handle the agent briefs by removing the path from docs/work/project.yml and re-running /work-init, which regenerates .claude/agents from the manifest; the ADR, the active-release note and the three backend comments are not generated and need editing by hand, and docs/adr/0012 is a decision record, so the reference there may be better left as history than rewritten. Note also that the working tree already carries uncommitted frontend tests and an edit to docs/TEST_DEBT.md from the 0.3.10 branch, so some entries may already be addressed. On why the list exists at all, from the owner: it was a device for reaching a proof of concept quickly — agents were told to log a test there instead of stopping to write it, so that no single test could hold up the build-out. With a standing agent team that reason has gone, because the test engineer is expected to write whatever tests it judges normal and necessary as part of the work it does. That makes the list superfluous rather than merely overdue, which is why deleting it is acceptable and no retired copy needs keeping. Refined on 2026-12-06 into two items rather than one, because the halves have different shapes: WORK-040 is judgement applied 39 times and is the substance of the ask, while WORK-041 is a mechanical cleanup that cannot sensibly start until the first has settled what the file still says. Three refinement decisions, recorded so nobody re-litigates them. First, PRD.md is silent on a test-debt register - §7's Maintainability line asks for reproducible tests and synthetic fixtures and says nothing about a list of tests not yet written - so this is process rather than product scope and needed no check against it. Second, docs/adr/0012's reference is deliberately left in place: an ADR records what was decided at the time, and editing it to hide a file that existed then falsifies the record rather than tidying it. Third, the owner's own step - removing the path from docs/work/project.yml and re-running /work-init - is named as a criterion on WORK-041 and sequenced before the deletion, because no agent may edit the manifest and an item that deletes a path the manifest still claims leaves the roster wrong.
 Closed out in 0.3.11, fully satisfied: every entry was decided, the tests that earned their place were written, docs/TEST_DEBT.md is deleted and nothing in the repository or either archive holds a copy. One correction to this request's own framing, recorded because it bore on the work rather than to reproach it: the file held 148 entries, not the 39 stated here and in both work items - 118 open, 26 ticked and 4 "not a test gap" notes, counted by the rule in the file's own audit header and in commit 34b11ce. WORK-040 established the count itself rather than accepting the figure, which is the only reason it reconciled to the right denominator; had the implementer been told to reconcile to 39 it would have reported complete against a quarter of the file. The habit this request existed to end is ended, and 0.3.11 replaced it with a positive rule: CONTRIBUTING.md now carries a "What earns a test" section setting an admission test for whether a test is worth writing at all, which is the thing the list was a poor substitute for.
Work items: WORK-040, WORK-041
Source: human request (direct, via /work-capture), with the disposal decision and the file's original purpose given by the owner in the same conversation
Done in: v0.3.11

### REQ-007

Request ID: REQ-007
Title: Simulate a cleanup plan and approve it before anything runs
Type: feature
Status: done
Priority: high
Summary: Nothing today turns duplicate and metadata evidence into a reviewable plan. The product needs to preview three distinct library states — observed, approved projected, and all-proposed projected — where projections are derived from actions rather than mutations of observed records. Define versioned rules for duplicate eligibility, keeper ranking, metadata preference and path naming, simulate them against real catalogue data, and show files affected, before and after values, and unresolved conflicts; storage savings projections are explicitly not required, because the goal is library quality and organisation. A simulation generates persistent proposals, and rerunning the same policy against unchanged evidence must be idempotent rather than multiplying actions. Each proposal shows its reasons, evidence class or score, dependencies and current status, and supports manual and bulk approve or reject against an exact selection preview. Approvals stay separate from execution and can be revoked before it; any change to input revision, policy or relevant evidence invalidates affected approvals, and conflicting proposals must be resolved before a plan can run. Before execution the user reviews a frozen batch with estimated operations, affected files and conflicts, and confirms explicitly — default unattended work is analysis only. Approved projected state must then inform everything downstream: approved quarantine candidates are excluded from routine enrichment, and approved tag changes are used in later metadata analysis and path previews, while observed state and evidence stay unchanged. Revocation or stale approvals recompute affected projections and flag dependents for revalidation.
Notes: PRD priorities P0 throughout; target release 0.4 per PRD §8, whose gate is "plans match fixture data; downstream projected state and revocation verified; full planning and approval on read-only mount; zero writes". The P level is product importance, not delivery order. Also covers PLAN-07's guided cleanup — recommend the next useful step from available evidence while letting the user work in any order, with no mandatory up-front wizard — and PLAN-08's workspace states: ready for automated analysis, processing, ready for bulk approval, ambiguous or manual review, approved awaiting execution, and unresolved exceptions. PLAN-09 requires the entire plan be completable and approvable while the library is mounted read-only, with proposals, approvals and projected state surviving permission changes, execution lock changes and stack redeployments; a permission change alone must never discard approvals or trigger execution. Refinement split this along the PRD's own seams into six items and made PLAN-09 an audit (WORK-012) rather than a feature, because its deliverable is evidence that the other five hold the read-only property, plus whatever that audit turns up. WORK-010 builds the frozen batch and its confirmation gate in 0.4 even though no executor exists until 0.7; the batch is persisted and left waiting.
Work items: WORK-007, WORK-008, WORK-009, WORK-010, WORK-011, WORK-012
Source: docs/PRD.md §5.5 PLAN-01..PLAN-09
Done in: v0.4.0, v0.4.1, v0.4.2, v0.4.3, v0.4.4, v0.4.5

### REQ-039
Request ID: REQ-039
Title: A failed job tells you nothing about why it failed
Type: improvement
Status: done
Priority: medium
Summary: When a job fails, the job activity log shows that it failed and nothing more — the details it would need to be diagnosable are either absent or never reached the screen. The motivating case is waveform generation failing intermittently (REQ-040): the failure is visible, the cause is not, and there is nothing to copy out and act on. What is wanted is a failed job that explains itself: what it was working on, how far it got, and what went wrong, in enough detail that the failure can be investigated afterwards without going into PostgreSQL or the container logs. The practical test is whether a person can look at a failed job in the interface, copy what it says, and hand it to someone as the starting point of a diagnosis.
Notes: Grounding for whoever picks this up, from reading backend/trackledger/api/job_table.py as it stands. The `_ROWS` query builds a `result` column from a CASE expression whose arms are all success-shaped — "Waveform recorded", "Superseded", step and pair counts — so for a failed job none of them match and `result` comes back null. The only failure-side field is `error`, coalesced from `j.error` and `s.error`, which means whatever a worker happened to record there and nothing about progress or subject. Whether the gap is that workers record too little, that the query exposes too little, or that the interface does not show what exists is exactly what needs establishing first; this request should not be read as pre-judging that. REQ-040 is waiting on the outcome of this one for its evidence, so delivering this first is the point rather than an ordering preference. Priority set to medium rather than asked about: nothing is broken by the gap itself, but it is the thing standing between an intermittent failure and a diagnosis.
Work items: WORK-050
Done in: v0.4.4
Source: human request (direct)
Notes (refinement, 0.3.11 closeout): Refined into WORK-050, one item rather than two. Checked against docs/PRD.md and the reference is not silent: §5.7 JOB-01 is P0 and asks for durable jobs carrying progress counts, stage, elapsed time and errors, so a failed job that shows none of those is an unmet P0 requirement rather than a new ask. That raises the standing of this request and is why it was refined rather than held for a decision. Not split into a backend and a frontend half, deliberately: this request's own framing is that where the gap sits has to be established first, and the frontend half cannot be specified before that answer exists, so splitting now would mean writing one item on a guess. The establishing step is the item's first acceptance criterion rather than a spike - it is bounded, needs no document, and a release that establishes something and fixes nothing is not what was asked for. Three agents are named because the criteria name paths in backend/trackledger/api, in the frontend and in the test tree; derived from the criteria rather than assumed from the request's subject, after 0.3.11 found a required-agents list that contradicted a selected item's own criteria.

### REQ-015

Request ID: REQ-015
Title: What do the metadata providers actually permit us to do?
Type: spike
Status: done
Priority: high
Summary: Release 0.5 depends on MusicBrainz, AcoustID and optionally Discogs, and nothing about their terms has been checked. Each has its own rules on credentials, attribution, rate limits, caching and redistribution, and those rules constrain the design rather than merely the deployment: whether negative results may be cached and for how long, whether retrieved metadata may be stored in the user's catalogue indefinitely, whether a self-hosted single-user application needs its own registered application key, what user-agent and contact identification is required, and what must be displayed as attribution. Cover Art Archive has separate terms again, and the PRD already warns that provider content and artwork are not covered by the project's own licence. Establish for each provider what is required, what is forbidden, and what must be shown to the user. Which providers can release 0.5 use, under what obligations, and do any of them rule out the caching model META-01 assumes?
Notes: Blocks REQ-009, and partially REQ-010 for the Cover Art Archive half. NOTICE already promises "See docs/ for provider terms and attribution requirements as integrations are added", so this spike has a documentation home waiting. The PRD's privacy requirement in §7 is a constraint on the answer: external queries transmit only what is necessary, and full audio is never uploaded to a metadata service by default. Priority raised from medium to high at refinement: of the three spikes that block a milestone, this one blocks the nearest (0.5), and it blocks the most work — REQ-009 is twelve PRD requirements that cannot be specified until it lands.
Work items: WORK-018
Source: docs/PRD.md §9 and docs/TECHNICAL_ARCHITECTURE.md §13
Done in: SPIKE: WORK-018

### REQ-021

Request ID: REQ-021
Title: Confirm whether the published container images are actually public
Type: chore
Status: done
Priority: medium
Summary: The deployment model assumes the GHCR packages are public, so that Portainer on the NAS pulls them with no registry credentials. That has never been confirmed, and the available evidence is contradictory: an anonymous manifest request returns 404, which is what GHCR returns for a private package, yet the NAS pull succeeds. Either the packages are public and the probe is misleading, or they are private and Portainer is holding registry credentials nobody has written down. Both readings have consequences — the second means a fresh deployment on another machine would fail in a way that looks like a broken image. Check the package settings directly and record which it is, then either make them public or document the registry authentication the deployment depends on.
Notes: Settled on 2026-12-28. Both packages are public: an anonymous token lists the tags of trackledger-backend and trackledger-web and fetches the 0.4.5 manifest with a 200. The 404 seen since 0.2.0 comes back when the Accept header omits the manifest type the images use. Nothing to change.
Work items: none yet
Source: docs/archive/PROGRESS.md §8 K6
Done in: v0.5.0

### REQ-009

Request ID: REQ-009
Title: Fill in missing and wrong metadata from authoritative sources
Type: feature
Status: done
Priority: high
Summary: There is no provider integration of any kind today — no HTTP client exists anywhere in the backend, and the AcoustID reference in the fingerprinting code is only Chromaprint's algorithm selector, not a lookup. The product needs a provider adapter interface, with MusicBrainz and AcoustID/Chromaprint as first integrations and optional further providers behind explicit terms and credentials, using existing identifiers before textual or fingerprint lookup and caching positive and negative results with expiry and provider provenance. Model artist credits, title, version or remix, recording identity, release identity, release track and disc number, release date, genre and identifiers independently, keeping recording and release matches separate; the single-track workflow is first-class and album matching is never forced. Retain ranked candidates, source IDs, evidence, match reasons, competing candidates and uncertainty, leaving a missing or ambiguous release unresolved, and support manual correction, rejection, field locks and per-field approval. Propose changes at field level against old values, preserving untouched frames and respecting policies such as fill-blanks-only, normalise-case or prefer-confirmed-sources, and never replacing a useful tag with an empty value by default. Identify missing, placeholder, malformed, conflicting, inconsistent and potentially incorrect metadata rather than merely empty fields, escalating through tags, filename and path hints, external textual search and acoustic identification only as needed.
Notes: PRD priorities are P0 for META-01..04 and META-07..12, P1 for META-05 and META-06. Unblocked by WORK-018, which found that MusicBrainz and AcoustID both permit cached results with an expiry. Refined into eleven items, each citing its PRD requirement: lookups (064-066), deciding (067-068), local problems and credits (069-070), artists (071), albums (072), AcoustID (073), bulk review and rules (074). Discogs (META-05) is left out: its API terms appear to require data no older than six hours, which could not be confirmed because the page refuses automated reading. Delivered so far: looking tracks up (v0.5.0), choosing matches and proposing changes (v0.5.1), albums (v0.5.2), tag problems and tidy credits (v0.5.3), artist names (v0.5.4), bulk review, rules and search by hand (v0.5.5). AcoustID followed in v0.5.6, which completes the request.
Work items: WORK-064, WORK-065, WORK-066, WORK-067, WORK-068, WORK-069, WORK-070, WORK-071, WORK-072, WORK-073, WORK-074
Source: docs/PRD.md §5.3 META-01..META-12
Done in: v0.5.0, v0.5.1, v0.5.2, v0.5.3, v0.5.4, v0.5.5, v0.5.6

### REQ-048
Request ID: REQ-048
Title: Identifying songs by sound needs an AcoustID key that only you can get
Type: chore
Status: done
Priority: medium
Summary: AcoustID can name a track from its sound, which helps most where tags are blank. It needs two free keys: one for the application, registered once, and one for your own account. AcoustID's documentation says lookups without a user key are refused from 1 January 2027. An agent cannot register either. Each person who installs TrackLedger registers their own keys; none is shipped.
Notes: docs/spikes/WORK-018.md R3 and R4. Decided by the owner on 2026-12-29: option B in R3, no shared application key. Both keys come from environment settings, and without them the feature stays switched off. Register at https://acoustid.org/new-application, and find the user key at https://acoustid.org/api-key.
Work items: WORK-073
Source: docs/spikes/WORK-018.md R3
Done in: v0.5.6

### REQ-046
Request ID: REQ-046
Title: Saying no to a tag value should apply to every copy that offers it
Type: improvement
Status: done
Priority: medium
Summary: When you decline a suggested value, such as the genre "House" from one copy, TrackLedger remembers it for that copy only. If a different copy offers "House" for the same file, or the first copy changes, you are asked again and a simulation may propose it again. Declining a value should cover that value for that track, whichever copy offers it. A different value may still be suggested.
Notes: Found while fixing WORK-052 in 0.4.1. The decline is matched on target and source revision in backend/trackledger/analysis/inheritance.py and planning/evaluate.py. A rejected proposal behaves differently: it stays rejected only while its evidence is unchanged (ADR-0033). Decided by the owner on 2026-12-29: the decline covers the value from any copy, accepting that a better copy offering the same value later stays hidden.
Work items: WORK-076
Source: 0.4.1 release finding
Done in: v0.5.7

### REQ-008

Request ID: REQ-008
Title: Preview where every file would end up, before moving anything
Type: feature
Status: done
Priority: high
Summary: The user needs to see the library they would get before agreeing to it. Provide configurable, deterministic library-wide folder and filename templates, independently selectable, with built-in presets and custom templates. Offer an artist-centric form rendering as `Artist/Artist - Title (feat. Guest) (Version).mp3`, alphabetical artist grouping, and traditional release-centric alternatives; support flat, artist, alphabetical-artist and artist/album folder shapes with configurable filename patterns, numbering, special-character handling and leading-article treatment. Use explicit fallback values where artist or album is unknown rather than inventing them. Show a live sample as the template is edited, and a full-library projected path preview computed from approved metadata, with bulk planning and explicit approval. Preserve the file extension, sanitise names, and detect case and Unicode collisions rather than silently overwriting.
Notes: PRD priority P0; target release 0.4 per PRD §8, which lists "organisation templates/previews" under Planning while the execution of those moves is 0.7. Split from the rest of PRD §5.6 for that reason — this half is read-only preview work and needs no write access. The execution half is REQ-011. Templates must not be able to target reserved or excluded paths, including the quarantine subtree. Refinement split this into WORK-013 (the engine) and WORK-014 (the editor and preview); WORK-014 depends on WORK-009, since the preview is specified to compute from approved metadata rather than observed tags. v0.4.5 delivered part of this. WORK-060 followed in v0.5.8, which completes the request.
Work items: WORK-013, WORK-014, WORK-060
Source: docs/PRD.md §5.6 EXEC-01
Done in: v0.4.5, v0.5.8

### REQ-014

Request ID: REQ-014
Title: Can we ship local BPM and key analysis without a licence problem?
Type: spike
Status: done
Priority: medium
Summary: Local BPM and musical key analysis is required by AUD-01 for release 0.6, but no library has been chosen and the licensing question is open. The PRD records that FFmpeg and Chromaprint licensing is resolved for 0.3 in ADR-0016, and that Essentia specifically remains unassessed — Essentia is AGPL-3.0, which would be a material constraint on an Apache-2.0 project distributing container images. Establish what is actually available: which libraries can compute tempo and key to a usable standard, under what licence, whether they can be invoked as a separate process in the way ADR-0016 established for FFmpeg and Chromaprint rather than linked, what that means for the published GHCR images, and what the packaging cost is on the amd64 NAS target. Which library should release 0.6 use, and does its licence permit the distribution model TrackLedger already has?
Notes: Blocks REQ-010. The separate-process pattern in ADR-0016 exists precisely because it keeps a dependency's licence from reaching the application, so the first question is whether that pattern applies here too. Expect a new ADR either way — this is a dependency choice with a compatibility reason, which CONTRIBUTING.md names as an ADR trigger.
Work items: WORK-017
Source: docs/PRD.md §9 and docs/TECHNICAL_ARCHITECTURE.md §13
Done in: SPIKE: WORK-017
