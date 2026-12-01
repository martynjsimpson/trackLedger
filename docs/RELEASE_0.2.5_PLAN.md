# Release 0.2.5 — Native FLAC and M4A catalogue support: Implementation Plan

**Status:** Implemented and verified locally; awaiting NAS acceptance | **Date:** 2026-12-01 | **Target version:** `0.2.5`
**Previous release:** `v0.2.4` (0.2 close-out) | **Next milestone:** 0.3 duplicate analysis

An intermediate release. It extends the read-only catalogue to FLAC and M4A as first-class formats,
before 0.3 builds duplicate analysis on top of an MP3-only schema and has to be retrofitted.

---

## 1. Starting state, established rather than assumed

Verified in the repository on 2026-12-01, before planning anything:

| Fact | Evidence |
|---|---|
| `main` is clean and matches `origin/main` and `v0.2.4` | `git status`, `git rev-parse v0.2.4 main` both `91b9d44` |
| Version is `0.2.4` in all three places | `VERSION`, `backend/trackledger/__about__.py`, `frontend/package.json` |
| Tags `v0.1.0`…`v0.2.4` exist; **no `v0.2.5`** | `git tag` |
| The catalogue schema is already format-neutral | `persistence/catalogue.py` — no ID3-specific column; `codec`, `raw_frames`, `tag_versions` are generic |
| MP3-only is enforced in exactly two places | `traversal.py:61` `SUPPORTED_SUFFIXES = {".mp3"}` and `observer.py:172` `if path.suffix.lower() != ".mp3"` |
| `file_revision.observer_version` already exists | `catalogue.py:325` — the invalidation hook this release needs is already persisted |
| Artwork is content-addressed and format-agnostic | `catalogue/artwork.py` — keyed by SHA-256, stores original bytes, decodes under limits |
| Mutagen 1.48.1 is installed and handles FLAC and MP4 natively | `uv.lock`; probed directly, §3 below |
| Issue counts are already restricted to audio | ADR-0013, `_audio_only()` in `catalogue_routes.py` |

**ADR-0013 anticipated this release** and is worth quoting, because it means the 0.2.4 metrics design
does not need reworking: "When 0.3+ adds formats (FLAC, AAC), 'unsupported' shrinks on its own.
Nothing here hard-codes MP3; the distinction is whether the scanner could parse the file, not what
extension it has."

### What is genuinely missing, not merely unverified

- No container/codec distinction. `file_revision.codec` holds `mp3-mpeg1-layer3`; there is nothing
  that separates M4A/AAC from M4A/ALAC, and nothing that records lossless versus lossy.
- No bit depth, and no record of **how** a bitrate was obtained.
- The unsupported bucket conflates unsupported *audio* (WAV, WMA) with ancillary files (JPG, TXT).
  §4 of the brief requires those to be distinguishable; nothing persisted today can distinguish them.
- Scan counters do not reconcile: every entry increments `files_seen`, but an unsupported file
  increments none of added/updated/unchanged. The owner's 50,140 seen / 43,464 added / 38 unchanged
  is this, not data loss. Confirmed by reading `scanner.py:234-269`.

---

## 2. Scope

| Format | 0.2.5 behaviour |
|---|---|
| MP3 | Unchanged. Existing observations stay valid and are **not** re-read |
| FLAC (`.flac`) | First-class read-only catalogue: Vorbis comments, PICTURE blocks, lossless properties |
| M4A (`.m4a`) | First-class read-only catalogue: MP4/iTunes atoms, `covr`, AAC **and** ALAC distinguished |
| WAV, WMA, other audio | Inventoried and classified as unsupported *audio*. No deep parsing |
| Ancillary | Inventoried as ancillary, excluded from audio metrics, as today |

Not in this release: duplicate grouping or matching, payload hashing, fingerprints, external
metadata, BPM/key calculation, any write path, transcoding, format normalisation, UI redesign.

---

## 3. Dependency finding — verified, not assumed

Probed against the installed Mutagen 1.48.1 on Python 3.13 before committing to a design:

```
FLAC  StreamInfo: length sample_rate channels bits_per_sample bitrate total_samples
      bitrate IS populated (99,488 bps on a 2 s fixture) — mutagen derives it from frame sizes
      tags: VCFLACDict. list(tags) yields (key, value) pairs preserving ORIGINAL CASE and REPEATS
      pictures: list[Picture] with type/mime/desc/data; width/height/depth are 0 when undeclared
MP4   MP4Info: length sample_rate channels bits_per_sample bitrate codec codec_description
      AAC  -> codec 'mp4a.40.2', codec_description 'AAC LC'
      ALAC -> codec 'alac',      codec_description 'ALAC'
      tags: '©nam' '©ART' 'trkn' (tuples) 'covr' (MP4Cover) '----:com.apple.iTunes:KEY' (MP4FreeForm)
Errors: a WAV named .flac -> FLACNoHeaderError; garbage .m4a -> MP4StreamInfoError;
        a truncated .flac -> MutagenError. All are MutagenError subclasses.
```

