# 0055. Permission to contact a provider is stored in the database, and only the owner's request changes it

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No

**Decision:** Each provider is off until the owner turns it on in the application. The choice is a database row
that the API writes and the worker can only read, and it is checked in the same statement that claims the right
to send each request.

**Forced-by:** Lookups send track details from a private library to someone else's server. The owner has to be told
first, and turning it off has to stop the next request, not the next job.

**Rejected:**

- An environment variable — set before the explanation can be shown, and changing it needs a redeployment.
- Both a variable and a stored choice — two switches that can disagree, for one person who controls both.
- Checking once when a job starts — a lookup can run for hours after permission is withdrawn.
- Letting the worker write the row — a fault in the process that talks to the internet could then grant itself
  permission.

**Consequences:** Restoring an old database backup restores the choice made at that time. A request already sent
when the owner turns lookups off still completes. Turning a provider off keeps what was found. Each later provider
needs its own row and its own explanation.

**Verification:** The API writing only what it is granted, and the worker being refused writes to an owner's table,
is the existing mechanism that [ADR-0045](0045-only-an-owner-request-can-confirm-a-batch.md) relies on.
**Not verified:** this table's grants, and stopping in the middle of a run.
