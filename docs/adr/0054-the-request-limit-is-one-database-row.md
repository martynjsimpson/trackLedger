# 0054. A provider's request limit is one database row, claimed only when a request is due

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No

**Decision:** Each provider has one row holding the earliest time of its next request, on the database's clock. A
worker may send only after moving that time forward in a short transaction that succeeds only if the time has
passed. A provider's Retry-After moves the same row.

**Forced-by:** MusicBrainz counts requests per address and refuses all of them when the limit is passed, so the
limit has to hold across every worker and every restart.

**Rejected:**

- A limiter in the worker process — a second worker doubles the rate and a restart forgets the last request.
- Running only one metadata worker — a deployment setting nothing enforces, broken for a moment by any
  overlapping redeployment.
- Reserving a future slot and sleeping until it — a worker delayed after waking sends beside the next one, and
  one that dies wastes its slot.
- Holding a lock while the request is made — keeps a transaction open across the network, which §5 forbids.

**Consequences:** Every request costs a write, which is negligible at this rate. More workers never make lookups
faster. The interval is set slightly over a second to cover the delay between claiming and sending, and a claim
that took too long is thrown away. Other programs behind the same internet address share MusicBrainz's limit and
are not counted.

**Verification:** Prototyped on 2026-12-28 on a disposable PostgreSQL 16 with eight processes competing for 30 s:
27 requests, the smallest gap 1.099 s and the largest 1.114 s. The finished
limiter is tested with three processes at the real interval. **Not verified:** real network delay.
