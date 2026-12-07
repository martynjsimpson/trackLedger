# 0011. The library is provisioned from configuration by the migration task

**Status:** Accepted
**Date:** 2026-12-01
**Deviates from specification:** No. `PRD.md` §8 requires configuration through environment variables and no
in-application secrets or setup wizard. This records where that leaves the `library` row.

**Decision:** `ensure_library()` runs inside `apply_migrations()`, after the schema reaches head and in the
same transaction as the deployment marker. It is idempotent, and on an existing library it reconciles the
configured name, root path and exclusions, so a changed variable takes effect on redeployment rather than
being silently ignored — which is what "no setup UI" has to mean if the environment is the source of truth.

**Forced-by:** Releases 0.2.0 and 0.2.1 shipped with no code path that created a `library` row. The scanner
needs one for the root path, the reserved quarantine subtree and the exclusions; the API needs one or the
overview returns a null library and the frontend disables both scan buttons; and there is no setup UI,
because configuration comes from the environment. So a fresh deployment had nothing to scan and no way to
create what it needed, with Overview pointing at Settings and Settings reporting nothing configured.

Why it shipped twice is the part worth keeping, because it is a class of mistake rather than a typo. Every
development stack had a row inserted by hand with `psql` early on, so no later run ever started from an
empty database. And the release smoke gate checked for a library and **skipped** the catalogue section when
it found none, reporting a yellow SKIP among green PASS lines — a gate whose absent precondition is a skip
tests nothing on the one install that matters, the first. The fix therefore had two halves, and the second
is the more important: provision the row, and make its absence a hard failure in the gate.

**Rejected:**

- A first-run setup screen — contradicts §8, since configuration is environment-only and Settings is
  deliberately read-only because an editable form would be a lie once the next redeployment overwrites it;
  it would also need to be reachable before any library exists, adding a second authenticated entry path for
  one row.
- Create it lazily on the first scan request — puts a write into the API's path, which the API role
  deliberately cannot do, and fails in the direction that hurts, discovering a misconfigured music directory
  at scan time rather than at deployment time.

**Consequences:** A fresh deployment is usable without manual SQL, which was the point, and a changed library
variable takes effect on redeployment, which is the only mechanism the operator has. The migration task is
the right home because it is the one container guaranteed to run exactly once per deployment, before anything
serves traffic, and the only one holding the owner role.

Changing the quarantine directory is not free, and the documentation says so. CAT-11 requires that a change
retain exclusion of previous quarantine locations and not silently re-ingest them, so reconciliation appends
the old value to the library's previous quarantine paths — permanently, by design — and reclassifies any
already-catalogued file under the **new** path as quarantined. Without that second step the next scan prunes
the subtree, achieves complete coverage, finds those paths unvisited and marks them missing, which is a false
statement about the library: they are present, and reserved. The prefix match used for the reclassification
is escaped, because the default quarantine directory is `_quarantine` and an unescaped `_` is a
single-character wildcard that would also match `Xquarantine/`.

The library's mount identity remains unpopulated: the migration task has no music mount, so it cannot stat
the root. Nothing reads it, and this is recorded as a known gap rather than guessed at. Multi-library support
is not precluded — `ensure_library()` provisions the single library the environment describes and does not
assert that only one may exist.

**Verification:** Executed, not assumed. The dev stack was destroyed with its database volume and rebuilt
from empty; `migrate` logged `library_provisioned` and the full smoke gate passed with no manual SQL. A
second `migrate` run returned the same library id and left exactly one row. With the quarantine directory
changed to one holding a catalogued file, the old path was retained, the file was reclassified as
quarantined, and the following full scan reported no missing files. The prefix escaping is covered by a test
that places a decoy under `Xquarantine/` and asserts it is untouched.
