# 0043. A batch that no longer matches is reported, never altered, and cannot be confirmed

**Status:** Accepted
**Date:** 2026-12-27
**Deviates from specification:** No — PLAN-04 and PLAN-09

**Decision:** Whether each frozen operation still holds is worked out from current facts when read. One that
does not, for any reason, stops the whole batch being confirmed; the owner discards it and assembles another.
Approvals can still be withdrawn at any time, including from a confirmed batch, which is then shown as no
longer matching. New approvals are counted beside the batch and block nothing.

**Forced-by:** Decisions, scans, analyses, rule changes and simulations all carry on while a batch is under
review, and a frozen batch may neither follow them nor hide them.

**Rejected:**

- Confirming the rest and skipping what changed, as bulk decisions do — a batch is confirmed as one manifest
  with dependencies between its operations, so skipping some makes a plan nobody reviewed.
- Refusing to withdraw an approval once its batch is confirmed — PLAN-04 allows it until execution, and a
  simulation can end the same approval regardless.
- Removing the operation when its approval is withdrawn — silently alters the batch.
- Reading the files at confirmation — makes planning depend on the mount, against PLAN-09; full source checks
  belong to execution.

**Consequences:** Approving something again after withdrawing it does not restore the batch, which relied on
the earlier approval. "Still matches" means as of the last scan, and has to say so. Losing access to the share
changes nothing by itself. **Execution must repeat this check, and hash the source, before every operation:** a
confirmed batch can fall out of date at any time afterwards.

**Verification:** Prototyped on 2026-12-27 as for [ADR-0042](0042-a-batch-is-a-frozen-copy-with-a-manifest-hash.md).
A withdrawn approval, one withdrawn and given again, a re-read source, a new competitor and a withdrawn
rejection were each reported, and confirmation was refused where tried. A new approval was counted and left
the batch matching. The check took 2.8 s for 58,461 operations. **Not verified:** the finished implementation, or the NAS.
