# 0081. A rule is asked for by name, and accepts only matches that are not in doubt

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Implements META-12

**Decision:** A saved rule exists only if the owner names and saves it. It covers the library or one folder, and
does one of three things: accept matches found by a code in the file or agreeing in every respect, accept albums
that are clear, or keep the values already in one field. Its changes still need approving as proposals.

**Forced-by:** The owner should not have to repeat a decision for every new batch of files. A decision about one
track must also never spread by itself.

**Rejected:**

- Suggesting or making rules from repeated answers: this is the implicit learning META-12 forbids.
- Rules with free conditions: hard to preview, explain or test, and nobody has asked for one.
- Letting a rule accept a match whose artist only partly agrees: the owner can do that from a preview, having seen
  it.
- Letting a rule approve proposals: a change to a file would then need no decision by the owner.
- A rule preferring one provider: there is only one.

**Consequences:** Saving a rule shows what it would do now. Editing makes a new version, and revoking needs one
click. A kept field works like a lock on values that are there, so a blank can still be filled. Artist names,
credit tidying and naming keep their own settings, and the page of rules links to them. A rule sends no request.

**Verification:** **Not verified** by running it. The matches it accepts are the ones
[ADR-0063](0063-matches-can-be-accepted-in-bulk-and-only-respelled-that-way.md) already allows in bulk.
