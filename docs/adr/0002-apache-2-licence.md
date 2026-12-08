# 0002. Apache-2.0 licence

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** No — confirms the recommendation in `PRD.md` §9, which made it "subject to
owner approval and dependency compatibility". Owner approved 2026-11-30.

**Decision:** Apache-2.0, with the canonical text committed verbatim as `LICENSE` and attribution and
third-party notes in `NOTICE`. Provider-supplied metadata and artwork are not covered and remain subject to
each provider's terms.

**Forced-by:** `PRD.md` §9 recommends Apache-2.0 but leaves it explicitly unconfirmed. The repository was
created public with no licence, which is no licence grant at all: without one nobody has permission to use,
modify or redistribute the code, whatever the repository's visibility suggests. The specifications also flag
potential copyleft exposure from dependencies arriving later — FFmpeg's build options and Essentia.

**Rejected:**

- MIT — permissive and shorter, but no explicit patent grant.
- AGPL-3.0 — deters commercial appropriation, but constrains the legitimate self-hosting user who makes a
  local modification, and is incompatible with some downstream use.

**Consequences:** Contributions are inbound under Apache-2.0 by §5 of the licence, so no separate CLA is
needed. `NOTICE` must be kept current as dependencies and providers are added. Apache-2.0 is one-way
compatible with GPLv3 and **not** with GPLv2, which constrains the audio analysis libraries chosen in
releases 0.3 and 0.6. A third-party licence inventory is required before distribution; release 0.1 generates
SBOMs in the release workflow to support it.

**Verification:** Every dependency installed and verified for release 0.1 is permissively licensed — MIT,
BSD, Apache-2.0 or PSF — and compatible with Apache-2.0 distribution; the sets are enumerated in
[ADR-0001](0001-toolchain-and-runtime-versions.md). `LICENSE` was fetched from
`https://www.apache.org/licenses/LICENSE-2.0.txt` and committed verbatim, including the appendix, rather
than retyped.

**Not verified, and tracked:** FFmpeg and Essentia are not dependencies of release 0.1 and are not shipped
in its images. FFmpeg's licence depends on its build configuration (LGPL or GPL) and Essentia is AGPL-3.0
with commercial licensing available, which would be incompatible with Apache-2.0 distribution if linked.
Both must be assessed before releases 0.3 and 0.6 respectively. FFmpeg was subsequently assessed in
[ADR-0016](0016-ffmpeg-and-chromaprint-as-separate-programs.md); Essentia remains open.
