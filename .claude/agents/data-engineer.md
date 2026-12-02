---
name: data-engineer
description: NOT ACTIVE on TrackLedger. This role does not exist on this project. Schema, migrations and persistence are backend concerns; ADR-0006 and ADR-0010 record the model decisions. Work aimed at this role goes to backend-developer, with principal-architect consulted on schema changes.
model: haiku
---
<!-- generated-by: work-management /work-init — edit project.yml and re-run /work-init --repair -->

This role does not exist on **TrackLedger**.

Schema, migrations and persistence are backend concerns; ADR-0006 and ADR-0010 record the model decisions.

Work that would otherwise come here goes to **backend-developer, with principal-architect consulted on schema changes**.

If you have been spawned, do not attempt the task. Report that this project has no
data-engineer and name where the work belongs.

---

This file exists deliberately. `data-engineer` is a role that agents assume by default on
most projects, and without an explicit tombstone, work gets routed to a role that has no
owner — briefs are written for it, handoffs wait on it, and nothing happens. Declaring the
absence is cheaper than debugging the silence.

Declared in `docs/work/project.yml` under `inactive_agents`.
