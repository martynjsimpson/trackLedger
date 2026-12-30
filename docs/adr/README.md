# Architecture decision records

Material decisions are recorded here so that the reasoning survives the conversation it happened in.

[`PRD.md`](../PRD.md) and [`TECHNICAL_ARCHITECTURE.md`](../TECHNICAL_ARCHITECTURE.md) are the agreed
baseline. An ADR records a decision that **deviates from that baseline**, **resolves something the baseline
left open**, or **chose between materially different options** where the rationale would not be obvious from
the code later.

**Nobody reads these as documents.** A record is consulted when a later session needs to know why something
is the way it is, or when the owner notices a decision they dislike and asks an agent to explain it. So a
record does not have to be readable — it has to be **explainable on demand**. That fixes what it must contain
and frees how it reads. Read the index first; open a record only when its decision line says it matters.

## Index

Every line carries the decision, not just the title, so that one short file answers most questions without
opening anything. Adding that line is part of recording the decision, not a follow-up.

| # | Title | Decision | Status | Deviation? |
|---|---|---|---|---|
| [0001](0001-toolchain-and-runtime-versions.md) | Toolchain and runtime versions | Python 3.13, Node 24 LTS, TypeScript 6.0.3, PostgreSQL 16 — each pinned in a file rather than a document | Accepted | No — resolves an open item |
| [0002](0002-apache-2-licence.md) | Apache-2.0 licence | Apache-2.0, with `LICENSE` committed verbatim and third-party terms carved out in `NOTICE`; provider metadata and artwork are not covered | Accepted | No — confirms the recommendation |
| [0003](0003-database-credential-contract.md) | Database credential contract | Discrete `DB_*` variables are canonical rather than a composed URL, and `DB_PASSWORD` is required with no default | Accepted | **Yes** — owner approved |
| [0004](0004-single-database-role-in-0-1.md) | Single application database role in release 0.1 | One application role serves migrations, API and both workers in 0.1; the split is required work for 0.2, not an aspiration | Accepted | **Yes** — owner approved |
| [0005](0005-read-only-mount-verification.md) | Verifying the read-only music mount without writing to it | Production reads the kernel `ro` flag and never attempts a write against the music mount; only the synthetic fixture mount is write-probed | Accepted — extended by [0007](0007-library-access-mode-detection.md) | No — resolves an open item |
| [0006](0006-synchronous-database-access.md) | Synchronous database access throughout | Synchronous SQLAlchemy 2 in API, workers, migrations and tests, with FastAPI endpoints declared `def` so they run in the threadpool | Accepted | No — resolves an open item |
| [0007](0007-library-access-mode-detection.md) | Library access is a detected mode, not a fixed assumption | Detection reports an observed mount fact and policy decides what to do about it; the two are kept separate | Accepted | No — refines an open item |
| [0008](0008-configurable-container-uid-gid.md) | Configurable container UID and GID (PUID/PGID) | Backend services accept `PUID` and `PGID`, defaulting to the image's own `10001:10001` so a deployment that sets neither behaves exactly as before | Accepted | No — implements a requirement |
| [0009](0009-no-ffmpeg-in-release-0-2.md) | No FFmpeg in release 0.2 | Mutagen alone for 0.2; FFmpeg arrives with the release that first needs it, together with the licence review | Accepted | **Yes** — owner approved |
| [0010](0010-technical-properties-on-the-revision.md) | Technical audio properties on the revision | `file_revision` carries the technical properties, all nullable so unavailable is distinguishable from zero; `audio_analysis` is created by the release that first produces one | Accepted | Minor — see the ADR |
| [0011](0011-library-provisioned-from-configuration.md) | The library is provisioned from configuration by the migration task | `ensure_library()` runs inside `apply_migrations()`, idempotent and reconciling, so a changed variable takes effect on redeployment rather than being silently ignored | Accepted | No |
| [0012](0012-real-world-text-is-not-storable-text.md) | Real-world tag text is cleaned and fitted; each file is isolated in a savepoint | Values are cleaned and fitted at the point of writing, with column widths introspected from the models rather than restated as constants | Accepted | No |
| [0013](0013-issue-counts-are-about-audio.md) | Issue counts are about audio; files that are not audio get their own tile and filter | Every issue predicate is wrapped to exclude non-audio in the one place the predicates are defined, so a count and the view it opens cannot disagree | Accepted | No |
| [0014](0014-per-format-reader-versions.md) | Reader versions are per format, and re-reading refreshes the observation | A reader version is declared per suffix, so adding a format's reader does not invalidate observations of the others | Accepted | Minor — see the ADR |
| [0015](0015-bitrate-is-not-comparable-across-codecs.md) | A bitrate belongs to its codec, and is never compared across codecs | Every bitrate is stored with the source it was measured from, and two bitrates from different sources are never compared | Accepted — extended by [0020](0020-cross-codec-quality-is-held-for-review.md) | No |
| [0016](0016-ffmpeg-and-chromaprint-as-separate-programs.md) | FFmpeg and Chromaprint arrive in 0.3 as separate programs, and are optional at runtime | Debian's `ffmpeg` and `libchromaprint-tools`, invoked as separate programs through argument arrays, detected at runtime and optional — an absent one degrades its mechanism rather than the release | Accepted | No — discharges [0009](0009-no-ffmpeg-in-release-0-2.md) |
| [0017](0017-encoded-payload-hash-domains.md) | What an encoded-payload hash covers, per container, and why decoded comparison is lossless-only | A hash covers the audio payload only, with each container's tag and header regions named and excluded; decoded comparison stays lossless-only | Accepted | No — resolves an open item |
| [0018](0018-equality-groups-and-fuzzy-pairs.md) | Equality is grouped, similarity is paired, and group identity is derived | Equality forms groups and similarity forms pairs, and a pair already inside an equality group never also becomes a candidate | Accepted | No |
| [0019](0019-one-library-operation-at-a-time.md) | One operation per library, through an explicit reservation | A `library_operation` row under a partial unique index makes at most one exist, and the owning job's lease rather than the row is the fence | Accepted — extended by [0032](0032-a-simulation-reserves-the-library-and-publishes-whole.md) | No |
| [0020](0020-cross-codec-quality-is-held-for-review.md) | Cross-codec quality is incomparable by default, with one configurable exception | `compare_quality` has a fourth answer, `INCOMPARABLE`, and it means unknown rather than about the same | Accepted | No |
| [0021](0021-fingerprint-thresholds-and-coverage.md) | Acoustic classification needs similarity, coverage and duration; coverage is measured against the longer track | A pair is probably the same recording only when similarity, coverage of the longer fingerprint and duration difference all hold together | Accepted | No — resolves an open item |
| [0022](0022-the-worker-proves-the-assets-mount-writable.md) | The worker proves the assets mount is writable, because the API holds it read-only | The worker performs the write probe and records the outcome with its heartbeat; the API reports that result alongside its own read probe, and neither mount's permissions change | Accepted | No |
| [0023](0023-peak-envelopes-are-a-per-revision-cached-artefact.md) | Peak envelopes are a per-revision cached artefact, generated lazily in a media pool | Envelopes are cached per revision, generated lazily in a bounded media pool, and decoded with no new dependency | Accepted | Minor — see the ADR |
| [0024](0024-one-resolution-path-for-library-media.md) | One resolution path for library media, and the framework's range implementation | All library media resolves through one function in `media/resolution.py`, and byte-range handling is left to the framework | Accepted | No — implements a requirement |
| [0025](0025-equality-indexes-cover-only-grouped-mechanisms.md) | Equality indexes cover only the mechanisms that group, and the value they index is bounded | The evidence-value index is restricted to the mechanisms that group and the indexed value is bounded, in one migration with no data repair | Accepted | No — corrects an index against the model |
| [0026](0026-a-dom-test-environment-and-an-explicit-media-fake.md) | A DOM test environment, opted into per file, and an explicit media fake | `jsdom` and Testing Library as exactly pinned development-only dependencies, opted into per file, with media faked explicitly rather than stubbed per test | Accepted | No — resolves a position recorded in code |
| [0027](0027-client-side-user-preferences.md) | Client-side user preferences: one namespaced versioned store, discarded rather than migrated | One module declares every preference as a key, version, default and validator together, and a version change discards the stored value rather than migrating it | Accepted | No — resolves an open item |
| [0028](0028-the-theme-is-a-shared-module-and-overrides-are-bounded.md) | The theme is a shared module, and an app-wide component override is bounded to the defect it answers | `theme.ts` is exported and imported by both the app and the test harness, and an app-wide component override may change only the properties of the defect it answers | Accepted | No — resolves an open item |
| [0029](0029-proposal-identity-is-derived.md) | Proposal identity is derived | A proposal is an `action` row whose identity comes from its parameters, target revision, rule-set versions and an evidence fingerprint; content is immutable and a simulation changes only status | Accepted — extended by [0060](0060-an-answer-makes-its-own-proposal-and-disturbs-no-other.md), [0092](0092-a-decline-removes-proposals-and-changes-no-other.md), [0094](0094-a-planned-move-is-identified-by-its-file-and-its-two-paths.md) | No |
| [0030](0030-rule-sets-are-append-only-versions.md) | Rule sets are append-only versions | Every change to a rule set appends an immutable version; the migration task provisions them from defaults and configuration, and neither runtime role can write them | Accepted — extended by [0049](0049-the-naming-template-is-an-owner-saved-rule-version.md) | No — stricter than the baseline |
| [0031](0031-removal-is-settled-over-identical-audio-and-otherwise-held.md) | Removal is settled over identical audio, and otherwise held | Overlapping equality groups settle together on one kept copy, confirmed pairs settle alone, owner decisions outrank rules, uncertainty is held, and contradictory proposals are all kept and named | Accepted — extended by [0036](0036-release-details-merge-only-with-a-shared-album.md), [0061](0061-a-typed-value-or-a-lock-settles-a-field.md) | No |
| [0032](0032-a-simulation-reserves-the-library-and-publishes-whole.md) | A simulation reserves the library and publishes whole | Simulation takes the library reservation, writes drafts in bounded transactions and makes them current in one, so an incomplete run changes nothing visible | Accepted | No — extends [0019](0019-one-library-operation-at-a-time.md) |
| [0033](0033-owner-decisions-are-a-log-beside-the-proposal.md) | Owner decisions are a log beside the proposal | `action.status` says only whether a proposal is current; approval and rejection are log rows, one active per proposal. Approvals end when the proposal stops being current, rejections do not | Accepted — extended by [0038](0038-invalid-approvals-are-found-when-read.md) | No |
| [0034](0034-bulk-decisions-act-on-a-stored-preview.md) | Bulk decisions act on a stored preview | Confirming applies to the exact stored rows, for one action type and named evidence classes; members that changed are skipped and reported | Accepted | No |
| [0035](0035-contradictory-proposals-cannot-both-be-approved.md) | Contradictory proposals cannot both be approved | Approval is refused while an opposing proposal is undecided or approved, so the approved set never contradicts itself | Accepted — extended by [0041](0041-a-conflict-touching-an-approval-blocks-the-batch.md) | No — stricter than the baseline |
| [0036](0036-release-details-merge-only-with-a-shared-album.md) | Release details merge only with a shared album | Copies naming the same album and disagreeing on nothing fill as one proposal; otherwise they stay separate, as a conflict of their own kind | Accepted | No — refines [0031](0031-removal-is-settled-over-identical-audio-and-otherwise-held.md) |
| [0037](0037-projected-state-is-computed-when-read.md) | Projected state is computed when read | Approved and all-proposed states are the observed catalogue with applying proposals laid over it by the query, never stored; conflicting and invalid proposals change neither | Accepted | No |
| [0038](0038-invalid-approvals-are-found-when-read.md) | Invalid approvals are found when read | An approval's validity is worked out from current facts on each read, including the whole set of copies; it stops counting at once and only a simulation ends it | Accepted — extended by [0093](0093-what-is-in-a-moves-way-is-worked-out-when-read.md) | No — extends [0033](0033-owner-decisions-are-a-log-beside-the-proposal.md) |
| [0039](0039-the-simulator-reads-only-observed-state.md) | The simulator reads only observed state | Duplicate analysis, suggestions and the simulator read observed values; enrichment selection, path previews and projected issue counts read the approved state | Accepted — refined by [0052](0052-moves-are-planned-from-a-preview-and-give-way-to-removals.md), [0074](0074-tidying-comes-last-and-proposes-artist-and-title-together.md) | No |
| [0040](0040-whole-library-planning-queries-constrain-the-planner.md) | Whole-library planning queries constrain the planner | Queries over every proposal turn off nested loops and JIT for their transaction, because neither application role can run `ANALYZE` | Accepted — extended by [0093](0093-what-is-in-a-moves-way-is-worked-out-when-read.md) | No |
| [0041](0041-a-conflict-touching-an-approval-blocks-the-batch.md) | A conflict touching an approval blocks the batch | A batch cannot be assembled while an approved proposal is in an unresolved conflict; conflicts among undecided proposals do not block, and lapsed or waiting approvals are left out and reported | Accepted | No — extends [0035](0035-contradictory-proposals-cannot-both-be-approved.md) |
| [0042](0042-a-batch-is-a-frozen-copy-with-a-manifest-hash.md) | A batch is a frozen copy with a manifest hash | Assembly copies every operation with its order, dependencies, source hashes and approval, sealed by a hash that confirmation must name; no runtime role can change a stored operation | Accepted | No |
| [0043](0043-a-batch-that-no-longer-matches-cannot-be-confirmed.md) | A batch that no longer matches cannot be confirmed | Drift is worked out when read, never alters the batch, and blocks confirming the whole of it; approvals can still be withdrawn, even from a confirmed batch | Accepted | No |
| [0044](0044-one-open-batch-per-library.md) | One open batch per library | At most one batch, draft or confirmed, is open; it holds everything ready, and the owner can always discard or withdraw it without losing approvals | Accepted | No |
| [0045](0045-only-an-owner-request-can-confirm-a-batch.md) | Only an owner request can confirm a batch | Confirmation is one authenticated request; database privileges stop the worker confirming anything, and confirming starts nothing | Accepted | No |
| [0046](0046-a-workspace-count-is-the-total-of-the-list-it-opens.md) | A workspace count is the total of the list it opens | Every workspace figure and the page it opens share one filter and name their unit; figures are never added; each current proposal that is not rejected is at exactly one of four stages, worked out when read | Accepted — refined by [0095](0095-moves-are-counted-and-listed-apart.md) | No |
| [0047](0047-the-next-step-is-advice-from-ordered-rules.md) | The next step is advice from ordered rules | The first matching rule names one step this release can do and why; nothing reads it as a gate and it starts nothing | Accepted | No |
| [0048](0048-verified-progress-is-unavailable-until-something-can-be-carried-out.md) | Verified progress is unavailable until something can be carried out | It counts only changes carried out and checked, so it has no count before an executor exists; approvals and projections never count | Accepted | No |
| [0049](0049-the-naming-template-is-an-owner-saved-rule-version.md) | The naming template is a rule-set version the owner saves | The API may append a path-naming version and never change one; saving a template invalidates no approval and asks for no simulation | Accepted — extended by [0075](0075-the-credit-convention-is-its-own-rule-set-on-by-default.md) | No — extends [0030](0030-rule-sets-are-append-only-versions.md) |
| [0050](0050-a-projected-path-depends-only-on-its-own-file.md) | A projected path depends only on its own file | A path comes from the template, the file's approved tags and its extension alone; names that could not coexist ignoring case and Unicode form are reported as clashes, never renamed | Accepted | No |
| [0051](0051-a-path-preview-is-computed-once-and-stored.md) | A path preview is computed once and stored | Pages, filters and clashes read stored rows that say which approvals they used and whether anything has changed since; only the newest preview is kept | Accepted | No |
| [0052](0052-moves-are-planned-from-a-preview-and-give-way-to-removals.md) | Moves are planned from a preview and give way to removals | The owner plans moves from a stored preview as ordinary proposals the simulation never touches; a move is invalid while its file may be removed, and runs after removals | Accepted — extended by [0093](0093-what-is-in-a-moves-way-is-worked-out-when-read.md), [0094](0094-a-planned-move-is-identified-by-its-file-and-its-two-paths.md), [0095](0095-moves-are-counted-and-listed-apart.md) | No — refines [0039](0039-the-simulator-reads-only-observed-state.md) |
| [0053](0053-providers-are-called-with-the-standard-library.md) | Metadata providers are called with the standard library's HTTP client | One fixed HTTPS host per provider, no redirects, a bounded answer and a deadline; no HTTP package joins the runtime | Accepted | No |
| [0054](0054-the-request-limit-is-one-database-row.md) | A provider's request limit is one database row, claimed only when a request is due | The limit holds across every worker and restart; Retry-After moves the same row, and more workers never go faster | Accepted | No |
| [0055](0055-provider-consent-is-stored-and-only-the-owner-writes-it.md) | Permission to contact a provider is stored in the database, and only the owner's request changes it | Off by default; the worker can only read it, and checks it in the statement that claims each request | Accepted | No |
| [0056](0056-provider-answers-expire-and-a-files-result-does-not.md) | A provider's answer is cached by request and expires; a file's result is kept separately and does not | Copies asking the same question share one answer; a result keeps its own candidates and changes only when the file is looked up again | Accepted | Yes — candidates have no expiry |
| [0057](0057-a-match-is-judged-by-comparison-never-by-the-provider-score.md) | A match is judged by comparing four facts, never by the provider's score | Matched means exactly one candidate holds up on artist, title, version and duration; version wording on one side only is a difference | Accepted — extended by [0088](0088-sound-alone-never-settles-a-match.md) | No |
| [0058](0058-a-result-is-out-of-date-by-the-facts-it-used.md) | A lookup result is out of date when the facts it recorded no longer hold, judged when read | Lists compare the recorded revision, tags, approvals and rules version with the present ones, without working out the approved state again | Accepted | No |
| [0059](0059-the-owners-metadata-answers-are-a-log-about-the-file.md) | The owner's metadata answers are a log about the file, and an accepted match keeps its own copy of the values | Accept, reject, none, typed value and lock are revocable rows; a match or typed value counts only at the revision it was made against, a lock or rejection always | Accepted — extended by [0080](0080-a-rules-answers-are-kept-apart-and-give-way-to-the-owners.md) | Yes — one log instead of a per-field table |
| [0060](0060-an-answer-makes-its-own-proposal-and-disturbs-no-other.md) | A metadata answer makes its own proposal and leaves the identity of every other proposal alone | Answers stay out of the evidence fingerprint of a set of copies, so accepting ends no unrelated approval and needs no new evaluator version | Accepted — extended by [0068](0068-a-chosen-release-is-one-answer-and-one-proposal.md), [0092](0092-a-decline-removes-proposals-and-changes-no-other.md) | No — extends [0029](0029-proposal-identity-is-derived.md) |
| [0061](0061-a-typed-value-or-a-lock-settles-a-field.md) | A typed value or a lock settles a field, and a match that disagrees with a copy is a conflict | Typed wins, locked proposes nothing, and any other disagreement is shown for the owner to choose | Accepted | No — extends [0031](0031-removal-is-settled-over-identical-audio-and-otherwise-held.md) |
| [0062](0062-accepting-a-match-fills-blanks-unless-told-to-replace.md) | Accepting a match fills blanks, and replacing a value is chosen field by field when accepting | Artist and title only, as the provider gives them; the choice is stored with the answer | Accepted — extended by [0074](0074-tidying-comes-last-and-proposes-artist-and-title-together.md) | No |
| [0063](0063-matches-can-be-accepted-in-bulk-and-only-respelled-that-way.md) | Matched tracks can be accepted in bulk from a stored preview, and only spelling can be replaced that way | Ambiguous tracks are never included; a field is respelled only where capitals, accents or punctuation alone differ, and only if ticked | Accepted | No |
| [0064](0064-an-album-is-looked-for-only-where-the-recording-is-settled-and-none-is-present.md) | An album is looked for only where the recording is settled and no album is present | Only accepted tracks with a blank or placeholder album that no copy fills; any other album is valid and never questioned | Accepted | No — narrows META-09 |
| [0065](0065-a-release-list-counts-only-when-it-is-known-to-be-complete.md) | A release list counts only when it is known to be complete | The releases stored with the match are used if whole and dated, else the list is asked for; one that cannot be completed chooses nothing | Accepted | No |
| [0066](0066-the-earliest-official-artist-album-wins-and-an-unclear-date-goes-to-review.md) | The earliest official artist album wins, and an unclear date goes to review | Plain albums credited to the artist, then singles and EPs; a partial date covers its whole period; compilations are never chosen | Accepted | No — defines META-09's terms |
| [0067](0067-one-edition-supplies-the-track-number-and-year.md) | One edition supplies the track number and year | Earliest year, then digital, CD, other, then the most common form; never a mix of editions | Accepted | No |
| [0068](0068-a-chosen-release-is-one-answer-and-one-proposal.md) | A chosen release is one answer and one proposal, applied whole or not at all | Five fields together; a lock or a disagreeing typed value holds all of it, and a copy that disagrees is a conflict | Accepted | No — extends [0060](0060-an-answer-makes-its-own-proposal-and-disturbs-no-other.md) |
| [0069](0069-clear-albums-are-accepted-in-bulk-and-never-by-themselves.md) | Clear albums are accepted in bulk and never by themselves | The policy suggests, the owner accepts from a stored preview, and only blanks and placeholders are filled that way | Accepted | No |
| [0070](0070-tag-problems-are-found-by-the-simulation-and-missing-values-stay-live.md) | Tag problems are found by the simulation, and missing values stay a live count | Each run stores the problems it finds; "once approved" is worked out when read; missing artist, title and album keep their one existing count | Accepted | No |
| [0071](0071-a-tag-is-called-wrong-only-on-evidence-and-never-for-being-unusual.md) | A tag is called wrong only on evidence, and never for being unusual | Exact stand-ins, impossible values and contradictions only; a value that might be real needs a second fact | Accepted | No |
| [0072](0072-spelling-differences-are-reported-across-the-library-and-never-merged.md) | Spelling differences are reported across the library and never merged | Capitals, accents, punctuation, spaces and "and" only; the less common spelling is reported and nothing is proposed | Accepted | No |
| [0073](0073-only-a-written-marker-or-an-accepted-match-makes-a-guest.md) | Only a written marker or an accepted match makes someone a guest | "feat" or an accepted credit is evidence, punctuation is not; contradictions go to review and no word may be lost | Accepted | No |
| [0074](0074-tidying-comes-last-and-proposes-artist-and-title-together.md) | Tidying comes last and proposes artist and title together | Works on the typed, then accepted, then present value; takes the place of a match's proposal unless that is approved | Accepted — extended by [0078](0078-chosen-names-go-through-the-one-artist-and-title-rewrite.md) | No — refines [0039](0039-the-simulator-reads-only-observed-state.md), extends [0062](0062-accepting-a-match-fills-blanks-unless-told-to-replace.md) |
| [0075](0075-the-credit-convention-is-its-own-rule-set-on-by-default.md) | The credit convention is its own rule set, on by default | The owner can turn it off; switching ends approvals of tidying proposals and no others | Accepted | No — extends [0049](0049-the-naming-template-is-an-owner-saved-rule-version.md) |
| [0076](0076-an-artist-is-the-providers-id-on-an-accepted-match-never-a-name.md) | An artist is the provider's ID on an accepted match, never a name | The credit of an accepted match says who the artists are and how many; stored data only, no new requests | Accepted | No |
| [0077](0077-a-mapping-gives-one-artist-a-name-and-merges-nobody.md) | A mapping gives one artist a name and merges nobody | One revocable answer per identity: the name to use, and which other spellings to change or keep | Accepted | No |
| [0078](0078-chosen-names-go-through-the-one-artist-and-title-rewrite.md) | Chosen names go through the one artist and title rewrite | Names first, tidying second, one proposal, now also for the album artist | Accepted | No — extends [0074](0074-tidying-comes-last-and-proposes-artist-and-title-together.md) |
| [0079](0079-an-unmatched-track-joins-an-artist-only-by-the-owners-word.md) | An unmatched track joins an artist only by the owner's word | The owner ticks an exact spelling; it stops working if another known artist has it too | Accepted | No |
| [0080](0080-a-rules-answers-are-kept-apart-and-give-way-to-the-owners.md) | A rule's answers are kept apart from the owner's, and give way to them | A table the worker derives from stored matches; the owner's answer wins, and revoking a rule stops all its answers at once | Accepted | No — extends [0059](0059-the-owners-metadata-answers-are-a-log-about-the-file.md) |
| [0081](0081-a-rule-is-asked-for-by-name-and-accepts-only-certain-matches.md) | A rule is asked for by name, and accepts only matches that are not in doubt | Library or folder; accepts strong matches, accepts clear albums, or keeps a field's values; its changes still need approval | Accepted | No |
| [0082](0082-the-strength-of-a-match-is-one-of-three-named-reasons.md) | The strength of a match is one of three named reasons, not a score | Found by a code; everything agrees; artist agrees in part | Accepted — extended by [0088](0088-sound-alone-never-settles-a-match.md) | No |
| [0083](0083-a-search-by-hand-waits-in-the-same-queue.md) | A search by hand goes through the same queue, and changes nothing until the owner accepts | Asked by the worker before the next track of a running lookup, under the same limit; only an ID is taken from a link | Accepted — extended by [0087](0087-sound-is-the-last-step-of-a-lookup-and-never-stops-it.md) | No |
| [0084](0084-a-value-is-proposed-only-if-the-files-own-format-can-hold-it.md) | A value is proposed only if the file's own format has a standard place for it | One table of fields and standard tags for MP3, FLAC and M4A; what does not fit is held with a reason | Accepted | No |
| [0085](0085-each-page-loads-its-own-code-when-opened.md) | Each page loads its own code when it is opened, and one boundary catches a page that fails | `React.lazy` for every page but sign-in; a boundary inside the shell offers a reload and never does one itself; the 700 kB limit stays | Accepted | No |
| [0086](0086-the-acoustid-fingerprint-is-made-from-the-stored-one.md) | The fingerprint sent to AcoustID is made from the one the analysis stored | The metadata worker re-encodes it; no audio is read, and that worker still cannot see the music | Accepted | No |
| [0087](0087-sound-is-the-last-step-of-a-lookup-and-never-stops-it.md) | Identifying by sound is the last step of a lookup, and its failure never stops the lookup | Only where identifiers and text left no single match, or on request for one track | Accepted | No — extends [0083](0083-a-search-by-hand-waits-in-the-same-queue.md) |
| [0088](0088-sound-alone-never-settles-a-match.md) | Sound alone never settles a match, and tags that disagree with it send the track to review | A match still needs all four facts from the file; otherwise it is offered to the owner, never accepted in bulk or by a rule | Accepted | No — extends [0057](0057-a-match-is-judged-by-comparison-never-by-the-provider-score.md), [0082](0082-the-strength-of-a-match-is-one-of-three-named-reasons.md) |
| [0089](0089-the-owner-supplies-both-acoustid-keys.md) | The owner supplies both AcoustID keys as deployment settings, and TrackLedger ships none | Two secrets, sent as headers; without both it is not set up | Accepted | No |
| [0090](0090-a-refused-key-stops-the-provider-for-the-run-and-is-remembered.md) | A refused key stops that provider for the rest of the run, and is remembered until an answer arrives | Shown on the page, never counted as "no match"; the next run tries once | Accepted | No |
| [0091](0091-a-declined-value-is-remembered-for-the-audio-not-the-copy.md) | A declined value is remembered for the track's audio, not for the copy that offered it | Holds for any set of copies sharing that audio, through retagging, moves and a new keeper, until taken back or accepted; same value means identical | Accepted | No |
| [0092](0092-a-decline-removes-proposals-and-changes-no-other.md) | A decline takes proposals away and leaves the identity of every other proposal alone | A log of its own outside the fingerprint; limits only what copies offer; rejecting a proposal is not a decline | Accepted | No — extends [0029](0029-proposal-identity-is-derived.md), [0060](0060-an-answer-makes-its-own-proposal-and-disturbs-no-other.md) |
| [0093](0093-what-is-in-a-moves-way-is-worked-out-when-read.md) | What is in a move's way is worked out when read | A move's destination is compared with every file and every other current move each time its validity is read; a collision that appears after planning stops the move counting | Accepted | No — extends [0038](0038-invalid-approvals-are-found-when-read.md), [0040](0040-whole-library-planning-queries-constrain-the-planner.md) |
| [0094](0094-a-planned-move-is-identified-by-its-file-and-its-two-paths.md) | A planned move is identified by its file and its two paths | The template version and tag approvals used are stored beside the move and replaced on planning again, so the same path keeps its approval or rejection | Accepted | No — extends [0029](0029-proposal-identity-is-derived.md) |
| [0095](0095-moves-are-counted-and-listed-apart.md) | Moves are counted and listed apart | Counts and lists leave moves out unless they ask for them or name one file; a batch takes both | Accepted | No — refines [0046](0046-a-workspace-count-is-the-total-of-the-list-it-opens.md) |

