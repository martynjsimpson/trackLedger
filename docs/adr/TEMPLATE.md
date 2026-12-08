# NNNN. The decision, stated as a statement

**Status:** Proposed | Accepted | Extended by [NNNN](NNNN-....md) | Superseded by [NNNN](NNNN-....md) | Rejected
**Date:** YYYY-MM-DD
**Deviates from specification:** No | Yes — `PRD.md` §N / `TECHNICAL_ARCHITECTURE.md` §N (owner approved YYYY-MM-DD)

**Decision:** One line. What was decided, as a statement that stands alone. This is the line the
index quotes, and the line that lets a later session decide in three lines whether to read the rest.

**Forced-by:** The constraint, the conflict, or the open question in the specifications that made a
decision necessary. One or two sentences. Without this the record cannot be explained, only recited —
and explaining it on demand is the only thing it is for.

**Rejected:**

- Option — the consequence that disqualified it.
- Option — the consequence that disqualified it.

One line each. This is a re-litigation guard, not a courtesy: its job is to stop a later session
proposing something already ruled out, and to answer "why not X?" without re-deriving it. An option
that needs a section to dismiss is the signal that this record is deciding more than one thing.

**Consequences:** What this makes harder, and what it commits the project to. Name the follow-up work
it creates and when that falls due, because nothing else will.

**Verification:** How the decision was validated, and what was actually observed. If it rests on
untested assumptions, say so explicitly and name what remains to be checked. This project does not
accept decisions justified by assumption; where a decision depends on how a tool actually behaves,
that behaviour must have been run and the observation recorded here.

---

Delete this rule block when you copy the template.

**One decision per record.** A record weighing three separable questions — where the data lives,
which pool runs the work, which library decodes it — is three records sharing a date. Splitting them
is what lets a later session cite the one it means, and what stops a revisit to one reopening the
other two.

**No implementation detail.** Schemas, function signatures, index definitions, algorithms, threshold
tables and per-release task lists are not decisions. They belong in the work item's acceptance
criteria, in `TECHNICAL_ARCHITECTURE.md`, or in the code. A record that specifies the implementation
goes stale the first time the implementation changes, and it goes stale *silently*, because nothing
re-reads a record whose decision still holds — so the next session is told something false by a
document it has every reason to trust. State the decision; let the code carry the shape.

**These fields and no others.** Content that fits none of them is content that belongs in another
file. That is the test, and it is the whole reason the field set is fixed.
