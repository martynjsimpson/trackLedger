# 0042. A batch is a frozen copy of what would be done, sealed by a manifest hash

**Status:** Accepted
**Date:** 2026-12-27
**Deviates from specification:** No — carries out `TECHNICAL_ARCHITECTURE.md` §8

**Decision:** Assembling a batch copies each operation into it: parameters, before and after values, paths,
source revisions and hashes, order, dependencies and the approval relied on. A hash over all of it is stored
with the batch, checked again at confirmation, and named by the request that confirms. No runtime role can
change a stored operation.

**Forced-by:** What the owner confirms has to be exactly what they reviewed, and what a later release carries
out, whatever happens to proposals and approvals in between.

**Rejected:**

- Storing only proposal ids — the worker's role can update proposals, so the batch would be only as fixed as
  they are.
- Reusing the bulk-decision preview — it covers one action type, expires, and records decisions, not work.
- A hash computed by the database — its text form of JSON is not a format we control, and a second definition
  of the hash would have to agree with the one the executor uses.
- Copying the evidence and reasons as well — not needed to carry an operation out, and they stay readable on
  the proposal.

**Consequences:** About 1.2 kB of storage per operation, so discarded drafts are deleted by the worker and
withdrawn batches are kept. The hash shows accidental or partial alteration; it does not protect against
someone with full database access, who could rewrite both. The format is versioned, because changing it would
make stored batches look damaged. Proposals named by a batch cannot be deleted.

**Verification:** Prototyped on 2026-12-27 on a disposable PostgreSQL 16 on development hardware, with 50,000
files, 100,000 proposals and separate API and worker roles. Freezing 58,461 operations took 6.9 s and 71 MB.
Altering one stored path changed the hash; withdrawing approvals and publishing a simulation that retired
every proposal did not. Both roles were refused an update to a stored operation. **Not verified:** the NAS.
