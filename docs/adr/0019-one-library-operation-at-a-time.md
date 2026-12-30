# 0019. One operation per library, through an explicit reservation

**Status:** Accepted — extended by [0032](0032-a-simulation-reserves-the-library-and-publishes-whole.md), limited by [0105](0105-measuring-holds-no-reservation-and-gives-way-to-other-work.md)
**Date:** 2026-12-02
**Deviates from specification:** No — implements the brief's "prevent conflicting simultaneous runs or handle
them safely with explicit reservations" and `TECHNICAL_ARCHITECTURE.md` §5's "use advisory locks or explicit
reservations for scans and writes where appropriate".

**Decision:** A reservation row per active operation, carrying the library, the kind, the owning job, a holder
for diagnostics and a lease expiry, under a partial unique index on unreleased rows for the library so at
most one can exist. The owning job's lease is the fence: a later attempt reclaims a row whose lease has passed
or whose job has reached a terminal state.

**Forced-by:** Before 0.3 the only thing preventing two scans was a count of running scan rows in the API.
That has two problems. It is a check-then-act race, so two requests can both read zero. And it says nothing
at all about analysis, which is the pairing that actually matters: a scan replacing revisions underneath a
running analysis is how evidence ends up attributed to bytes that are no longer there, and nothing would look
wrong afterwards.

**Rejected:**

- A PostgreSQL advisory lock on the library id — correct and cheap, and invisible: nothing in the interface
  could say what holds the library or since when, so an owner whose scan was killed by a container restart
  sees only a refusal. It also needs a session held open for the job's duration.

**Consequences:** Two workers racing to start both insert, one takes a unique violation and knows it lost —
the database decides, which is the only participant that can. Scans and analysis cannot run together in
either order, since a scan now takes the same reservation. A reservation left behind by a killed container
does not block the owner, because the next acquisition reclaims it and in the meantime the API correctly
reports the library as free. Reclaiming happens on acquisition rather than on a timer: a stale reservation
only matters when somebody wants the library, and at that moment the cost of checking is one statement. An
operation whose reservation is reclaimed under it stops, rather than continuing over a library something else
may be changing. The reservation is inspectable, and the status endpoint reports what holds the library and
since when, so "a scan is already running" can name what to wait for or cancel.

Using the job's lease rather than a lease of its own reuses the fencing the queue already provides instead of
inventing a second, differently-wrong liveness mechanism, and the reservation's lease is renewed from the
same checkpoint that renews the job's, so the two cannot drift apart. Two refinements came out of getting
this wrong first:

- **A row with no job but a live lease is not stale.** That is an operation running outside the queue — the
  engine driven directly, as tests and one-off maintenance do — and the lease is the only evidence of
  liveness a jobless holder can offer. An earlier version treated every jobless row as stale, which let two
  direct runs reclaim each other's reservation and work over one library at the same time.
- **The API evaluates staleness and does not repair it.** The API role may read every table and write only
  the owner's decisions and the job queue; a reservation is operational state a worker owns, and an endpoint
  that could release it could release a live one. So the API reports an expired or finished reservation as
  not blocking, and the worker reclaims the row for real when it next acquires. The owner gets an accurate
  answer and the API stays read-only on the table.

**Verification:** Measured on 2026-12-02 in `backend/tests/test_analysis_integration.py` and
`test_duplicates_api.py`. Two acquisitions on one library: the second raises, with the holder named. An
analysis started while a scan holds the library refuses, naming the scan. A reservation with neither a job
nor a lease is reclaimed, and one with a live lease and no job is not, and still blocks. A cancelled analysis
releases its reservation and the library is immediately analysable again. The API refuses to start an
analysis while the library is held, and a test asserts the API did **not** write to the reservation table
while doing so — read-only, as the role requires.
