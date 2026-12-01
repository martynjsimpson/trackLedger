# 0011. The library is provisioned from configuration by the migration task

**Status:** Accepted
**Date:** 2026-12-01
**Deviates from specification:** No. `PRD.md` §8 requires configuration through environment variables and no
in-application secrets or setup wizard. This records where that leaves the `library` row.

## Context

Releases 0.2.0 and 0.2.1 shipped with no code path that created a `library` row.

The scanner needs one: it holds the root path, the reserved quarantine subtree and the exclusion list. The
API needs one: `GET /catalogue/overview` returns `library: null` without it and the frontend disables both
scan buttons. And there is no setup UI, because configuration comes from the environment — so a fresh
deployment had nothing to scan and no way to create what it needed. Overview said "no library configured,
see Settings"; Settings said "no library configured".

The reason it shipped twice is worth recording, because it is a class of mistake rather than a typo:

- Every development stack had a row inserted by hand with `psql` early on, so no later run ever started
  from an empty database.
- The release smoke gate checked for a library and **skipped** the catalogue section when it found none,
  reporting a yellow `SKIP` among green `PASS` lines. A gate whose absent precondition is a skip tests
  nothing on the one install that matters: the first.

So the fix has two halves, and the second is the more important: provision the row, and make its absence a
hard failure in the gate.

## Options considered

### Option A — a first-run setup screen in the web interface

Rejected. It contradicts PRD §8: configuration is environment-only, and Settings is deliberately read-only
because "an editable form would be a lie" when the next redeployment overwrites it. It would also need to be
reachable before any library exists, which means a second authenticated entry path into the application for
one row.

### Option B — create it lazily, on the first scan request

Rejected. It puts a write into the API's path, and the API role deliberately cannot write catalogue data.
It also fails silently in the direction that hurts: a misconfigured `TRACKLEDGER_MUSIC_DIR` would be
discovered at scan time rather than at deployment time.

### Option C — provision it in the migration task, from configuration

**Chosen.** `trackledger migrate` is the one container guaranteed to run exactly once per deployment, before
anything serves traffic, and the only one holding the owner role. It already creates the deployment marker
for the same reasons. The library row is written in the same transaction.

## Decision

`ensure_library()` runs inside `apply_migrations()`, after the schema reaches head and in the same
transaction as the deployment marker.

It is idempotent. On an existing library it reconciles the configured name, root path and exclusions, so a
changed variable takes effect on redeployment rather than being silently ignored — which is what "no setup
UI" has to mean if the environment is the source of truth.

Three variables feed it, all defaulted, so upgrading from 0.2.1 requires no new configuration:

| Variable | Default | Column |
|---|---|---|
| `TRACKLEDGER_LIBRARY_NAME` | `Music library` | `library.name` |
| `TRACKLEDGER_QUARANTINE_DIR` | `_quarantine` | `library.quarantine_path` |
| `TRACKLEDGER_SCAN_EXCLUSIONS` | *(empty)* | `library.exclusions` |

The root path is not among them: it is `TRACKLEDGER_MUSIC_DIR`, the container-internal mount point, which
Compose fixes at `/music`. The *host* path stays deployment configuration and is deliberately not stored.

### Changing the quarantine path

CAT-11 requires that changing it "retain exclusion of previous quarantine locations containing quarantined
files … do not silently re-ingest them". Reconciliation therefore does two things, both logged at `WARNING`:

1. Appends the old value to `library.previous_quarantine_paths`, which traversal already honours. Files
   quarantined under the old name stay excluded permanently.
2. Reclassifies any already-catalogued file under the **new** path as `quarantined`. Without this the next
   scan prunes that subtree, achieves complete coverage, finds those paths unvisited and marks them
   `missing` — which is a false statement about the library. They are present; they are reserved.

The `LIKE` prefix used for (2) is escaped. The default quarantine directory is `_quarantine`, and an
unescaped `_` is a single-character wildcard that would also match `Xquarantine/`.

## Consequences

- A fresh deployment is usable without manual SQL. This was the point.
- A changed library variable takes effect on redeployment, which is the only mechanism the operator has.
- Changing `TRACKLEDGER_QUARANTINE_DIR` is not free, and the documentation says so. The old path is retained
  forever, by design.
- `library.mount_identity` remains unpopulated: the migration task has no music mount, so it cannot stat the
  root. Nothing reads the column. Recorded as a known gap rather than guessed at.
- Multi-library support is not precluded. `ensure_library()` provisions the single library the environment
  describes; it does not assert that only one may exist.

## Verification

Executed, not assumed:

- Dev stack destroyed with its database volume and rebuilt from empty. `migrate` logged
  `library_provisioned`; the full smoke gate passed with no manual SQL.
- A second `migrate` run returned the same `library_id` and left exactly one row.
- `TRACKLEDGER_QUARANTINE_DIR` changed to a directory holding a catalogued file: the old path was retained,
  the file was reclassified as `quarantined`, and the following full scan reported `files_missing=0`.
- The escaping is covered by a test that places a decoy under `Xquarantine/` and asserts it is untouched.
