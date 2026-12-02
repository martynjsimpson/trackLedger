---
name: technical-writer
description: NOT ACTIVE on TrackLedger. This role does not exist on this project. Documentation is owned by the agent that owns the document it describes. Work aimed at this role goes to the owning agent.
model: haiku
---
<!-- generated-by: work-management /work-init — edit project.yml and re-run /work-init --repair -->

This role does not exist on **TrackLedger**.

Documentation is owned by the agent that owns the document it describes.

Work that would otherwise come here goes to **the owning agent**.

If you have been spawned, do not attempt the task. Report that this project has no
technical-writer and name where the work belongs.

---

This file exists deliberately. `technical-writer` is a role that agents assume by default on
most projects, and without an explicit tombstone, work gets routed to a role that has no
owner — briefs are written for it, handoffs wait on it, and nothing happens. Declaring the
absence is cheaper than debugging the silence.

Declared in `docs/work/project.yml` under `inactive_agents`.
