# 0112. A skipped stage is remembered with the library, and only the owner's request changes it

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — carries out the owner's decision for WORK-086

**Decision:** Whether a stage is skipped is stored in its own small table, one row for each library and stage, which the
API writes and the worker can only read. It has its own request, separate from reading the workspace. Skipping changes
the advice and nothing else: it turns no provider off, stops no job and changes no answer or proposal.

**Forced-by:** The choice has to survive a restart and be the same in another browser.
[0047](0047-the-next-step-is-advice-from-ordered-rules.md) kept no such state.

**Rejected:**

- The browser, as for display preferences ([0027](0027-client-side-user-preferences.md)): the owner decided against it.
- A column on the library: the API cannot write that table, whose values come from configuration
  ([0011](0011-library-provisioned-from-configuration.md)).
- The provider consent rows: skipping would then turn a provider off, and tempo and key has no provider.
- A rule-set version: every proposal is tied to those, so a skip could put proposals out of date.

**Consequences:** It needs a migration. Going back a version forgets what was skipped, and nothing else. A skipped stage
stays skipped if new files arrive, until the owner takes it back. Restoring an old backup restores the choices made then.

**Verification:** Run on 2026-12-30 on a disposable PostgreSQL 16 with separate roles: the API role could skip and take
back; it could not delete a row, and a stage that cannot be skipped was refused; the worker could read and could not
write. **Not verified:** the finished migration and grants.
