# 0007. Library access is a detected mode, not a fixed assumption

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** No — refines an open item. Extends
[ADR-0005](0005-read-only-mount-verification.md), whose decision stands.
**Owner direction:** 2026-11-30 — read-only must remain a *permanently supported* operational mode, but the
application must not be architected on the assumption that the library is always read-only.

**Decision:** Detection and policy are separate. Detection reports an observed fact as one of three modes —
`read_only` where the mount carries the kernel's `ro` flag, `read_write` where it is writable, and `unknown`
where the mode could not be determined, which is never treated as either a pass or a confirmed writable
mount. Policy is a separate release-scoped statement of which modes are acceptable, and in release 0.1 the
only acceptable mode is `read_only`.

**Forced-by:** [ADR-0005](0005-read-only-mount-verification.md) settled *how* to determine the mount's
access, and that stands. What it got wrong was the shape of the result: it framed the outcome as a safety
assertion, read-only passing and anything else failing, which quietly encodes "the library is always
read-only" as an invariant of the system. The owner has since clarified that a future release will offer an
opt-in read/write deployment for controlled execution, that read-only remains permanently supported, and
that the application should eventually detect and report effective library access and refuse execution when
write access is unavailable. Under that direction read-only is not an invariant to assert but one of several
legitimate states, with the *release* deciding which are acceptable.

**Rejected:**

- Keep a boolean and widen it later — conflates an observed fact with a policy judgement, so the status
  endpoint, the API schema and the frontend indicator would each encode "false means broken", and making
  writable deployments valid later means changing all of them plus the stored meaning of the field. This is
  precisely the assumption the owner asked not to introduce.
- Build the full execution-gating policy engine now — premature. 0.1 must not implement write access or
  execution, and a policy engine with no execution to gate is speculative abstraction.

**Consequences:** The status model carries an access mode rather than a boolean, so adding a legitimate
writable deployment later widens a policy constant and its message rather than the data model, the API schema
or the frontend. The detection code written for 0.1 **is** the capability the owner wants, not something to
be replaced — which is also why ADR-0005's choice becomes more valuable under this direction, since a
write-probe design would have had to be deleted once "the write succeeded" stopped distinguishing a
misconfiguration from a correct deployment. `unknown` is representable from the outset, where retrofitting a
third state into a boolean that has reached an API contract and a UI is substantially more disruptive.
Execution gating in 0.7 reads the detected mode and refuses to run when it is not `read_write`, with
somewhere to read from and nothing in 0.1 to unpick. Enumerated columns that this direction will extend —
the job pool and the job state — are stored as text with a `CHECK` constraint rather than native enums, so
adding an `execution` pool or the `pause_requested` and `paused` states is a one-line migration. The cost is
an enum and a policy constant instead of a boolean: a few lines, paid once.

**This record changes how library access is modelled and reported, and nothing else.** It does not grant
write access, implement execution, or relax any 0.1 safety requirement. All of these remain fully in force:
the library is mounted strictly read-only in 0.1; no container has write access to it; the read-only check
never writes to the music library in any configuration, including a misconfigured writable one; write-attempt
assertions run only against disposable synthetic fixtures; and the policy is a single constant plus the check
that consumes it — no policy engine, no configuration surface, no enable flag.

**Verification:** The detection mechanism was already verified under
[ADR-0005](0005-read-only-mount-verification.md): a container with the same host directory bind-mounted
twice reported `ro,nosuid,nodev,relatime` for the `:ro` mount and `rw,...` for the `:rw` mount, and a write
to the read-only mount failed with `errno 30 (EROFS)`. That experiment distinguishes `read_only` from
`read_write` on the same underlying directory, which is exactly what the tri-state model requires.

To be verified when the status probes were implemented in work item W5: that a `:ro` mount is reported as
`read_only` and a `:rw` mount of the same directory as `read_write`; that an unreadable or absent `mountinfo`
yields `unknown`, reported as neither a pass nor a writable mount; that under the 0.1 policy `read_only`
satisfies the check while `read_write` and `unknown` do not; and that no probe writes to the music mount in
any of those cases.
