# 0006. Synchronous database access throughout

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** No — resolves an open item. `TECHNICAL_ARCHITECTURE.md` §1 specifies
"FastAPI, SQLAlchemy 2 and Alembic" without stating whether database access is synchronous or asynchronous.

## Context

FastAPI is usually paired with async SQLAlchemy, and choosing it is the default assumption in most FastAPI
material. The decision has to be made once, early, because it is pervasive: it determines the session type,
the engine, the Alembic environment, how the workers are written, and how every test acquires a transaction.
Changing it later means rewriting all of that.

TrackLedger's actual workload is unusual for a web application, and the specifications describe it plainly:

- **Single owner, single library** (`PRD.md` §3). API concurrency is one person clicking, not thousands of
  connections.
- **The hard work happens in workers, not requests.** The durable queue claims jobs with
  `SELECT ... FOR UPDATE SKIP LOCKED`, holds leases, heartbeats, and checkpoints per item
  (`TECHNICAL_ARCHITECTURE.md` §5). These are short transactions in long-running loops.
- **Correctness of those transactions is a data-integrity requirement**, not a performance concern. §5 is
  explicit that completion must require a matching lease token so "stale workers cannot commit results", and
  §9 requires an exacting journal protocol around filesystem mutation in release 0.7.
- **Later releases are CPU-bound, not IO-bound.** Hashing, fingerprinting and audio analysis block; they gain
  nothing from an event loop and must run in worker processes with bounded concurrency.

Against that, async's costs are concrete. `await` at every boundary makes it easy to hold a transaction open
across a suspension point — which §5 explicitly forbids: "Never hold transaction locks during external
requests or audio analysis." A blocking call accidentally left in an async path stalls the whole event loop,
and this codebase will contain plenty of genuinely blocking work. Async test fixtures and async context
managers around transactions add friction to exactly the tests that most need to be easy to write.

## Options considered

### Option A — async SQLAlchemy with async FastAPI endpoints

The conventional pairing. Highest theoretical throughput for IO-bound request handling, and a natural fit if
server-sent events are added later (§10 lists SSE as optional).

The throughput is not needed: a single-owner application serving a handful of status and job requests is not
connection-bound. The costs are paid everywhere, in exchange for a benefit this workload does not collect.
Workers would still need synchronous or thread-offloaded execution for CPU-bound analysis, so the project
would end up maintaining both models.

### Option B — synchronous SQLAlchemy, synchronous FastAPI endpoints

FastAPI runs `def` endpoints in a threadpool, so blocking database calls do not stall the event loop. One
session model across API, workers, migrations and tests. Transaction boundaries are ordinary `with` blocks,
and it is much harder to accidentally suspend inside one.

The cost is a bounded threadpool rather than unbounded async concurrency. For this workload that bound is far
above the actual load, and it is a *useful* bound given the architecture's instruction to keep worker
concurrency explicitly limited on NAS hardware.

### Option C — async API, synchronous workers

Possible, but means two database layers, two session patterns and two sets of test fixtures for one schema.
The complexity is permanent and buys nothing the single-owner API needs.

## Decision

**Synchronous SQLAlchemy 2 throughout** — API, workers, migrations and tests — with FastAPI endpoints
declared `def` so they run in the threadpool.

Concretely: `sqlalchemy` without the `asyncio` extra, `psycopg` 3 in synchronous mode, a single
`sessionmaker`, and ordinary `with session.begin():` transaction blocks.

If a future release develops a genuinely IO-bound hot path — many concurrent provider lookups in release 0.5
is the plausible candidate — the answer is bounded worker concurrency and a shared throttle, which §7 already
requires for provider rate limits. That is a worker concurrency question, not a reason to make the database
layer async.

## Consequences

- One session model, one set of test fixtures, one way to open a transaction.
- Transaction scope is lexical, which materially reduces the risk of holding a lock across slow work — the
  thing §5 and §9 care most about.
- Blocking calls in request handlers are safe by construction, rather than safe by review.
- API concurrency is bounded by FastAPI's threadpool. Acceptable, and in fact aligned with the architecture's
  instruction to bound concurrency on NAS hardware. If it ever binds, it is tunable.
- Server-sent events (§10, optional) would need an async endpoint reading from a synchronous source. Job
  progress is specified as polling first, so this is not required, and a single async endpoint can coexist
  with a synchronous data layer if it is ever added.
- Database connections are held per worker thread rather than multiplexed, so the pool must be sized to the
  threadpool rather than left at a default. `TRACKLEDGER_DB_POOL_SIZE` exists for this and defaults to 5.

## Verification

No behavioural claim to verify at this point: the decision records a direction before the persistence layer
exists. The dependency set it implies was installed and imported successfully on Python 3.13.1 —
`sqlalchemy 2.1.9` and `psycopg 3.3.9` without the `asyncio` extra — as recorded in
[ADR-0001](0001-toolchain-and-runtime-versions.md).

What must be verified in work items W3 and W4, and which this decision exists to make tractable:

- Concurrent workers never double-claim a job (`FOR UPDATE SKIP LOCKED` under real contention).
- A completion presented with a stale lease token is rejected.
- A killed worker's job is retried after lease expiry and completes.
- No transaction is held open across a job's work phase.

If those prove awkward under the synchronous model, this ADR should be revisited rather than worked around.
