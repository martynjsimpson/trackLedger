# 0111. The clean-up is one ordered list of stages, and the next step is read from it

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — carries out PLAN-07, and supersedes
[0047](0047-the-next-step-is-advice-from-ordered-rules.md)

**Decision:** The order is: scan; remove duplicates; identify with MusicBrainz, then AcoustID; tidy albums, artists and
problems; covers, then tempo and key; name and folder; approve; confirm the batch. Each stage is done, has something
left, is working, is waiting for something named, or is skipped. The next step is the first stage that is not done or
skipped, and not waiting on something the owner cannot act on. While a scan, duplicate check or simulation runs, it is
to wait. Only MusicBrainz, AcoustID, covers, and tempo and key can be skipped. The list is a guide: no request reads
it, and following it starts nothing by itself.

**Forced-by:** 0047 left out the metadata, cover and naming work that now exists, and showed one step with no view of the
rest. The owner has decided the order and what may be skipped.

**Rejected:**

- Later stages locked until earlier ones are done: the gate PLAN-07 forbids.
- A second set of rules for the next step beside the list: the two could disagree.
- A score that ranks the steps: the reason would be a number, and PRD CAT-10 prefers plain measures.
- Waiting for a lookup or a measuring run whenever one is going: either can take hours, and other work can go on.
- Simulating again after every decision: the advice would flip between deciding and simulating.
- Every figure keeping its stage open: a suggested keeper, a track with no match or a different spelling may need
  nothing, and the list would never move on.

**Consequences:** Each figure must say whether it keeps its stage open. Stages that cannot be skipped can hold the advice
for a long time: an owner who means to leave some possible duplicates or tag problems alone is told about them until
they are settled, though everything else stays open. Tags are approved after moves are planned, so approving them can
put moves out of date; planning those again belongs to the approve stage, or the advice would jump back. The stage
where changes are carried out is added when it exists.

**Verification:** Prototyped on 2026-12-30 on PostgreSQL 16, development hardware also running other work, 50,000 files
and 100,000 proposals. The present page took 2.6 to 4.0 s. The added figures took 1.0 to 1.3 s together, and 0.3 to 0.6 s
more if read from the full match review. **Not verified:** the finished route, its order of rules, or the NAS. The
time must be measured before release.
