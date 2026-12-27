# 0045. Only the owner's request can confirm a batch, and the database enforces it

**Status:** Accepted
**Date:** 2026-12-27
**Deviates from specification:** No — PLAN-05 and PLAN-09

**Decision:** Confirmation is one authenticated API request that records who and when. The worker's database
role cannot create, confirm or alter a batch, and the API's role cannot create one already confirmed. There is
no job kind, command or schedule for it. Confirming starts nothing; starting will be a separate request.

**Forced-by:** PLAN-05 limits unattended work to analysis. A rule kept only by convention is one new job
handler away from being broken.

**Rejected:**

- Convention and tests alone — a test cannot list the job kinds that do not exist yet; a refused write can.
- A database trigger checking the caller — hidden logic in a project that has none, doing what privileges do.
- Confirming through a queued job — puts the confirmation in the one process that runs unattended.

**Consequences:** The privileges have to be reapplied on every deployment, because new tables grant the worker
everything by default. A deployment running everything under the single owner role has only the convention. The
API process can still confirm if its code is wrong, so the route stays the only caller. The worker keeps
permission to delete batches, which it needs to clear discarded drafts. **A batch confirmed before 0.7 must not
start because 0.7 was installed, a mount became writable or execution was unlocked.**

**Verification:** Run on 2026-12-27 on a disposable PostgreSQL 16 with separate roles: the worker was refused
creating and confirming a batch and changing or deleting its operations; the API role was refused creating one
already confirmed, changing its hash and deleting it; and confirming without naming the owner failed a
constraint. The API role completed the normal assembly and confirmation, and the worker could delete a
discarded draft. **Not verified:** the finished grants.