**No new dependency is required**, so ADR-0002's licence position is unchanged and no new packaged
binary is distributed. ADR-0009 (no FFmpeg in 0.2) stands: FFprobe is still not needed, because
Mutagen reads every property this release records from the container and stream headers.

### Two findings that change the design

1. **ALAC's reported bitrate is the decoded PCM rate, not the stored rate.** Mutagen reported
   1,411,200 bps for a 2-second ALAC file that is 34,875 bytes on disk — approximately 139 kbps
   actual. 1,411,200 is exactly 44,100 × 16 × 2. Recording that number without recording what it
   means would be worse than recording nothing, so **every bitrate carries its source** and lossless
   bitrates are never compared against a lossy threshold.
2. **AAC's `bits_per_sample` is 16, and meaningless.** A lossy codec has no bit depth. Bit depth is
   recorded for lossless codecs only; for AAC it is NULL, not 16.

---

## 4. Work items

### W1 — Format registry

New `catalogue/formats.py`: one table mapping suffix → container, codec family, and **reader
version**. `traversal.SUPPORTED_SUFFIXES` becomes derived from it, so support is declared once.

Reader versions are **per format**, which is the point:

| Suffix | Reader version | Why |
|---|---|---|
| `.mp3` | `0.2.0` | Unchanged in 0.2.5. Existing MP3 observations remain valid and are not re-read |
| `.flac` | `0.2.5` | New |
| `.m4a` | `0.2.5` | New |

A single global `OBSERVER_VERSION` would invalidate all 43,502 existing MP3 observations and force a
rehash of the owner's whole library for no gain. The brief explicitly does not require that.

### W2 — Reader adapters

`catalogue/readers/` — `base.py` (shared contract and coercion helpers), `mp3.py`, `flac.py`,
`mp4.py`. `observe_file` keeps hashing, the identity re-check either side of the read, and error
handling; it dispatches metadata to one adapter. MP3 logic moves **unchanged**.

Each adapter returns the same `FileObservation`, populating:

| Field | MP3 | FLAC | M4A |
|---|---|---|---|
| `container` | `mp3` | `flac` | `mp4` |
| `audio_codec` | `mp3` | `flac` | `aac` / `alac` |
| `lossless` | `false` | `true` | `false` / `true` |
| `bit_depth` | NULL | `bits_per_sample` | ALAC only |
| `bitrate_source` | `frame_header` | `frame_sizes` | `container_header` |
| `codec` (detailed) | `mp3-mpeg1-layer3` | `flac` | `aac-lc` / `alac` |
| native entries | ID3 frames | Vorbis comments, in original case, repeats kept | atoms, incl. freeform |
| `tag_versions` | `ID3v2.4` | `Vorbis Comment` | `MP4 iTunes metadata` |

Native values map into the existing `artist`/`title`/`album`/… columns for search. The originals stay
in `raw_frames` with their multiplicity. Nothing is flattened destructively.

### W3 — Schema migration `0003`

Additive only. No table is rewritten, no row is deleted, every column is nullable or defaulted.

| Table | Column | Backfill |
|---|---|---|
| `file` | `kind` | From extension, in SQL: `audio_supported` / `audio_unsupported` / `ancillary` / `other` |
| `file_revision` | `container`, `audio_codec`, `lossless`, `bit_depth`, `bitrate_source` | MP3 rows derived from the existing `codec` column — **no file is re-read** |
| `file_artwork` | `source` | `id3-apic` for existing rows |
| `scan_run` | `files_unsupported`, `files_failed`, `files_promoted` | 0 |

The MP3 backfill is the reason this upgrade does not need a full rescan: `codec LIKE 'mp3%'` with
`parse_status = 'ok'` is sufficient evidence to set `container = 'mp3'`, `audio_codec = 'mp3'`,
`lossless = false`.

### W4 — Promotion of already-inventoried FLAC and M4A

**The critical requirement.** The owner has 1,702 FLAC and M4A files recorded as
`state = 'unsupported'` with no revision. Their size and mtime will not change, so an incremental
scan must not skip them forever.

Two mechanisms, because they cover different cases:

1. Those files have **no current revision**, so the incremental skip in `scanner.py:354` cannot fire
   and they are observed on the next incremental scan as a matter of course. Promotion is a natural
   consequence of W1, not a special case.
