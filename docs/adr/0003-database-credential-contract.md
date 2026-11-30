# 0003. Database credential contract

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** **Yes** — `TECHNICAL_ARCHITECTURE.md` §3.2 lists `DATABASE_URL` as a
required Portainer environment variable alongside `DB_PASSWORD`. Owner approved 2026-11-30.

## Context

The Portainer environment contract in §3.2 requires both:

| Variable | Purpose per §3.2 |
|---|---|
| `DB_PASSWORD` | Deployment-specific database password |
| `DATABASE_URL` | Internal connection URL using hostname `db` and appropriate credentials |

This puts the same password in two Portainer variables that must be kept in step. The architecture document
itself flags the consequence, instructing implementers to "document secure credential handling and
URL-encoding of database credentials" (§3.1).

Two concrete failure modes follow:

1. **Drift.** Rotating the password in one variable and not the other produces an authentication failure
   whose cause is not visible from either value alone.
2. **Encoding.** A password containing `@`, `/`, `:`, `?`, `#` or `%` — exactly what a password generator
   produces — silently corrupts a connection URL unless percent-encoded by hand. The resulting error points
   at the wrong host or database, not at the password.

Both land on a NAS operator editing environment variables in a web form, typically while something is already
broken.

## Options considered

### Option A — follow §3.2 exactly

`DATABASE_URL` is the primary setting. The operator maintains the password in two places and percent-encodes
it themselves. Faithful to the specification, and keeps the door open to an external PostgreSQL server with no
extra work. But it hands a known footgun to the person least equipped to debug it, for no functional gain:
the host is always `db` and the port always 5432 in the supplied topology.

### Option B — discrete variables canonical, URL as an override

`DB_USER`, `DB_PASSWORD` and `DB_NAME` are the canonical settings. The backend assembles the DSN itself,
percent-encoding the password with `urllib.parse.quote`. `DATABASE_URL` remains supported and takes
precedence when explicitly set, preserving the external-database case.

### Option C — Docker secrets

Mount the password as a secret file. Better practice, and §3 does say to "prefer supported secret files where
practical" — but Portainer's Git stack deployment makes secret files awkward on a Synology NAS, and §3.2
itself settles on environment variables. Deferred, not rejected.

## Decision

**Option B.** Discrete variables are canonical:

| Variable | Requirement | Default |
|---|---|---|
| `DB_NAME` | Defaulted | `trackledger` |
| `DB_USER` | Defaulted | `trackledger` |
| `DB_PASSWORD` | **Required** | none |
| `DATABASE_URL` | Optional override | assembled from the above |

The backend builds the DSN and performs the percent-encoding. When `DATABASE_URL` is set explicitly it wins,
and the operator owns the encoding — documented in `.env.example`.

The database port is never published to the host, in either case.

## Consequences

- The password exists in exactly one Portainer variable. Rotation is a single edit.
- Passwords containing special characters work without the operator knowing what percent-encoding is.
- One more piece of backend logic to test — covered by unit tests for DSN assembly, including special
  characters, and for precedence when `DATABASE_URL` is set.
- An external PostgreSQL server is still supported via the override, so no capability from §3.2 is lost.
- `.env.example`, the README environment reference and the §3.2 contract now differ. Documented here and in
  `.env.example`. If the architecture document is revised, §3.2 should be updated to match.

## Verification

Not yet implemented — the backend configuration module arrives in work item W2. This ADR records the agreed
contract ahead of it.

The behaviour to be verified there, and the tests that must exist before W2 is considered done:

- A DSN assembled from discrete variables connects successfully.
- A password containing `@ / : ? # %` connects successfully, proving the encoding.
- An explicitly set `DATABASE_URL` takes precedence over the discrete variables.
- A missing `DB_PASSWORD` fails fast with an actionable message, not a connection timeout.
- The assembled DSN's password is redacted from logs and from exception text.
