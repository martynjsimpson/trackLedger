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
