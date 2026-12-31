# 0047. The next step is advice from an ordered list of rules, and gates nothing

**Status:** Superseded by [0111](0111-the-clean-up-is-one-ordered-list-of-stages.md)
**Date:** 2026-12-27
**Deviates from specification:** No — carries out PLAN-07

**Decision:** One step is recommended at a time: the first rule that matches current facts, in a fixed order,
with the fact that matched given as the reason. It only ever names work this release can do, and says
separately what it cannot. No request reads the recommendation, and following it starts nothing by itself.

**Forced-by:** PLAN-07 asks for the next useful step in an order that includes stages not built yet, while
letting the owner work in any order without a wizard.

**Rejected:**

- A score that ranks the possible steps — the reason would be a number, and PRD CAT-10 prefers plain measures.
- A checklist with later stages locked until earlier ones are done — the gate PLAN-07 forbids.
- Recommending metadata, artwork or organisation work in its place in the order — nothing can carry it out.
- Recommending a new simulation after every review decision — the advice would flip between reviewing and
  simulating after each pair.
- Remembering a dismissed recommendation — needs stored state, and hides a fact that is still true.

**Consequences:** Review decisions lead to a new simulation only once the review work runs out, so an owner with
thousands of candidate pairs is told to keep comparing, and has to choose to simulate sooner. The order is a
product choice and is one list. Later releases insert their stages into it and remove them from the
list of what is not available.

**Verification:** Not run. The order and its conditions were checked by reading the scan, analysis, simulation
and batch code: each condition that asks for an operation is cleared by that operation completing. The rules
must be tested as a pure function, and the absence of gates through the API.
