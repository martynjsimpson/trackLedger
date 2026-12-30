# 0034. A bulk decision acts on a stored preview, and members that changed are skipped and reported

**Status:** Accepted — extended by [0106](0106-a-measured-value-to-check-is-approved-one-at-a-time.md)
**Date:** 2026-12-27
**Deviates from specification:** No — implements PLAN-03 and PLAN-08

**Decision:** A preview stores the exact proposals it matched, for one action type and named evidence classes.
Confirming it applies to those rows only, after checking each again. A member that no longer qualifies is
skipped with its reason; the rest are applied in one transaction.

**Forced-by:** The count the owner confirms has to be the count acted on, while proposals, files and decisions
can all change between the two requests.

**Rejected:**

- Sending the filter again at confirmation — picks up whatever has started matching since, which PLAN-08
  forbids.
- Sending the ids from the browser — up to 100,000 of them, and it makes the client the record of what was
  shown.
- A selection hash — the stored rows cannot be changed by the client and the preview id names them, so a hash
  would prove nothing more. An execution batch is different and keeps its manifest hash.
- Refusing the whole action when any member changed — on a large library something usually has, so the owner
  would be sent round the loop repeatedly for one file.
- A queued job, as keeper batches use — adds a progress state to a set-based write that finishes in seconds.

**Consequences:** Applied plus skipped always equals the count confirmed. Items that start matching later are
never included. Previews expire, and unconfirmed ones must be pruned by the worker because the API role cannot
delete. Confirmed ones are kept, as the record of what was shown. Checking again covers file revisions, rule
versions and the owner's other decisions; it does **not** notice a further copy found by a later analysis
until the next simulation, which WORK-009 has to close.

**Verification:** Measured on 2026-12-27 as in [ADR-0033](0033-owner-decisions-are-a-log-beside-the-proposal.md):
previewing 70,000 removals took 2.5 s, checking them again 9.4 s and recording them 0.9 s. A proposal inserted
between preview and confirmation was not approved; a member whose file had moved to another revision, and one
decided separately, were skipped with those reasons. The recheck was an unoptimised statement. **Not
verified:** the NAS, where a selection that large may take long enough to need the queue after all.
