# 0006. Synchronous database access throughout

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** No — resolves an open item. `TECHNICAL_ARCHITECTURE.md` §1 specifies
"FastAPI, SQLAlchemy 2 and Alembic" without stating whether database access is synchronous or asynchronous.

**Decision:** Synchronous SQLAlchemy 2 throughout — API, workers, migrations and tests — with FastAPI
endpoints declared `def` so they run in the threadpool.

**Forced-by:** FastAPI is conventionally paired with async SQLAlchemy, and the choice has to be made once and
early because it is pervasive: it fixes the session type, the engine, the Alembic environment, how the
workers are written and how every test acquires a transaction. TrackLedger's workload is not the one async is
for. It is single-owner, so API concurrency is one person clicking rather than thousands of connections; the
hard work happens in workers as short transactions inside long-running loops; the correctness of those
transactions is a data-integrity requirement rather than a performance concern, since §5 requires a matching
lease token so stale workers cannot commit results; and the later releases are CPU-bound, not IO-bound.
Against that, async's costs are concrete: `await` at every boundary makes it easy to hold a transaction open
across a suspension point, which §5 explicitly forbids, and one blocking call left in an async path stalls
the whole event loop in a codebase that will contain plenty of genuinely blocking work.

**Rejected:**

- Async SQLAlchemy with async endpoints — the throughput is not needed and the costs are paid everywhere;
  the workers would still need synchronous or thread-offloaded execution for CPU-bound analysis, so the
  project would maintain both models anyway.
- Async API with synchronous workers — two database layers, two session patterns and two sets of test
  fixtures for one schema; permanent complexity buying nothing a single-owner API needs.

**Consequences:** One session model, one set of test fixtures, one way to open a transaction, and
transaction scope that is lexical — which materially reduces the risk of holding a lock across slow work, the
thing §5 and §9 care most about. Blocking calls in request handlers become safe by construction rather than
safe by review. API concurrency is bounded by FastAPI's threadpool, which is acceptable and in fact aligned
with the architecture's instruction to bound concurrency on NAS hardware; if it ever binds, it is tunable.
Connections are held per worker thread rather than multiplexed, so the pool must be sized to the threadpool
rather than left at a default. Server-sent events, listed as optional in §10, would need an async endpoint
over a synchronous source; progress is specified as polling first, and a single async endpoint can coexist
with a synchronous data layer if it is ever added. Should a genuinely IO-bound hot path appear — concurrent
provider lookups in 0.5 is the plausible candidate — the answer is bounded worker concurrency and a shared
throttle, which §7 already requires for rate limits. That is a worker concurrency question, not a reason to
make the database layer async.

**Verification:** No behavioural claim to verify when recorded — this fixed a direction before the
persistence layer existed. The dependency set it implies was installed and imported successfully on Python
3.13.1, `sqlalchemy 2.1.9` and `psycopg 3.3.9` without the `asyncio` extra, as recorded in
[ADR-0001](0001-toolchain-and-runtime-versions.md).

What work items W3 and W4 had to verify, and which this decision exists to make tractable: that concurrent
workers never double-claim a job under real contention; that a completion presented with a stale lease token
is rejected; that a killed worker's job is retried after lease expiry and completes; and that no transaction
is held open across a job's work phase. Had those proved awkward under the synchronous model, this record
was to be revisited rather than worked around.
