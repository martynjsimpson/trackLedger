# 0005. Verifying the read-only music mount without writing to it

**Status:** Accepted — extended by [ADR-0007](0007-library-access-mode-detection.md)
**Date:** 2026-11-30
**Deviates from specification:** No — resolves an open item. `PRD.md` §8.1 requires verifying that the music
mount "exists and is readable, is mounted read-only, and fixture bytes remain unchanged", without specifying
how, and `TECHNICAL_ARCHITECTURE.md` §13 lists "NAS filesystem semantics" as requiring an implementation spike.

> **Extended by [ADR-0007](0007-library-access-mode-detection.md) (2026-11-30).** The decision below —
> determine the mount's access by reading kernel mount flags, never by attempting a write — is unchanged and
> remains correct. What ADR-0007 changes is the *shape of the result*: this record framed read-only as a
> safety assertion to pass or fail, which encodes "the library is always read-only" as an invariant. The
> owner has since confirmed that a read/write deployment will be a supported option in a future release, so
> the outcome is modelled as a detected access mode with release-scoped policy applied separately. Release
> 0.1 still requires `read_only`.

**Decision:** Production determines the music mount's access by reading the kernel's `ro` flag from
`/proc/self/mountinfo` and never attempts a write against it. The write attempt that expects `EROFS` runs
only against the synthetic fixture mount, in tests and the release smoke gate, which also assert fixture
bytes are unchanged across a full stack run. Where the flags cannot be read the status is **unknown**, never
a pass.

**Forced-by:** Release 0.1 must prove the library is mounted read-only, and the status page must report a
genuine runtime check rather than a hard-coded indicator. The obvious implementation — attempt a write and
treat failure as proof — is unacceptable against a real deployment on two counts. It writes to the owner's
library, and even creating and deleting a dot-file is a write attempt against 20,000+ irreplaceable files
that the owner's instructions prohibit. Worse, it is most dangerous exactly when it is most needed: if the
mount is misconfigured as writable, which is the failure the check exists to catch, the probe *succeeds* and
has written to the library. A safety check whose failure mode is causing the harm it screens for is the wrong
design.

**Rejected:**

- Attempt a write and expect `EROFS`, in production — rejected for the reasons above; it also cannot
  distinguish a genuinely read-only mount from a permissions problem, a full filesystem, or a missing path.
- Compare file hashes before and after — proves bytes did not change but nothing about whether they *could*.
  Necessary but not sufficient, so it is retained alongside rather than instead.

**Consequences:** The production check never writes to the music library in any configuration, including a
misconfigured writable one, and it reports the kernel's own record of the mount, so it detects a mount
established read-write without attempting anything. It is Linux-specific, which is consistent with `PRD.md`
§7 scoping portability to "Linux Docker Compose, x86-64 baseline"; a non-Linux host reports unknown rather
than a false pass. `ro` describes the mount, not the underlying filesystem or its ACLs — a read-only mount
over a writable share is genuinely read-only *through this mount*, which is what the containers use and
therefore what matters, and writable access by something outside the container is a separate concern handled
by external-modification detection in 0.2 and the executor threat model in 0.7.

**Verification:** Verified by execution on 2026-11-30, before the design was committed to. A container was
started with the same host directory bind-mounted twice, once `:ro` and once `:rw`, running as a non-root
user, and asked to report `mountinfo` for both and attempt a write to each:

```
/music       mountinfo_opts=ro,nosuid,nodev,relatime
/music-rw    mountinfo_opts=rw,nosuid,nodev,relatime
/music       write=BLOCKED errno=30 (Read-only file system)
/music-rw    write=ALLOWED
```

That confirms both findings the design depends on: the `ro` flag distinguishes a read-only bind from a
writable bind of the *same host directory*, and a write to the read-only mount fails with `EROFS` as the test
assertion expects. Verified on Docker Engine 29.8.1 on macOS (Docker Desktop, linux/aarch64 VM).

**Not verified on** the Synology DS1621+ target, where the mount is a direct NAS bind rather than a Docker
Desktop virtualised one. That is part of release 0.1's NAS acceptance gate (work item W13). Should
`mountinfo` behave differently there, the status page reports unknown rather than a false pass, and this
record will be superseded.
