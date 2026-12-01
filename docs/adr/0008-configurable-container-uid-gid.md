# 0008. Configurable container UID and GID

**Status:** Accepted
**Date:** 2026-12-01
**Deviates from specification:** No — implements `TECHNICAL_ARCHITECTURE.md` §3, which requires "non-root
UID/GID matching NAS ACLs".
**Origin:** Found during the release 0.1.0 NAS deployment. Fixed manually in commit `0e93dd5`; this ADR
records the decision and the follow-up work that made it complete.

## Context

The backend image runs as a fixed unprivileged user, UID and GID 10001, chosen so NAS ACLs could be set
against a known value ([ADR-0001](0001-toolchain-and-runtime-versions.md) and the W7 Dockerfile).

That assumption did not survive contact with a real Synology DSM. On DSM, the directories an operator creates
through File Station or over SSH are owned by their own account and the `users` group — on this NAS,
`1029:100`. A container running as `10001:10001` cannot write to them. The symptom is specific and
misleading: PostgreSQL and the API come up fine, because their storage is owned by the postgres user inside
its own image, but the **workers cannot write to the assets directory**, so the status page reports
persistent application storage as failed while everything else is green.

Changing the directory ownership to `10001:10001` would work, but it is the wrong direction: it asks the
operator to reshape their NAS to suit the container, on a system where DSM's own tooling will keep creating
files as their user, and where Synology's ACLs may reassert themselves.

The same problem appeared in CI and in the release smoke gate, where the runner creates the assets directory
as the runner user.

## Options considered

### Option A — require the operator to chown their directories to 10001:10001

No code change. But it fights DSM rather than working with it, and it is easy to get wrong in a way that
produces a half-green status page rather than a clear failure.

### Option B — run the containers as the operator's own UID and GID

The convention used across the self-hosted NAS ecosystem (LinuxServer.io images and most Synology-targeted
stacks use `PUID`/`PGID` for exactly this). The operator supplies the values that match their existing
directory ownership, and nothing on the NAS has to change.

### Option C — an entrypoint that adjusts ownership at startup

Common in images that run as root and drop privileges. Rejected: it requires the container to start as root,
which contradicts the hardening in §3, and it would mutate the operator's directories on their behalf.

## Decision

**Option B.** The backend services accept `PUID` and `PGID`:

```yaml
user: "${PUID:-10001}:${PGID:-10001}"
```

- Default `10001:10001`, matching the image's built-in user, so a deployment that does not set them behaves
  exactly as before.
- Applied to the shared backend fragment, so `migrate`, `api`, `analysis` and `metadata` stay consistent with
  one another. A worker that could write where the migration task could not would be a confusing failure.
- **Not applied to `db`.** PostgreSQL's image manages its own user and its data directory ownership; forcing
  a different UID breaks its initialisation.
- **Not applied to `web`.** It runs as nginx (101) with a read-only root filesystem and writes nothing but a
  tmpfs, so it has no ownership requirement.

Verified on the owner's DS1621+ with `PUID=1029` and `PGID=100`.

## Consequences

- An operator sets two variables to values they can read off their own NAS, instead of reshaping directory
  ownership to suit the container.
- Running as an arbitrary UID means that UID has no entry in the image's `/etc/passwd`. Python, uvicorn and
  SQLAlchemy do not care; nothing in the backend looks up the running user by name. Worth remembering before
  adding anything that does.
- Least privilege is unchanged: still non-root, still all capabilities dropped, still a read-only root
  filesystem. The UID changes; the privileges do not.
- The assets directory must be writable by `PUID:PGID`. This is now the single most likely deployment
  mistake, so it is called out in the README's troubleshooting section, and the status page reports it
  precisely — "Workers cannot write to persistent application storage" — rather than failing obscurely.
- CI and the release smoke gate must create their assets directory with matching ownership. They derive it
  from the same default rather than hard-coding a second copy of the number.

## Verification

- **Verified on the target hardware**, which is the only verification that counts here: release 0.1.0
  deployed on a Synology DS1621+ through Portainer with `PUID=1029` and `PGID=100`, with every system status
  indicator green, confirmed by the owner on 2026-12-01.
- The default path (`10001:10001`, variables unset) is exercised by CI and by the release smoke gate on every
  run.
- `docker compose config` resolves the directive with and without the variables set.

**Not verified:** behaviour when `PUID`/`PGID` name a user that exists in the image with different
privileges, and behaviour with supplementary groups. Neither is needed for the supported deployment.
