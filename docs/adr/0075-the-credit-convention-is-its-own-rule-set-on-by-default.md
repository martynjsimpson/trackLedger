# 0075. The credit convention is its own rule set, on by default

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Extends [ADR-0049](0049-the-naming-template-is-an-owner-saved-rule-version.md)

**Decision:** Whether credits are tidied is a rule set of its own kind. Its first version turns it on, and the
owner can append a version that turns it off. Only tidying proposals are tied to it.

**Forced-by:** META-10 makes the convention the default and lets the owner override it. A new version of a rule
set ends every approval resting on the old one.

**Rejected:**

- A setting in the metadata preference rules: switching it would end every approval in the library.
- An environment variable: needs a redeployment, and the proposals would not record which rule made them.
- Off until chosen: safe, but not what META-10 asks for. Being on only adds proposals.

**Consequences:** An upgrade ends no approval, and the next simulation adds proposals. Switching ends approvals of
tidying proposals only, and the page says how many first. Switching back on makes new proposals, which need new
approval. After the upgrade, planning reads as behind until a simulation has run.

**Verification:** Read in the code on 2026-12-28: approvals are checked against the rule versions their own proposal
is linked to, and missing kinds are created at migration. **Not verified** by running it.
