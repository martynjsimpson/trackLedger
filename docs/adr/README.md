# Architecture decision records

Material decisions are recorded here so that the reasoning survives the conversation it happened in.

[`PRD.md`](../PRD.md) and [`TECHNICAL_ARCHITECTURE.md`](../TECHNICAL_ARCHITECTURE.md) are the agreed
baseline. An ADR records a decision that **deviates from that baseline**, **resolves something the baseline
left open**, or **chose between materially different options** where the rationale would not be obvious from
the code later.

## Index

| # | Title | Status | Deviation? |
|---|---|---|---|
| [0001](0001-toolchain-and-runtime-versions.md) | Toolchain and runtime versions | Accepted | No — resolves an open item |
| [0002](0002-apache-2-licence.md) | Apache-2.0 licence | Accepted | No — confirms the recommendation |
| [0003](0003-database-credential-contract.md) | Database credential contract | Accepted | **Yes** — owner approved |
| [0004](0004-single-database-role-in-0-1.md) | Single application database role in release 0.1 | Accepted | **Yes** — owner approved |
| [0005](0005-read-only-mount-verification.md) | Verifying the read-only music mount without writing to it | Accepted — extended by [0007](0007-library-access-mode-detection.md) | No — resolves an open item |
| [0006](0006-synchronous-database-access.md) | Synchronous database access throughout | Accepted | No — resolves an open item |
| [0007](0007-library-access-mode-detection.md) | Library access is a detected mode, not a fixed assumption | Accepted | No — refines an open item |
| [0008](0008-configurable-container-uid-gid.md) | Configurable container UID and GID (PUID/PGID) | Accepted | No — implements a requirement |
| [0009](0009-no-ffmpeg-in-release-0-2.md) | No FFmpeg in release 0.2 | Accepted | **Yes** — owner approved |
| [0010](0010-technical-properties-on-the-revision.md) | Technical audio properties on the revision | Accepted | Minor — see the ADR |
| [0011](0011-library-provisioned-from-configuration.md) | The library is provisioned from configuration by the migration task | Accepted | No |
| [0012](0012-real-world-text-is-not-storable-text.md) | Real-world tag text is cleaned and fitted; each file is isolated in a savepoint | Accepted | No |
| [0013](0013-issue-counts-are-about-audio.md) | Issue counts are about audio; files that are not audio get their own tile and filter | Accepted | No |
| [0014](0014-per-format-reader-versions.md) | Reader versions are per format, and re-reading refreshes the observation | Accepted | Minor — see the ADR |
| [0015](0015-bitrate-is-not-comparable-across-codecs.md) | A bitrate belongs to its codec, and is never compared across codecs | Accepted — extended by [0020](0020-cross-codec-quality-is-held-for-review.md) | No |
| [0016](0016-ffmpeg-and-chromaprint-as-separate-programs.md) | FFmpeg and Chromaprint arrive in 0.3 as separate programs, and are optional at runtime | Accepted | No — discharges [0009](0009-no-ffmpeg-in-release-0-2.md) |
| [0017](0017-encoded-payload-hash-domains.md) | What an encoded-payload hash covers, per container, and why decoded comparison is lossless-only | Accepted | No — resolves an open item |
| [0018](0018-equality-groups-and-fuzzy-pairs.md) | Equality is grouped, similarity is paired, and group identity is derived | Accepted | No |
| [0019](0019-one-library-operation-at-a-time.md) | One operation per library, through an explicit reservation | Accepted | No |
| [0020](0020-cross-codec-quality-is-held-for-review.md) | Cross-codec quality is incomparable by default, with one configurable exception | Accepted | No |
| [0021](0021-fingerprint-thresholds-and-coverage.md) | Acoustic classification needs similarity, coverage and duration; coverage is measured against the longer track | Accepted | No — resolves an open item |
| [0022](0022-the-worker-proves-the-assets-mount-writable.md) | The worker proves the assets mount is writable, because the API holds it read-only | Accepted | No |
| [0023](0023-peak-envelopes-are-a-per-revision-cached-artefact.md) | Peak envelopes are a per-revision cached artefact, generated lazily in a media pool | Accepted | Minor — see the ADR |
| [0024](0024-one-resolution-path-for-library-media.md) | One resolution path for library media, and the framework's range implementation | Accepted | No — implements a requirement |
| [0025](0025-equality-indexes-cover-only-grouped-mechanisms.md) | Equality indexes cover only the mechanisms that group, and the value they index is bounded | Accepted | No — corrects an index against the model |
| [0026](0026-a-dom-test-environment-and-an-explicit-media-fake.md) | A DOM test environment, opted into per file, and an explicit media fake | Accepted | No — resolves a position recorded in code |
| [0027](0027-client-side-user-preferences.md) | Client-side user preferences: one namespaced versioned store, discarded rather than migrated | Accepted | No — resolves an open item |
| [0028](0028-the-theme-is-a-shared-module-and-overrides-are-bounded.md) | The theme is a shared module, and an app-wide component override is bounded to the defect it answers | Accepted | No — resolves an open item |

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

Copy [`TEMPLATE.md`](TEMPLATE.md). Number sequentially, never reuse a number.

Every ADR carries a **Verification** section, because this project does not accept decisions justified by
assumption. If a decision rests on how a tool actually behaves, that behaviour must have been observed and
the observation recorded — or the section must say plainly that it has not been.
