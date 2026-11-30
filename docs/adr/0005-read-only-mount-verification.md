# 0005. Verifying the read-only music mount without writing to it

**Status:** Accepted — extended by [ADR-0007](0007-library-access-mode-detection.md)
**Date:** 2026-11-30
**Deviates from specification:** No — resolves an open item. `PRD.md` §8.1 requires verifying that the music
mount "exists and is readable, is mounted read-only, and fixture bytes remain unchanged", without specifying
how, and `TECHNICAL_ARCHITECTURE.md` §13 lists "NAS filesystem semantics" as requiring an implementation spike.

> **Extended by [ADR-0007](0007-library-access-mode-detection.md) (2026-11-30).** The decision below —
> determine the mount's access by reading kernel mount flags, never by attempting a write — is unchanged and
> remains correct. What ADR-0007 changes is the *shape of the result*: this ADR framed read-only as a safety
> assertion to pass or fail, which encodes "the library is always read-only" as an invariant. The owner has
> since confirmed that a read/write deployment will be a supported option in a future release, so the outcome
> is modelled as a detected access mode (`read_only` / `read_write` / `unknown`) with the release-scoped
> policy applied separately. Release 0.1 still requires `read_only`.

## Context

Release 0.1 must prove the music library is mounted read-only, and the status page must report it as a genuine
runtime check rather than a hard-coded indicator.

The obvious implementation is to attempt a write and treat failure as proof. Applied to a real deployment that
is unacceptable, for two reasons:

1. **It writes to the owner's library.** Even creating and deleting a dot-file is a write attempt against
   20,000+ irreplaceable files, and the owner's instructions prohibit testing write permissions against the
   real collection.
2. **It is most dangerous exactly when it is most needed.** If the mount is misconfigured as writable — the
   failure the check exists to catch — the probe *succeeds*, and has written to the library. A safety check
   whose failure mode is causing the harm it screens for is the wrong design.

A check that reports "read-only" because a write failed also cannot distinguish a genuinely read-only mount
from a permissions problem, a full filesystem, or a path that does not exist.

## Options considered

### Option A — attempt a write, expect `EROFS`

Direct and tests the real behaviour. Rejected for production for the reasons above.

### Option B — read the kernel's mount flags

Linux exposes the mount options of every mount point in `/proc/self/mountinfo`, field 6. A bind mount created
with `:ro` carries `ro` there. This is the kernel's own record of how the mount was established — strong
evidence, obtained with a read.

It is Linux-specific, which is acceptable: the deployment target is Docker on Linux, and `PRD.md` §7 scopes
portability to "Linux Docker Compose, x86-64 baseline".

### Option C — compare file hashes before and after

Proves bytes did not change, but proves nothing about whether they *could*. Necessary but not sufficient.

## Decision

**Option B in production, Option A in testing, Option C in both.**

| Context | Check |
|---|---|
| Production status page | Mount exists, is readable, entry count, and the `ro` flag read from `/proc/self/mountinfo`. **No write is ever attempted against the music mount.** |
| Automated tests and the release smoke gate | Additionally assert a write attempt to the **synthetic fixture** mount fails with `EROFS`, and that fixture bytes are unchanged before and after a full stack run. |

The distinction is deliberate: the aggressive check runs only where the target is a disposable synthetic
fixture, and never against a real library.

If the mount flags cannot be read — an unexpected kernel or container configuration — the status is reported
as **unknown**, not as a pass. "Unknown" is a valid answer (`PRD.md` §4 invariant 5).

## Consequences

- The production read-only check never writes to the music library, in any configuration, including a
  misconfigured writable one.
- The check reports the kernel's own record of the mount, so it detects a mount established read-write even
  when no write is attempted.
- Linux-specific, consistent with the stated deployment target. A non-Linux host would report unknown rather
  than a false pass.
- `ro` in `mountinfo` describes the mount, not the underlying filesystem or its ACLs. A read-only mount over
  a writable share is still genuinely read-only *through this mount*, which is what the containers use and
  therefore what matters. Writable access by something else outside the container is a separate concern,
  addressed by the external-modification detection in release 0.2 and the executor threat model in 0.7.
- The EROFS assertion still exists, and runs on every CI run and release — against a fixture.

## Verification

Verified by execution on 2026-11-30, before the design was committed to.

A container was started with the same host directory bind-mounted twice, once `:ro` and once `:rw`, running as
a non-root user, and asked to report `/proc/self/mountinfo` for both and attempt a write to each:

```
/music       mountinfo_opts=ro,nosuid,nodev,relatime
/music-rw    mountinfo_opts=rw,nosuid,nodev,relatime
/music       write=BLOCKED errno=30 (Read-only file system)
/music-rw    write=ALLOWED
```

This confirms the two findings the design depends on: the `ro` flag is present and distinguishes a read-only
bind from a writable bind of the *same host directory*, and a write to the read-only mount fails with
`EROFS` (errno 30) as the test assertion expects.

**Verified on:** Docker Engine 29.8.1 on macOS (Docker Desktop, linux/aarch64 VM).
**Not yet verified on:** the Synology DS1621+ target, where the mount is a direct NAS bind rather than a
Docker Desktop virtualised one. This is part of release 0.1's NAS acceptance gate (work item W13). Should
`mountinfo` behave differently there, the status page will report unknown rather than a false pass, and this
ADR will be superseded.