## Status values

| Status | Meaning |
|---|---|
| Proposed | Written up, not yet agreed |
| Accepted | Agreed and in force |
| Superseded | Replaced by a later ADR, which it links to |
| Extended | Still in force, but refined by a later ADR, which it links to |
| Rejected | Considered and declined; kept because the reasoning is useful |

An accepted ADR is not edited to reflect a change of mind. Write a new one and mark the old one superseded.

## When to write one

- Deviating from the PRD or the technical architecture. **These additionally require owner approval**, not
  just an ADR.
- Pinning or changing a dependency for a compatibility reason, rather than simply taking the latest version.
- Choosing between approaches with materially different consequences.
- Resolving an item the specifications left to be validated during implementation.

Routine engineering choices do not need one. If the code makes the reasoning obvious, let the code speak.

## Format

Copy [`TEMPLATE.md`](TEMPLATE.md). Number sequentially, never reuse a number. A record carries these fields
and no others:

| Field | Why it is required |
|---|---|
| `Decision:` | One line, so the record is skippable. An agent consulting a directory of forty records pays mostly for having to open each one to find out whether it matters |
| `Forced-by:` | The constraint or conflict that made a decision necessary. Without it the record can be recited but not explained, which is the one thing it is for |
| `Rejected:` | One line per option — the option and the consequence that killed it. A re-litigation guard, not a courtesy: it stops a later session proposing what was already ruled out |
| `Consequences:` | What this commits the project to, and the follow-up work with when it falls due |
| `Verification:` | How it was validated and what was observed |

