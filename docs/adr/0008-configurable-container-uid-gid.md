# 0008. Configurable container UID and GID

**Status:** Accepted
**Date:** 2026-12-01
**Deviates from specification:** No — implements `TECHNICAL_ARCHITECTURE.md` §3, which requires "non-root
UID/GID matching NAS ACLs".
**Origin:** Found during the release 0.1.0 NAS deployment. Fixed manually in commit `0e93dd5`; this record
captures the decision and the follow-up work that made it complete.

**Decision:** The backend services accept `PUID` and `PGID`, defaulting to the image's own built-in
`10001:10001` so a deployment that sets neither behaves exactly as before. They are applied to the shared
backend fragment so `migrate`, `api`, `analysis` and `metadata` stay consistent — a worker that could write
where the migration task could not would be a confusing failure — and deliberately not to `db`, whose image
manages its own user and data directory ownership, nor to `web`, which runs as nginx with a read-only root
filesystem and writes nothing but a tmpfs.

**Forced-by:** The image ran as a fixed unprivileged 10001:10001, chosen so NAS ACLs could be set against a
known value. That assumption did not survive contact with a real Synology DSM, where directories an operator
creates through File Station or over SSH are owned by their own account and the `users` group — on this NAS,
`1029:100`. The symptom was specific and misleading: PostgreSQL and the API came up fine because their
storage is owned inside their own image, but the workers could not write to the assets directory, so the
status page reported persistent application storage as failed while everything else was green. The same
problem appeared in CI and the release smoke gate, where the runner creates the assets directory as the
runner user.

**Rejected:**

- Require the operator to chown their directories to 10001:10001 — no code change, but it fights DSM rather
  than working with it, on a system whose own tooling will keep creating files as their user and whose ACLs
  may reassert themselves, and it is easy to get wrong in a way that produces a half-green status page
  rather than a clear failure.
- An entrypoint that adjusts ownership at startup — requires starting as root, contradicting the hardening
  in §3, and it would mutate the operator's directories on their behalf.

**Consequences:** An operator sets two variables to values they can read off their own NAS instead of
reshaping directory ownership to suit the container. Running as an arbitrary UID means that UID has no entry
in the image's `/etc/passwd`; Python, uvicorn and SQLAlchemy do not care, and nothing in the backend looks up
the running user by name — worth remembering before adding anything that does. Least privilege is unchanged:
still non-root, still all capabilities dropped, still a read-only root filesystem. The UID changes; the
privileges do not. The assets directory must be writable by `PUID:PGID`, which is now the single most likely
deployment mistake, so the README's troubleshooting section calls it out and the status page reports it
precisely — "Workers cannot write to persistent application storage" — rather than failing obscurely. CI and
the release smoke gate derive their assets directory ownership from the same default rather than holding a
second copy of the number.

**Verification:** Verified on the target hardware, which is the only verification that counts here: release
0.1.0 deployed on a Synology DS1621+ through Portainer with `PUID=1029` and `PGID=100`, every system status
indicator green, confirmed by the owner on 2026-12-01. The default path with the variables unset is exercised
by CI and the release smoke gate on every run, and `docker compose config` resolves the directive with and
without them set.

**Not verified:** behaviour when `PUID`/`PGID` name a user that exists in the image with different
privileges, and behaviour with supplementary groups. Neither is needed for the supported deployment.
