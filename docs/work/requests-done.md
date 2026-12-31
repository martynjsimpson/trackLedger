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

### REQ-036
Request ID: REQ-036
Title: Release branches are named two different ways, and one of them is now the tooling default
Type: chore
Status: done
Priority: low
Summary: Release branches exist in two shapes in this repository. Four releases were cut on branches named after the version alone - `0.3.6` through `0.3.9` - while 0.3.5 and now 0.3.10 used `release/trackledger-<version>`, which is what the release tooling produces and the only shape it can produce from the project side. Nothing breaks either way, since the tag rather than the branch is what the release pipeline watches, so this is about the branch list being legible rather than about a failure. Since both of the last two releases used the long form and the tooling cannot be configured away from it, the recommendation is to adopt it and leave the older short-named branches as they are. Is that agreed?
Notes: Raised by the 0.3.5 release coordinator while reconciling the work files, as a thing to decide alongside the four unrepresented releases. Worth knowing before answering: the short form is what the owner has actually been using, and the long form is what the release command generates and cannot be configured away from the project side — docs/work/project.yml carries no branch-name template, only `delete_branch`, so adopting the short form means renaming each release branch by hand or asking for a template field in the tooling. Keeping the long form costs nothing and makes the next four releases consistent with 0.3.5 and with the documentation; adopting the short form matches recent practice and is what the branch list mostly shows today. Either answer is cheap to apply going forward and neither is worth rewriting history for: existing branches are kept rather than deleted on this project, so both shapes will remain visible whichever is chosen. Updated on 2026-12-06, and the factual position has moved since this was written. At capture, the four most recent releases used the short form and the long form was the one about to appear; 0.3.10 has since been cut on `release/trackledger-0.3.10`, so the long form is now what the two most recent releases of record used and is current practice rather than a prediction. That removes the only argument the short form had, which was that it matched what the owner was actually doing. Nothing is being asked for in work terms: the tooling already produces the long form, `delete_branch: never` means existing branches of both shapes stay visible whichever way this goes, and adopting the short form would mean renaming a branch by hand every release or asking for a branch-name template the plugin does not offer. The question is narrowed to a yes or no for that reason - it is cheaper to answer than the original either-or, and a no is still a real answer that would mean asking for the template field. Answered by the owner on 2026-12-30: agreed. The long form has been in use since 0.3.10, so there is no work to do.
Work items: none needed
Source: docs/work/active-release.md, release coordinator's reconciliation note of 5 December 2026
Done in: v0.3.10
