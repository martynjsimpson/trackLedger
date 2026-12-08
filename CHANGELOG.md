# Changelog

Notable changes to TrackLedger, newest first.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions
follow [Semantic Versioning](https://semver.org/). The root [`VERSION`](VERSION) file is the
source of truth for the current number; see
[CONTRIBUTING.md](CONTRIBUTING.md#versioning-and-releases).

This file starts at the adoption of the work-management model. Releases 0.1.0 through 0.3.1
shipped before it and are recorded in the
[GitHub releases](https://github.com/martynjsimpson/trackLedger/releases), the `v*` tags, and
[`docs/archive/PROGRESS.md`](docs/archive/PROGRESS.md). They are deliberately not reconstructed here — an
invented history reads exactly like a real one.

## Unreleased

## 0.3.11 — Verification

**One fix aside, no user-facing change, deliberately.** This release is about the project's
own verification rather than the product: apart from the concurrency fix recorded below,
nothing it contains alters what the application does, and there is accordingly little in it to
try out. It was taken before the 0.4 work because the 0.3.10 release found two gaps in its own
verification. The fix is here because a test written for this release found a real defect,
which is what the release was for.

- The standing list of tests deliberately not written is retired. All 148 of its entries were
  judged once, on whether each would catch something the suite would otherwise miss: 81 tests
  written, 37 confirmed already covered by a test that exists, 28 dropped with the reason
  recorded, 2 closed by this release's frontend work. Two entries marked resolved turned out
  not to be, and are now actually covered. The judged file is preserved in git history at its
  deletion commit; no copy is kept in the repository.
- The test suite grew from 1090 to 1382 backend tests, and from 240 frontend tests in 21 files
  to 267 in 25.
- The central theme's Drawer and Modal footer-offset overrides are under test for the first
  time. They shipped untested because the test harness mounted the provider without the
  theme; 0.3.10 made them testable and added no tests for them.
- Four badge states the fixture library could not produce — an automatically matched pair, a
  recorded owner verdict, a review gone stale, and a degraded system status — are now
  reachable by tests that establish them, so the longest labels REQ-033 named can be asserted
  rather than assumed.
- `CONTRIBUTING.md` now records that running `pytest` directly, with the test-database URL
  unset, resets whichever database is listening on the development port. It names the port,
  the credentials and the database, so a reader can tell whether their own is at risk. The
  behaviour arrived in 0.3.5 and was documented only in a module docstring until now.

### Fixed

- Two simultaneous requests to scan or analyse the same library no longer give one of them an
  internal error. Which caller wins is settled by a database constraint, and the loser was
  told so properly only when it owned no transaction of its own — but every real caller owns
  one, so in practice the loser received the raw constraint violation and found its
  transaction already discarded. The losing caller now gets the ordinary "library is busy"
  refusal, with its transaction intact. Found by a race test written for this release, which
  failed on CI after passing on macOS, where the threads did not collide.

### Measured badge geometry

Recorded here because it is a hand measurement that no test reproduces. Method, stated so it
is comparable with 0.3.10's: the application was driven at each width with the backend and a
seeded throwaway database, and per badge the root and label `scrollWidth` were compared
against `clientWidth` — the same overflow test 0.3.10 used — plus the text range's rectangle
against the badge's own box, the label's `text-overflow`, and whether any non-scrolling
`overflow: hidden` ancestor cuts the text. That last check is new in this release and is
stronger than 0.3.10's, which compared each badge only against its own box. Row heights are
`getBoundingClientRect().height`.

No badge clips at 1440, 1024, 768 or 390 pixels, on the duplicate group list, the group
drawer, candidate pairs or Settings. Label sizes are constant across widths, the badges not
being shrinkable:

| Label | Width × height (px) |
| --- | --- |
| Automatically matched | 149.2 × 16 |
| you judged: equivalent | 147.7 × 16 |
| you judged: distinct | 132.1 × 16 |
| changed since reviewed | 150.5 × 16 |
| 1 changed | 71.1 × 16 |
| ! Degraded | 94.3 × 20 |

Maximum row height in pixels by viewport width:

| Table | 1440 | 1024 | 768 | 390 |
| --- | --- | --- | --- | --- |
| Duplicate group row | 55.6 | 75.9 | 75.9 | 75.9 |
| Catalogue rows | 43 | 43 | 55.6 | 55.6 |
| Settings rows | 43 | 61.6 | 81.9 | 142.8 |

Settings rows grow as columns narrow, which is the layout working rather than failing. These
are absolute figures; unlike 0.3.10's they have no before-and-after pair, because this release
changed no layout — it only made states reachable that could not previously be rendered.

### Known and deliberate

- A second Retry of a cancelled scan returns 200 and leaves two queued scans. Found by this
  release's audit and not fixed by it, because the item that found it writes tests rather than
  backend code. It is pinned by a strict expected-failure test, so the test fails the moment
  the endpoint is corrected and the marker cannot outlive the defect.
- One test cannot run on macOS, needing a filename the filesystem refuses to create. It skips
  with that reason stated and runs on Linux CI, so a local run on a Mac is one test short of a
  CI run.

## 0.3.10 — Catalogue search, sorting and columns

- Catalogue search now matches every word wherever each one appears, so a search combining an artist word and an album word finds the track even though the words come from different fields. A search accepts up to eight words, and `%` and `_` are searched for as characters rather than as wildcards.
- Sort the catalogue by clicking a column heading. Clicking the active column reverses the direction, and a heading the server cannot sort on is not clickable.
- The catalogue's Sort by dropdown now follows the same rule as the headings: a newly chosen column starts descending and the listing returns to page 1. Previously the dropdown changed the column while leaving you on the page and direction you were already on.
- Choose which catalogue columns to show, and their order. Twenty-seven columns are offerable, your choice is kept between visits, and Title cannot be removed so a row is always identifiable.
- Playback controls read last in a catalogue row instead of first, so titles line up down the table, and they sit inline in the file detail and duplicate review drawers.
- One Reset filters control returns a filter row to unfiltered, on the catalogue, the duplicate groups and candidate pairs tables, and Jobs in both its modes. It leaves your sort and your selection alone, and does nothing when nothing is filtered.
- Badges show their whole label at every window width. Labels including `unsupported`, `lossless`, `malformed` and `succeeded` were being cut off, and on a narrow window the squeezed badge pushed the text beside it onto an extra line.

## 0.3.9 — Jobs, Catalogue and duplicate review (Released)

- Generate waveforms for both tracks in each pair on the current Candidates page. Tracks with existing or pending waveforms are skipped.
- Catalogue keeps Play and Add to queue side by side in a Playback column so track titles fit on the same row. Add to queue now uses a plus icon.
- Catalogue now shows FLAC on its own in the Format column, without the redundant lossless badge.
- Job History includes cancelled jobs and can filter by cancelled status.
- Running Jobs and Job History use Catalogue-style tables and filters. Durations show minutes and seconds below one hour, then hours and minutes.

## 0.3.8 — Job visibility and duplicate review (Released)

- Release builds reuse verification of the tagged main commit. Main reuses CI for a matching tested PR tree.
- Running Jobs and Job History support sorting, filters and pagination. Waveform jobs identify the file and revision.
- Library-specific recording rules can accept verified pairs automatically. Full-track checks account for silence and differing album transitions.
- Bulk keeper acceptance previews the library selection and saves progress per group. Interrupted batches resume from their committed decisions.

## 0.3.7 — Duplicate review (Released)

### Added

- Candidate pairs show cached waveforms on a shared time and volume scale. Playing a copy generates its waveform on demand.

### Changed

- The proven equality table separates the reason for the recommendation from the keeper’s filename and folder. Long paths wrap within the keeper column. Review opens the full comparison.

### Fixed

- The docked player stays above review drawers and dialogs. Their content scrolls within the space above the player.

- Duplicate analysis compares current revisions of distinct, present files. The Candidates page and counts exclude historical matches, including two versions of the same file at one path.

## 0.3.6 — Duplicate analysis fixes (Released)

### Fixed

- Duplicate analysis renews its lease during long stretches of evidence reuse and fingerprint comparison, so it can reach keeper selection even when few new matches are found.
- The FFmpeg version check allows 15 seconds for startup. After an unsuccessful launch, the next capability check after one minute retries the probe. The dashboard now describes unavailable evidence checks accurately.
- Duplicate coverage counts only the current revisions of eligible files. Evidence from earlier revisions could push coverage above 100%.

## 0.3.5 — Audition (Released)

### Added

- Authenticated byte-range playback of original catalogue files and a persistent player in the signed-in shell.
- Play and queue controls in the catalogue, file detail, duplicate groups and candidate pairs. Upcoming items stay in the current browser session.
- Full-track waveform seeking with a conventional seek bar during generation or failure. Migration 0006 adds a revision cache and the media worker pool.

### Fixed

- Migration 0005 removes full acoustic fingerprints from the equality index. Analysis preserves the full value and can store evidence for long tracks.
- Local integration tests check database reachability. CI requires its PostgreSQL tests to run.

### Upgrade

Back up PostgreSQL before redeploying. To roll back, restore that backup. The old index cannot hold large fingerprints recorded after the upgrade. Include the new media service and keep the music mount read-only. Waveforms are generated on demand. Rerun any analysis that previously failed on fingerprint storage.