2. The incremental skip additionally compares the stored `observer_version` against the version
   required for that suffix. This covers a revision that exists but was produced by an older reader,
   and is the mechanism every later parser improvement will use.

Guarantees: stable `file.id`, preserved `first_seen_at`, a new revision under the existing immutable
revision design, `files_promoted` counted separately from `files_added`. A support-status change is
**not** reported as physical file replacement.

Because migration sets `kind` from the extension while `state` stays `unsupported` until the scan,
the pair `kind = 'audio_supported' AND state = 'unsupported'` means exactly "newly supported, not yet
analysed" — surfaced as an Overview metric so the owner can see the 1,702 waiting, and see it reach
zero.

### W5 — Artwork across formats

FLAC PICTURE blocks and MP4 `covr` entries through the existing content-addressed store.
Deduplication across formats is automatic: identical bytes are the same SHA-256.

- `FileArtwork.source` records provenance (`id3-apic`, `flac-picture`, `mp4-covr`).
- **MP4 `covr` carries no picture type and no description.** `picture_type` is NULL, not 3. Front-cover
  certainty is not invented where the format does not encode it.
- FLAC declared width/height/depth of 0 means undeclared, not zero-sized; decoded dimensions are
  what get stored.
- Existing bounds (16 MB extract, 50 Mpixel decode, isolated corrupt images) apply unchanged.

ART-01 is already implemented for MP3; the gap was format coverage, not the asset path. Embedded
artwork coverage becomes a measured metric rather than one deferred to 0.6.

### W6 — Metrics, filters and the dashboard

- Composition: total, audio, **unsupported audio**, **ancillary**, awaiting promotion. They reconcile,
  and the page states the denominator, as ADR-0013 requires.
- `low_bitrate` is **scoped to MP3** with a measured bitrate, and relabelled accordingly. Applying a
  192 kbps threshold to FLAC or ALAC would be meaningless; §3's ALAC finding makes it actively wrong.
- Per-codec technical summaries: codec composition (container + codec + lossless), and bitrate bands
  per lossy codec. No global cross-codec quality score.
- `format` and `codec` filters, allowlisted exactly as sorting is.
- Container, codec, lossless and bit depth shown in the file list and detail. Native metadata rendered
  as text, never as HTML.
- Scan counters reconcile: `seen = added + updated + unchanged + unsupported + failed`, with
  `promoted` reported alongside.

### W7 — Fixtures and tests

Synthetic fixtures generated by a committed script from a generated tone — no owner music, nothing
copyrighted. FLAC 16-bit and 24-bit, tagged and untagged, repeated and custom Vorbis comments,
PICTURE blocks; AAC and ALAC M4A, freeform atoms, multiple `covr`; uppercase extensions; a WAV named
`.flac` and a truncated FLAC for the misleading-extension and malformed paths.

Gates per §8 of the brief, including a populated-database upgrade from the actual `v0.2.4` schema and
the promotion assertion.

### W8 — Documentation, version bump, release

PRD and technical architecture revised in place. ADRs for the decisions worth recording. Then the
established release workflow: no tag overwrite, no bypassed gate.

---

## 5. Acceptance criteria

| # | Criterion |
|---|---|
| A1 | Existing MP3 catalogue, search, filters, jobs, auth, deployment and safety tests pass unchanged |
| A2 | FLAC: tagged, untagged, repeated and custom comments, PICTURE blocks, 16- and 24-bit, truncated |
| A3 | M4A: AAC and ALAC distinguished by codec, freeform atoms, multiple covers, malformed streams |
| A4 | A WAV named `.flac` is recorded as malformed, never as a successful parse |
| A5 | Uppercase `.FLAC` and `.M4A` are supported; case is not significant |
| A6 | Identical artwork bytes in an MP3 and a FLAC resolve to one asset |
| A7 | `low_bitrate` returns no FLAC or ALAC file, asserted |
| A8 | Composition metrics reconcile to the catalogue total |
| A9 | A populated 0.2.4 database migrates with stable file IDs, history and credentials intact |
| A10 | Previously unsupported FLAC/M4A are processed by the **next incremental** scan, with stable IDs |
| A11 | Existing MP3 revisions are **not** re-read by that scan |
| A12 | An unchanged rescan is idempotent: no duplicate revisions, no duplicate assets |
| A13 | Fixture bytes are byte-identical before and after a full scan; music mount read-only |
| A14 | Lint, types, tests, migrations and a mixed-format smoke test pass on the exact production image |

---

## 6. Risks

