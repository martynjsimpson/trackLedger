# 0095. Moves are counted and listed apart from other proposals

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — refines
[0046](0046-a-workspace-count-is-the-total-of-the-list-it-opens.md)

**Decision:** Counts and lists of proposals leave moves out unless they ask for moves or name one file. Moves have
their own figure at each stage, opening their own list. A batch takes both, so its size is the two together.

**Forced-by:** One template can move every file, and the owner's other decisions would be lost among tens of
thousands of moves.

**Rejected:**

- One count for everything — the figure for work that needs thought would be almost entirely moves.
- A separate page and a separate approval for moves — a second copy of the list, the bulk preview and the
  history.
- Showing moves in every list with a filter to hide them — each page and figure would have to remember it.

**Consequences:** A list without a kind is no longer every proposal, so anything that must reach all of them has
to ask for moves as well. The before-and-after view of the library counts files and tags, not paths, so moves do
not appear in it. A new figure has to say whether it is about moves.

**Verification:** Prototyped on 2026-12-30 with 45,000 moves beside 44,000 other proposals: the plain list
totalled 44,000 and the list of moves 45,000, and a batch took all 89,000. **Not verified:** the finished pages.
