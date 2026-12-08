# 0004. Single application database role in release 0.1

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** **Yes** — `TECHNICAL_ARCHITECTURE.md` §3 states that actual deployments
should "use separate least-privilege database roles/credentials per service". Owner approved 2026-11-30.

**Decision:** Release 0.1 ships a single application role used by the migration task, the API and both
workers. The per-service split is required work for release 0.2, not an aspiration.

**Forced-by:** §3 calls for per-service least-privilege credentials, which for the 0.1 topology means four
roles with maintained grants, an initialisation path running before migrations, default privileges configured
so new tables do not silently become inaccessible, and four more credentials for the operator to manage. What
that would protect in 0.1 is four tables — a deployment marker, worker heartbeats, a job queue and a job
event log. There is no catalogue, no user data, no authentication and no filesystem write capability, so the
boundary would separate components that can do nothing of consequence to each other. The risk is not the
effort but that grants drift out of step with migrations unnoticed — the usual failure being a migration
adding a table the API cannot read, discovered in production — and that four roles designed against a
near-empty schema need redesigning once the catalogue and authentication arrive.

**Rejected:**

- Per-service roles now — faithful to §3 from the first release, but it designs the privilege model against a
  schema that does not yet resemble what it will protect, and adds an operator-visible configuration surface
  to the one release whose entire purpose is proving the deployment pipeline works.

**Consequences:** One credential for the operator to manage, consistent with
[ADR-0003](0003-database-credential-contract.md). **The API can execute DDL in release 0.1** — mitigated by
there being no endpoint that does so and no filesystem write capability at all, but this is a genuine,
accepted weakening of the specification's intent, not a neutral simplification. Release 0.2 inherits a
credential migration: new roles, grants, default privileges and Portainer variables to add during an
upgrade. That is more work than doing it now and is the accepted cost; in exchange the 0.2 design knows the
real schema and access patterns. The debt is recorded in `docs/archive/PROGRESS.md` and must be addressed in
0.2 planning.

**This record narrows the database privilege boundary and nothing else.** It must not be cited to justify
relaxing anything further. These remain fully in force in release 0.1: no container has write access to the
music library; no execution worker exists; containers run non-root with all capabilities dropped and a
read-only root filesystem; and only the web port is published, never the database port.

**Verification:** Nothing to verify behaviourally — this is a scope decision, not a technical finding. What
release 0.1 verifies regardless: the API exposes no endpoint that mutates schema or filesystem state,
asserted by test, and the production Compose file grants no service write access to music, asserted by a test
that parses the Compose file.
