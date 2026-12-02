# 0019. One operation per library, through an explicit reservation

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — implements the brief's "prevent conflicting simultaneous runs or
handle them safely with explicit reservations" and `TECHNICAL_ARCHITECTURE.md` §5's "use advisory locks
or explicit reservations for scans and writes where appropriate".

## Context

Before 0.3 the only thing preventing two scans was a count in the API:

```sql
SELECT count(*) FROM scan_run WHERE status = 'running'
```

That has two problems. It is a check-then-act race — two requests can both read zero — and it says
nothing at all about analysis, which is the pairing that actually matters. A scan replacing revisions
underneath a running analysis is how evidence ends up attributed to bytes that are no longer there,
and nothing would look wrong afterwards.

## Options considered

### Option A — a PostgreSQL advisory lock

`pg_try_advisory_lock` on the library id. Correct and cheap, and invisible: nothing in the interface
can say *what* holds the library or since when, so an owner whose scan was killed by a container
restart sees only a refusal. It also needs a session held open for the job's duration.

### Option B — a reservation row, with the job lease as its fence

A row per active operation, with a partial unique index on "unreleased rows for this library". Two
workers racing to start both insert; one gets a unique violation and knows it lost. The database
decides, which is the only participant that can.

## Decision

**Option B.** `library_operation` carries the library, the kind (`scan` or `analysis`), the owning job,
a holder for diagnostics and a lease expiry. A partial unique index on `library_id WHERE released_at
IS NULL` makes at most one exist.

**The job's lease is the fence.** A reservation does not expire on its own — a worker that has been
killed cannot release its own row — so the row carries the owning job's lease expiry, and any later
attempt reclaims a row whose lease has passed or whose job has reached a terminal state. That reuses
the fencing the queue already provides rather than inventing a second, differently-wrong liveness
mechanism. The reservation's lease is renewed from the same checkpoint that renews the job's, so the
two cannot drift apart.

**A row with no job but a live lease is not stale.** That is an operation running outside the queue —
the engine driven directly, as tests and one-off maintenance do — and the lease is the only evidence of
liveness a jobless holder can offer. An earlier version treated every jobless row as stale, which meant
two direct runs could reclaim each other's reservation and work over one library at the same time.

**The API evaluates staleness; it does not repair it.** The API role may read every table and write
only the owner's own decisions and the job queue. `library_operation` is operational state a worker
owns, and an endpoint that could release it could release a live one. So the API reports a reservation
whose lease has expired or whose job has finished as *not blocking*, and the worker reclaims the row for
real when it next acquires. The owner gets an accurate answer and the API stays read-only on the table.

## Consequences

- Scans and analysis cannot run together, in either order. A scan now takes the same reservation.
- A reservation left behind by a killed container does not block the owner: the next acquisition
  reclaims it, and in the meantime the API correctly reports the library as free.
- The reservation is inspectable. `GET /analysis/status` reports what holds the library and since
  when, so "a scan is already running" can name what to wait for or cancel.
- Reclaiming happens on acquisition rather than on a timer. A stale reservation only matters when
  somebody wants the library, and at that moment the cost of checking is one statement.
- An operation whose reservation is reclaimed under it **stops**, rather than continuing over a
  library something else may be changing.

## Verification

Measured on 2026-12-02, in `backend/tests/test_analysis_integration.py` and
`test_duplicates_api.py`:

- Two acquisitions on one library: the second raises, with the holder named.
- An analysis started while a scan holds the library refuses, naming the scan.
- A reservation with neither a job nor a lease is reclaimed; one with a live lease and no job is
  **not**, and still blocks.
- A cancelled analysis releases its reservation, and the library is immediately analysable again.
- The API refuses to start an analysis while the library is held, and a test asserts the API did
  **not** write to `library_operation` while doing so — read-only, as the role requires.
