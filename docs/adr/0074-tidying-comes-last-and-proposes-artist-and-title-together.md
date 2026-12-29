# 0074. Tidying comes last and proposes artist and title together

**Status:** Accepted — extended by [0078](0078-chosen-names-go-through-the-one-artist-and-title-rewrite.md)
**Date:** 2026-12-28
**Deviates from specification:** No. Refines [ADR-0039](0039-the-simulator-reads-only-observed-state.md) and
extends [ADR-0062](0062-accepting-a-match-fills-blanks-unless-told-to-replace.md)

**Decision:** Within a simulation, artist and title are tidied after everything else has been settled for the
track, starting from the typed value, then an accepted match's, then the file's own. The result is one proposal
for both fields. It takes the place of an accepted match's proposal for a field it changes, unless the owner has
already approved that one.

**Forced-by:** Two proposals for one field conflict, so tidying beside an accepted match would block both. A
guest moved out of the artist must not be approved without the title that receives it.

**Rejected:**

- Tidying the file's own values only: conflicts with every accepted match that brings a guest.
- Two linked proposals: rejecting either loses the guest or repeats it.
- Always replacing the match's proposal: ends approvals the owner has given.
- Tidying each time a value is accepted or typed: hides the change in another answer, and switching the
  convention off could not undo it.

**Consequences:** The simulator now reads one kind of approval, only to avoid ending it and never for its value.
Such a track is held until the approval is withdrawn or carried out. A typed or locked field is never tidied. A
blank that a copy is to fill waits too. Rejecting the proposal also turns down the match's spelling it carries.

**Verification:** Prototyped on 2026-12-28 in the real simulation: 19,500 tidying proposals beside 19,998
duplicate ones added about 10 s to a run of 11 s; a second run created none and no approval ended. **Not
verified:** together with typed values and accepted matches.
