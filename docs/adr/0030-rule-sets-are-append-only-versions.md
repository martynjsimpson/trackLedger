# 0030. Rule sets are append-only versions that neither runtime role can write

**Status:** Accepted — extended by [0049](0049-the-naming-template-is-an-owner-saved-rule-version.md)
**Date:** 2026-12-27
**Deviates from specification:** No — stricter than `TECHNICAL_ARCHITECTURE.md` §4's "immutable once used"

**Decision:** Each kind of rule set is a sequence of immutable versions, the highest being current. The
migration task writes version 1 when a kind has none and afterwards appends only when the deployment
configuration a rule set carries has changed; the API and worker database roles can read the table but not
write it.

**Forced-by:** A proposal records the version it was produced under, which is worth nothing if that version's
content can be edited. Separately, two keeper-ranking settings already exist as environment variables that
analysis reads, so persisting them as policy creates a second copy that could disagree with the first.

**Rejected:**

- Immutable once used, editable until then — needs a check at every write for a distinction nobody benefits
  from; an unused version costs one row.
- Seeding in the Alembic migration — a migration cannot see configuration and runs once, which is the reason
  [ADR-0011](0011-library-provisioned-from-configuration.md) provisions the library elsewhere.
- Replacing the current version whenever a release ships new defaults — an upgrade would invalidate every
  approval, against PLAN-09.
- Ignoring the environment variables after seeding — the review page and the simulator would recommend
  different keepers for one group.
- Reusing `recording_policy` — it is one mutable row deciding which pairs count as equivalent, which is an
  input to planning rather than a planning rule.

**Consequences:** Changing a keeper variable and redeploying appends a version, and the next simulation
supersedes the affected proposals. Going back to earlier rules is a new version too, so its proposals get new
ids. Deployment configuration stays the authority for the fields it owns, so an owner-facing rule editor must
not offer those fields. That editor is not built here; adding one means granting the API insert on this table
and nothing else. A single-role deployment has no database enforcement, so the simulator also checks a
stored content hash before trusting a version. A new release that wants better defaults has to offer them.

**Verification:** On 2026-12-27 against a disposable PostgreSQL 16: a role given blanket write grants and then
revoked on this table was refused an update and could still read it, and repeating grant then revoke ended in
the same state, as `ensure_roles` requires. An ordinary foreign key from proposals to versions refused
deletion of a used version but **also refused deletion of the library**; a deferred one refuses the first and
permits the second, and Alembic reported no drift for it. **Not verified:** the provisioning step itself.
