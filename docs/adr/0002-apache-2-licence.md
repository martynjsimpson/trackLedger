# 0002. Apache-2.0 licence

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** No — confirms the recommendation in `PRD.md` §9, which made it "subject to
owner approval and dependency compatibility". Owner approved 2026-11-30.

## Context

`PRD.md` §9 recommends Apache-2.0 but leaves it explicitly unconfirmed, conditional on owner approval and on
dependency compatibility. The repository was created public with no licence, which means no licence grant at
all: without one, nobody has permission to use, modify or redistribute the code, whatever the repository's
visibility suggests.

The specifications also flag potential copyleft exposure from dependencies arriving in later releases —
FFmpeg build options (`PRD.md` §7, `TECHNICAL_ARCHITECTURE.md` §11) and Essentia (`TECHNICAL_ARCHITECTURE.md`
§6, "potential copyleft implications").

## Options considered

### Option A — Apache-2.0

Permissive, with an explicit patent grant and a NOTICE convention for attribution. The PRD's recommendation.

### Option B — MIT

Permissive, shorter and more widely recognised, but no explicit patent grant.

### Option C — AGPL-3.0

Strong copyleft: anyone offering a modified TrackLedger over a network must publish their source. Deters
commercial appropriation, but constrains legitimate self-hosting users who make local modifications, and is
incompatible with some downstream use.

## Decision

**Apache-2.0.** The canonical licence text is committed verbatim as `LICENSE`, with copyright attribution and
third-party content notes in `NOTICE`, per Apache convention.

Provider-supplied metadata and artwork are **not** covered by this licence and remain subject to each
provider's terms. This is stated in `NOTICE` and in `README.md`.

## Consequences

- Clear permission to use, modify and redistribute, with patent protection for users and contributors.
- Contributions are inbound under Apache-2.0 by §5 of the licence; no separate CLA is needed.
- `NOTICE` must be kept current as dependencies and providers are added.
- Apache-2.0 is one-way compatible with GPLv3 but **not** with GPLv2. This constrains later dependency
  choices, which matters directly for the audio analysis libraries in releases 0.3 and 0.6.
- A third-party licence inventory is required before distribution (`TECHNICAL_ARCHITECTURE.md` §11). Release
  0.1 generates SBOMs as part of the release workflow to support this.

## Verification

Every dependency installed and verified for release 0.1 is permissively licensed — MIT, BSD, Apache-2.0 or
PSF — and compatible with Apache-2.0 distribution. The backend and frontend sets are enumerated in
[ADR-0001](0001-toolchain-and-runtime-versions.md).

The `LICENSE` file was fetched from `https://www.apache.org/licenses/LICENSE-2.0.txt` and is committed
verbatim, including the appendix, rather than retyped.

**Not an issue yet, but tracked:** FFmpeg and Essentia are **not** dependencies of release 0.1 and are not
shipped in its images. FFmpeg's licence depends on its build configuration (LGPL or GPL), and Essentia is
AGPL-3.0 with commercial licensing available — which would be incompatible with Apache-2.0 distribution if
linked. Both must be assessed before release 0.3 and 0.6 respectively, as the specifications require.
