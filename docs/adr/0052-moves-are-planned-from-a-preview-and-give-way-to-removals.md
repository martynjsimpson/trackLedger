# 0052. Moves are planned from a stored preview, not by the simulation, and give way to removals

**Status:** Accepted — extended by [0093](0093-what-is-in-a-moves-way-is-worked-out-when-read.md),
[0094](0094-a-planned-move-is-identified-by-its-file-and-its-two-paths.md),
[0095](0095-moves-are-counted-and-listed-apart.md)
**Date:** 2026-12-27
**Deviates from specification:** No — carries out EXEC-01's bulk planning; refines
[0039](0039-the-simulator-reads-only-observed-state.md)

**Decision:** The owner plans moves from a stored path preview, which creates one proposal per file. The
simulation neither creates nor retires them. A move names the tag approvals its path was worked out from and
stops counting when they change. A move never contradicts a removal: while a file may still be removed its move
is simply not valid. In a batch, moves come after removals.

**Forced-by:** A path rests on approved tags, and the simulator reads only observed ones. Approvals already given
must not be disturbed by planning moves.

**Rejected:**

- Moves proposed by the simulation — reading approved tags would change proposal identities and end approvals.
- Approving a template as a whole — the owner would approve paths nobody had listed, and the batch, which
  records an approval per operation, could not hold them.
- One approval over a stored list of moves — a second kind of approval beside the existing one, needing its own
  batch, revocation and history rules.
- Treating a move and a removal of one file as a contradiction — planning would block removals until each move
  was rejected.
- Moves before removals, as the batch order now reserves — a retained copy often belongs exactly where the
  copy being removed still is.

**Consequences:** Every place that treats all proposals as the simulation's must leave moves out: publishing a
run, ended approvals, conflicts, "simulate again". A move waits for whatever empties its destination, and unlike
a tag transfer it is not released when that is rejected. Files that would swap places are a clash. Saving a
different template makes planned moves invalid, and planning again keeps the approval of any whose path did not
change.

**Verification:** On 2026-12-27, with 50,001 moves added beside 100,000 real proposals and today's code: a
simulation retired all of them, and 33,334 contradicted a removal. Finding moves whose tag approvals had changed,
or whose file may be removed, took 0.3 s and found exactly the ten that were altered. On 2026-12-30 a prototype
planned 45,000 moves in 14 to 16 s, a simulation left all of them and their approvals alone, and a batch put
each after the removal or move that cleared its place. **Not verified:** the finished implementation.
