# 0004. Single application database role in release 0.1

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** **Yes** — `TECHNICAL_ARCHITECTURE.md` §3 states that actual deployments
should "use separate least-privilege database roles/credentials per service". Owner approved 2026-11-30.

## Context

§3 calls for per-service least-privilege database credentials. Implemented properly for the release 0.1
topology, that means four distinct roles with maintained grants:

| Service | Privileges it would hold |
|---|---|
| `migrate` | DDL on the schema; the only role permitted to alter structure |
| `api` | read everything; insert into the job queue; no DDL |
| `analysis` | read and update its own job rows and heartbeats; no DDL |
| `metadata` | the same, scoped to its own pool |

That requires an initialisation path that runs before migrations, role and grant management kept in step with
every future migration, default privileges configured so new tables do not silently become inaccessible, and
four more credentials in Portainer for the operator to manage.

What it would protect in release 0.1 is four tables: a deployment marker, worker heartbeats, a job queue and a
job event log. There is no catalogue, no user data, no authentication and no filesystem write capability. The
privilege boundary would separate components that can currently do nothing of consequence to each other.

The risk of implementing it now is not the effort. It is that grants drift out of step with migrations
unnoticed — the usual failure being a migration that adds a table the API cannot read, discovered in
production — and that four roles established against a near-empty schema will need redesigning anyway once
the catalogue and authentication arrive in 0.2 and give the boundary something real to defend.

## Options considered

### Option A — per-service roles now

Faithful to §3 from the first release, and avoids a later migration of credentials. Establishes the pattern
before there is much schema to retrofit. But it designs the privilege model against a schema that does not
yet resemble what it will protect, and adds an operator-visible configuration surface in the release whose
entire purpose is to prove the deployment pipeline works.

### Option B — single role in 0.1, split in 0.2

One application role for release 0.1. Build the split in 0.2, alongside the catalogue schema and
authentication, when the API and worker privilege boundary protects something concrete.

## Decision

**Option B.** Release 0.1 ships a single application role (`DB_USER`, default `trackledger`) used by the
migration task, the API and both workers.

The split is **required work for release 0.2**, not an aspiration. It is recorded in `docs/archive/PROGRESS.md` under
outstanding technical debt and must be addressed in 0.2 planning, when the catalogue schema and authentication
make the boundary meaningful.

## Consequences

- One credential for the operator to manage in Portainer in release 0.1, consistent with
  [ADR-0003](0003-database-credential-contract.md).
- **The API can execute DDL in release 0.1.** Mitigated by there being no API endpoint that does so, and by
  the API holding no filesystem write capability at all — but it is a genuine, accepted weakening of the
  specification's intent, not a neutral simplification.
- Release 0.2 inherits a migration of credentials: new roles, grants, default privileges, and Portainer
  variables to add during an upgrade. This is more work than doing it now, and is the accepted cost.
- The 0.2 design benefits from knowing the real schema and access patterns.

## Consequences explicitly *not* accepted

This ADR narrows the database privilege boundary. It does not relax anything else, and must not be cited to
justify doing so. In particular these remain fully in force in release 0.1:

- No container has write access to the music library.
- No execution worker exists.
- Containers run non-root, with all capabilities dropped and a read-only root filesystem.
- Only the web port is published; the database port is never published.

## Verification

Nothing to verify behaviourally — this records a scope decision rather than a technical finding.

What will be verified in release 0.1, and must hold regardless of this decision: the API exposes no endpoint
that mutates schema or filesystem state, asserted by test; and the production Compose file grants no service
write access to music, asserted by a test that parses the Compose file.
