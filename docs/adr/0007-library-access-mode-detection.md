# 0007. Library access is a detected mode, not a fixed assumption

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** No — refines an open item. Extends
[ADR-0005](0005-read-only-mount-verification.md), whose decision stands.
**Owner direction:** 2026-11-30 — read-only must remain a *permanently supported* operational mode, but the
application must not be architected on the assumption that the library is always read-only.

## Context

[ADR-0005](0005-read-only-mount-verification.md) decided *how* to determine whether the music mount is
read-only: read the kernel's mount flags from ``/proc/self/mountinfo`` rather than attempting a write. That
decision is unchanged and remains correct.

What it got wrong was the **shape of the result**. It framed the outcome as a safety assertion — read-only is
a pass, anything else is a failure — which quietly encodes "the library is always read-only" as an invariant
of the system.

The owner has since clarified the intended direction:

- Release 0.1 must deploy read-only. That remains a mandatory acceptance criterion.
- A future release will offer an opt-in read/write deployment, for controlled execution of approved actions.
- **Read-only remains a permanently supported mode**, in which discovery, analysis, enrichment,
  reconciliation, planning and approval all work without granting write access.
- Eventually the application should *detect and report effective library access*, and refuse execution when
  write access is unavailable.

Under that direction, read-only is not an invariant to assert. It is one of several legitimate states, and the
*release* decides which are acceptable. Conflating the two would make the later work harder in exactly the way
the owner asked to avoid: a boolean `music_is_readonly` threaded through the status model, the API contract and
the frontend would have to be found and widened everywhere once read/write becomes valid.

Note that the decision in ADR-0005 becomes *more* valuable under this direction, not less. A write-probe
design would have had to be deleted once writable mounts became legitimate, because "the write succeeded"
would no longer distinguish a misconfiguration from a correct deployment. Reading the kernel's mount flags
reports the actual mode in every case, which is precisely the detection capability the owner wants eventually.

## Options considered

### Option A — keep a boolean, widen it later

`music_mount_is_read_only: bool`, with the status check failing when false. Simplest thing for 0.1.

Rejected: it conflates an observed fact with a policy judgement. Every consumer — the status endpoint, the
API schema, the frontend indicator — would encode "false means broken". Making writable deployments valid
later means changing all of them, plus the stored meaning of the field. This is the assumption the owner
asked not to introduce.

### Option B — tri-state detected mode, with policy applied separately

Detection answers a question of fact: what is the effective access mode? Policy answers a separate question:
is that mode acceptable for this deployment?

```
MusicAccessMode = read_only | read_write | unknown
```

`unknown` is a real outcome, not a failure — consistent with `PRD.md` §4 invariant 5, "Unknown is a valid
answer". An unreadable `mountinfo`, or a future non-Linux host, yields `unknown`, which must never be
reported as either a pass or a confirmed writable mount.

The release-scoped policy sits above it and is the only part that changes as the roadmap advances.

### Option C — build the full execution-gating policy engine now

Rejected as premature. 0.1 must not implement write access or execution, and a policy engine with no
execution to gate is speculative abstraction of the kind the assignment explicitly warns against.

## Decision

**Option B.** Separate detection from policy.

**Detection** reports an observed fact, by reading kernel mount flags (per ADR-0005, unchanged):

| Mode | Meaning |
|---|---|
| `read_only` | Mount carries the kernel's `ro` flag |
| `read_write` | Mount is writable — correct for a future execution deployment, wrong for 0.1 |
| `unknown` | Access mode could not be determined; never treated as either a pass or a confirmed writable mount |

**Policy** is a separate, release-scoped statement of which modes are acceptable. In release 0.1 the only
acceptable mode is `read_only`, and a deployment reporting `read_write` is reported as a configuration
problem — because 0.1 has no execution capability, so a writable mount grants risk with no benefit.

Scope limits for release 0.1, which this ADR does not relax:

- No write access is implemented. No code path mutates a music file.
- No execution worker exists.
- The policy is a single constant plus the check that consumes it. No policy engine, no configuration surface,
  no enable flag.
- Automated tests continue to assert that the production Compose stack grants no service write access to
  music, and that writes to the synthetic fixture mount fail with `EROFS`.

## Consequences

- The status model carries an access *mode* rather than a boolean, so adding a legitimate writable deployment
  later widens a policy constant and its message, not the data model, the API schema or the frontend.
- The detection code written for 0.1 **is** the "detect and report effective library access permissions"
  capability the owner wants, rather than something to be replaced.
- `unknown` is representable from the outset. Retrofitting a third state into a boolean after it has reached
  an API contract and a UI is substantially more disruptive than having it from the start.
- Execution gating in release 0.7 reads the detected mode and refuses to run when it is not `read_write`. That
  check has somewhere to read from, and nothing in 0.1 has to be unpicked to add it.
- The `job` table stores its pool as a text column with a `CHECK` constraint rather than a native PostgreSQL
  enum, so adding an `execution` pool is a one-line migration. Likewise the job state column, so the
  `pause_requested` and `paused` states that execution needs can be added without rewriting the type.
- Slightly more code in 0.1 than a boolean: an enum, and a policy constant with its message. The cost is a few
  lines, paid once.

## Consequences explicitly *not* accepted

This ADR changes how library access is *modelled and reported*. It does not grant write access, implement
execution, or relax any 0.1 safety requirement. In particular, all of these remain fully in force:

- The music library is mounted strictly read-only in release 0.1.
- No container in release 0.1 has write access to it.
- The read-only check never writes to the music library, in any configuration, including a misconfigured
  writable one ([ADR-0005](0005-read-only-mount-verification.md)).
- Write-attempt assertions run only against disposable synthetic fixtures, never a real library.

## Verification

The detection mechanism is already verified. A container with the same host directory bind-mounted twice
reported `ro,nosuid,nodev,relatime` for the `:ro` mount and `rw,...` for the `:rw` mount, and a write to the
read-only mount failed with `errno 30 (EROFS)` — see
[ADR-0005](0005-read-only-mount-verification.md)'s Verification section. That experiment distinguishes
`read_only` from `read_write` on the same underlying directory, which is exactly what this tri-state model
requires.

To be verified when the status probes are implemented in work item W5:

- A `:ro` mount is reported as `read_only`; a `:rw` mount of the same directory as `read_write`.
- An unreadable or absent `mountinfo` yields `unknown`, and `unknown` is reported as neither a pass nor a
  writable mount.
- Under the release 0.1 policy, `read_only` satisfies the check and both `read_write` and `unknown` do not.
- No probe writes to the music mount in any of those cases.
