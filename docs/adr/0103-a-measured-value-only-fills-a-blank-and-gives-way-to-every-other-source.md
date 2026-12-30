# 0103. A measured value only fills a blank, and gives way to every other source

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — AUD-01. Extends
[ADR-0060](0060-an-answer-makes-its-own-proposal-and-disturbs-no-other.md) and
[ADR-0061](0061-a-typed-value-or-a-lock-settles-a-field.md)

**Decision:** The next simulation proposes a measured tempo or key only when the file's tag is blank and nothing else
answers for it: no typed value, no lock, no copy's or match's value, no decline. A measurement that differs from an
existing tag is never called a problem. The proposal's identity rests on the file, the value and its level, and on
nothing else.

**Forced-by:** The owner's tempos and keys may have been set by hand for DJ use, and a measured key is wrong about half
the time. Adding proposals must not end approvals already given.

**Rejected:**

- Proposing a replacement when a measurement disagrees: it would question thousands of values on weaker evidence.
- Treating a measurement as an answer from the owner: nobody gave it.
- Putting measurements in the evidence for a set of copies, or raising the evaluator version: either ends approvals
  that have nothing to do with tempo or key.
- Putting the method's version in the identity: every approval would end when a method changed but the value did not.

**Consequences:** Measuring alone changes no proposal; the owner simulates. A new method that gives another value or
level replaces the proposal and ends its approval. Rejecting a measured value refuses it for the file as it is now;
locking the field refuses it for good. Fifty thousand tracks can add a hundred thousand proposals.

**Verification:** On 2026-12-30, on 50,000 generated files, adding 59,400 measured proposals left all 10,400 earlier
ones current and ended no approval, and a second simulation reused every one. A typed value took precedence.
**Not verified:** a decline, or a copy's value, together with a measured one in the finished code.
