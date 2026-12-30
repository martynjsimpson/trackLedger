# 0040. Queries over every proposal turn off nested loops and JIT for their own transaction

**Status:** Accepted — extended by [0093](0093-what-is-in-a-moves-way-is-worked-out-when-read.md), which ends the exception for short lists
**Date:** 2026-12-27
**Deviates from specification:** No

**Decision:** A query that reads every proposal disables nested-loop joins and JIT compilation for its own
transaction. A query that looks up a few named proposals does not, provided it is given them as a list of ids: scoped
by a subquery, the same check ran past 30 s at 100,000 proposals.

**Forced-by:** Straight after a simulation or a bulk decision PostgreSQL has no statistics for the new rows,
assumes there is about one, and loops over all of them. That took over 40 s at 12,000 proposals.

**Rejected:**

- `ANALYZE` after publishing — only a table's owner may run it on PostgreSQL 16, and neither the API nor the
  worker is one; it is skipped with a warning rather than failing.
- Giving the worker ownership, or a privileged function to do it — widens a role to save a planner setting.
- Setting it for the whole server or role — slows the lookups for which a nested loop is right.
- Disabling nested loops alone — makes the estimated cost so large that JIT always starts, which doubled the
  time.

**Consequences:** The setting has to be made by hand in each new query over every proposal, and forgetting it
shows only on a large library just after a write. It does not prevent a loop the query itself demands, such as
expanding a JSON list and joining in one step; those have to be expanded first. Revisit on PostgreSQL 17,
which has a privilege for `ANALYZE`.

**Verification:** Run on 2026-12-27 on PostgreSQL 16 on development hardware, at about 102,000 proposals without
statistics. `ANALYZE` as a non-owner reported "permission denied … skipping it" and recorded nothing. A
projected catalogue page took 3.6 s with JIT and 1.7 s without. With fresh statistics and both settings left
at their defaults it still took 3.4 s. One prototype query took 88 s with nested loops disabled, because it
expanded and joined in one step, and 1.4 s once separated. The 40 s figure is the implementer's, from
0.4.1. **Not verified:** on the NAS.
