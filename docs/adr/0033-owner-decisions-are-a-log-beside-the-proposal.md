# 0033. An owner's decision on a proposal is a log beside it, not a status on it

**Status:** Accepted — extended by [0038](0038-invalid-approvals-are-found-when-read.md)
**Date:** 2026-12-27
**Deviates from specification:** No — carries out `TECHNICAL_ARCHITECTURE.md` §8's lifecycle with two stored
facts instead of one; PLAN-03 and PLAN-04

**Decision:** `action.status` keeps saying only whether a proposal is current, and belongs to the simulator.
Approval and rejection are rows in a separate decision log with at most one active per proposal; whether a
proposal is undecided, approved or rejected is read from that log. An approval ends when its proposal stops
being current, and a rejection does not.

**Forced-by:** Two writers with different rights move a proposal. The worker decides whether it is still
proposed, and the owner decides whether they want it. Revocation has to be recorded rather than deleted, which
a single status column cannot do.

**Rejected:**

- `approved` and `rejected` as further values of `action.status` — the API would need update rights on
  `action`, whose content must not change, and every publish would have to work out which owner states it may
  overwrite.
- A status column plus a history table — two records of one fact, which have to be kept in agreement.
- Ending rejections along with approvals — asks again about exactly the facts already refused, against DUP-04.
- Carrying a decision over to the proposal that supersedes it — approves parameters nobody has seen.

**Consequences:** The API role can record decisions and still cannot alter a proposal. A rerun over unchanged
evidence keeps every decision, because the proposal is the same row. A superseded or withdrawn proposal loses
its approval, and if its exact inputs return it comes back undecided; a rejected one comes back rejected. New
evidence gives a new, undecided proposal even where the owner rejected its predecessor. **Changing the
evaluator version now ends every approval in the library**, so from 0.4.1 it has to be stated in the release
notes and avoided for cosmetic changes. Every list joins the log.

**Verification:** Measured on 2026-12-27 on a disposable PostgreSQL 16 on development hardware, with the real
migrations to 0009, a prototype log and 100,500 synthetic proposals: a filtered page of an approved list took
0.18 s, a page 60,000 rows deep 0.15 s, its count 0.05 s, and ending 23,334 approvals 0.16 s. **Not
verified:** the same on the NAS, or the finished schema.
