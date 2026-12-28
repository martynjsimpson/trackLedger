# 0037. Projected state is computed from proposals when it is read, and never stored

**Status:** Accepted
**Date:** 2026-12-27
**Deviates from specification:** No — carries out `TECHNICAL_ARCHITECTURE.md` §8; PLAN-01 and PLAN-06

**Decision:** The approved and all-proposed states are read models: the observed catalogue with the proposals
that apply laid over it, worked out by each query that asks. A proposal applies when it is current, still
valid, contradicts nothing undecided or approved, and is approved (approved state) or not rejected
(all-proposed state).

**Forced-by:** PLAN-06 requires a revoked or stale approval to stop counting at once, everywhere, without
touching what was observed. Something also has to say what an unresolved conflict looks like in a state that
is supposed to hold one value per field.

**Rejected:**

- Projected columns on the catalogue tables — writes proposals over observations.
- A stored, rebuildable projection table — every scan, analysis, decision and rule change would have to
  refresh it, and a missed refresh is exactly the stale projection PLAN-06 forbids.
- A cache in the API process — the same missed-refresh problem, and several processes would disagree.
- Letting one side of a conflict win in the all-proposed state — counts incompatible outcomes as achieved.
- Leaving an approved removal out until everything to be taken from that copy is decided — approving removals
  first is an ordinary order of work, and those files would go back into enrichment.

**Consequences:** The approved state is always contained in the all-proposed one. Conflicting proposals change
neither, and every view reports how many were left out and why. An approved removal that still waits on
another decision does apply and is flagged, so **the approved state is not a list of what may be executed**:
batch assembly must check dependencies for itself. A projected catalogue page costs more than an observed one
and does not use the tag indexes. If that proves too slow on the NAS, a rebuildable table is the next step.

**Verification:** Prototyped on 2026-12-27 on a disposable PostgreSQL 16 on development hardware, with the real
migrations, 50,000 files, about 102,000 synthetic proposals and 70,000 approvals, and no table statistics: a
projected page with its total took 1.7 s, after 0.9 s to find the conflicts. **Not verified:** the finished
implementation, or any of it on the NAS.