| Risk | Handling |
|---|---|
| A misleading extension yields trusted audio data | Content validation; a supported extension with an unparseable stream is a recorded error |
| ALAC bitrate misread as a quality figure | `bitrate_source` persisted; lossless excluded from lossy thresholds; no cross-codec score |
| Upgrade forces a full rehash of 43,502 MP3s | Per-format reader versions; MP3 stays `0.2.0`; MP3 fields backfilled in SQL |
| Promotion silently skipped forever | Two independent mechanisms (W4), plus an explicit test and an Overview metric that must reach zero |
| Metric changes misread as data loss | Release notes state which counts move and why; scan counters reconcile explicitly |
| Scope creep into 0.3 | No matching, hashing of payloads, fingerprints or write path. Nothing in this plan proposes one |

---

## 7. What this release will not do

No transcoding, conversion action, format normalisation or destructive replacement. No duplicate
matching or grouping. No encoded-payload hashing. No fingerprints. No external metadata or artwork
retrieval. No write path of any kind. No automatic scan on deployment. No broad UI redesign. No
support for WAV, WMA, raw AAC, MP4 video or DRM-protected files. Work stops at 0.2.5.

---

## 8. Closeout — executed results, 2026-12-01

Recorded as executed or unverified, never as expected.

### Acceptance criteria

| # | Criterion | Result |
|---|---|---|
| A1 | Existing MP3 behaviour, auth, deployment, safety regressions | **Executed.** 469 backend tests pass; the full smoke gate passes against the production image |
| A2 | FLAC: tagged, untagged, repeated and custom comments, pictures, 16/24-bit, truncated | **Executed.** `tests/test_readers.py::TestFlac`, 12 tests |
| A3 | M4A: AAC and ALAC distinguished, freeform atoms, multiple covers, malformed | **Executed.** `tests/test_readers.py::TestM4a`, 16 tests including the codec-refusal table |
| A4 | A WAV named `.flac` is malformed, never a successful parse | **Executed.** Tests and the smoke gate; the gate also asserts it claims no container |
| A5 | Uppercase extensions supported | **Executed** for `.FLAC` by a real fixture; `.M4A` is covered by the registry test only — recorded in `TEST_DEBT.md` |
| A6 | Identical artwork across formats is one asset | **Executed.** Asserted in tests and by the gate: one asset, from `flac-picture` and `id3-apic` |
| A7 | `low_bitrate` returns no FLAC or ALAC file | **Executed.** Asserted in tests and by the gate |
| A8 | Composition metrics reconcile | **Executed.** `audio + not-analysed == total`, and the four-way breakdown partitions the not-analysed figure; both asserted by the gate |
| A9 | Populated 0.2.4 database migrates with stable IDs and history | **Executed on a real v0.2.4 stack.** Zero id drift, zero `first_seen_at` drift, installation identity preserved |
| A10 | Previously unsupported FLAC/M4A processed by the next incremental scan | **Executed.** 8 of 8 promoted, `promoted=8 unchanged=7` |
| A11 | Existing MP3 revisions not re-read | **Executed.** All 7 kept their revision row, `observed_at` and reader version `0.2.0` |
| A12 | Unchanged rescan idempotent | **Executed.** Second incremental scan: `promoted=0 unchanged=15`; no new revisions or assets |
| A13 | Fixture bytes unchanged; mount read-only | **Executed.** SHA-256 digests identical before and after; the gate verifies `ro` from the kernel's own mount flags |
| A14 | Lint, types, tests, migrations and a mixed-format smoke test on the exact image | **Executed locally.** CI is the gate of record for the published images |

### What the plan got wrong

- **W4 claimed promotion was "a natural consequence, not a special case".** Half right. Files with no
  revision are promoted without special handling, as predicted. But a revision that exists with an older
  reader version could not be replaced, because `unique_observation` forbids a second revision for the same
  bytes — so the first implementation re-read the file on every scan for ever without converging. That
  needed a deliberate refresh path and an ADR. The plan's own risk table listed "promotion silently skipped
  for ever" and this was its mirror image: promotion silently repeated for ever.
- **The plan did not anticipate that the smoke gate could pass against a stale scan run.** It did, on the
  first run of the new assertions, and hid the entire fixture set. Fixed in the gate.
- **The plan under-counted the promotion.** It assumed the four FLAC/M4A files worth naming; the fixture
  library has six non-MP3 supported files, and a malformed one counts as promoted because being promoted
  means being *read* — what reading it established is that it is malformed.

### Unverified

- **Performance at the owner's scale.** Every figure here comes from a 19-file library. The cost of parsing
  1,702 FLAC and M4A files and of an incremental scan over 50,140 files is unknown. K9.
- **DRM-protected and non-audio MP4 refusal against a real file.** Covered by a unit test of the
  codec-family mapping only. K10.
- **The owner's actual collection.** The extension counts in §3 are the owner's 1 December observation and
  are not acceptance-test expectations; the live collection will have moved. Differences should be
  explained, not assumed away.
