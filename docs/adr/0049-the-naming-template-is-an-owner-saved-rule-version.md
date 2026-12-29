# 0049. The naming template is a rule-set version the owner saves, and saving it changes no approval

**Status:** Accepted — extended by [0075](0075-the-credit-convention-is-its-own-rule-set-on-by-default.md)
**Date:** 2026-12-27
**Deviates from specification:** No — extends [0030](0030-rule-sets-are-append-only-versions.md)

**Decision:** A folder and filename template is a version of the existing path-naming rule set, appended by the
owner's own request. The API role may insert rule-set versions and still cannot change or delete one. No tag,
artwork or removal proposal is produced under the path-naming rules, so a new version invalidates none of them,
and it is not a reason to simulate again.

**Forced-by:** 0030 let only the migration task append versions, and left the owner-facing editor for later.
Approvals made in 0.4.1 to 0.4.4 have to survive both the upgrade and any later change of template.

**Rejected:**

- A separate template table — the path-naming rule set would stay at "preserve" for ever while the real rule
  lived elsewhere.
- A deployment variable — the owner has to try a template and see the result, not redeploy.
- A worker job to append the version — latency and a failure mode for one insert, protecting nothing: the
  API already records the approvals themselves.
- Row-level security limiting the API to this one kind — a pattern used nowhere else, against a role that can
  already approve anything.

**Consequences:** Only the application code stops the API appending another kind; the database cannot. Built-in
presets are stored as their full pattern, so a release that changes a preset does not change a saved template.
The rules name the version of the rendering code; changing how a pattern renders needs a new one. Release 0.4.4
and earlier cannot read a template version, so after going back to one of them simulations fail until the
database is restored too.

**Verification:** On 2026-12-27 against a disposable PostgreSQL 16 with 50,000 tracks and 46,658 approvals: a
role with only select and insert appended a template version and was refused an update; validity results were
the same before and after; the 0.4.4 loader refused the new version. **Not verified:** the finished route.
