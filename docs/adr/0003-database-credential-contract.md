# 0003. Database credential contract

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** **Yes** — `TECHNICAL_ARCHITECTURE.md` §3.2 lists `DATABASE_URL` as a
required Portainer environment variable alongside `DB_PASSWORD`. Owner approved 2026-11-30.

**Decision:** The discrete `DB_NAME`, `DB_USER` and `DB_PASSWORD` variables are canonical and the backend
assembles the DSN itself, percent-encoding the password. `DATABASE_URL` remains supported as an explicit
override, and the database port is never published to the host.

**Forced-by:** §3.2 requires both `DB_PASSWORD` and `DATABASE_URL`, which puts the same password in two
Portainer variables that must be kept in step. Two failure modes follow, and both land on a NAS operator
editing a web form while something is already broken: rotating one variable and not the other produces an
authentication failure whose cause is invisible from either value alone, and a password containing
`@ / : ? # %` — exactly what a generator produces — silently corrupts a connection URL unless hand
percent-encoded, with the resulting error pointing at the wrong host or database rather than at the password.

**Rejected:**

- Follow §3.2 exactly, with `DATABASE_URL` primary — hands a known footgun to the person least equipped to
  debug it for no functional gain, since the host is always `db` and the port always 5432 in the supplied
  topology.
- Docker secrets — better practice, and §3 does prefer secret files where practical, but Portainer's Git
  stack deployment makes them awkward on a Synology NAS and §3.2 itself settles on environment variables.
  Deferred rather than rejected.

**Consequences:** The password exists in exactly one Portainer variable, so rotation is a single edit, and
special characters work without the operator knowing what percent-encoding is. An external PostgreSQL server
is still supported through the override, so no capability from §3.2 is lost. `.env.example`, the README
environment reference and the §3.2 contract now differ; if the architecture document is revised, §3.2 should
be updated to match. Where the override wins, the operator owns the encoding, which `.env.example` states.

**Verification:** Not verified when recorded — the backend configuration module arrived in work item W2, and
this record fixed the contract ahead of it. The behaviour required of W2, and the tests that had to exist
before it could be called done: a DSN assembled from discrete variables connects; a password containing
`@ / : ? # %` connects, proving the encoding; an explicitly set `DATABASE_URL` takes precedence; a missing
`DB_PASSWORD` fails fast with an actionable message rather than a connection timeout; and the assembled
DSN's password is redacted from logs and from exception text.