Two rules come with the field set:

**One decision per record.** A record weighing three separable questions is three records sharing a date.
Splitting them is what lets a later session cite the one it means, and what stops a revisit to one reopening
the other two.

**No implementation detail.** Schemas, signatures, index definitions, algorithms, threshold tables and
per-release task lists are not decisions — they belong in the work item's acceptance criteria, in
`TECHNICAL_ARCHITECTURE.md`, or in the code. A record that specifies the implementation goes stale the first
time the implementation changes, and it goes stale *silently*, because nothing re-reads a record whose
decision still holds. The next session is then told something false by a document it has every reason to
trust.

Content that fits none of the fields is content belonging in another file. That is the test, and it is the
reason the field set is fixed rather than advisory.

Every ADR carries **Verification**, because this project does not accept decisions justified by assumption.
If a decision rests on how a tool actually behaves, that behaviour must have been observed and the
observation recorded — or the field must say plainly that it has not been.

**Records 0001–0028 were written as prose — `## Context`, a section per option, `## Decision` — and were
rewritten into the fields above on 2026-12-07.** The rewrite changed form only. No decision, reason code,
threshold, check order or verification result was altered; the two corrections already embedded in 0024 and
0026 are preserved verbatim, because a contradiction that was acted on has to stay visible. What was removed
is implementation that lives elsewhere and would go stale here: table definitions, SQL, function signatures,
API response bodies, settings tables and environment-variable names, all of which are in the models,
migrations, generated OpenAPI schema and configuration module. Two things were added rather than removed:
0013 and 0014 had no deviation line at all and now carry one, and the `Supersedes: nothing` lines that said
nothing were folded into the deviation line of the record they refine. Earlier wording is in git history if
it is ever needed.

**Two records decide more than one thing**, against the one-decision rule above, and say so in a
`Decides … together` line under their header: [0023](0023-peak-envelopes-are-a-per-revision-cached-artefact.md)
(storage, pool and decoder) and [0026](0026-a-dom-test-environment-and-an-explicit-media-fake.md) (test
environment and media fake). They were not split, because the numbers are cited
over three hundred times across the code and the other records, and splitting would renumber identifiers
that other files depend on. Splitting one is a decision of its own, and would be done by superseding rather
than by renumbering.
