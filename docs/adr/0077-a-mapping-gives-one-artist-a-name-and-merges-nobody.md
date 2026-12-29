# 0077. A mapping gives one artist a name and merges nobody

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No

**Decision:** For one artist the owner chooses the name to use, and which other spellings to change or keep. It is
one entry in a log, replaced when edited and never deleted. Artists are not merged: two identities that should
read alike are each given the same name.

**Forced-by:** A mapping must be scoped to its identity, open to change and revocation, and must leave a credited
alias alone if the owner wants it.

**Rejected:**

- One rule from text to text: changes every artist who shares the spelling.
- Always using the provider's name: overrides the owner and removes aliases.
- Changing every spelling found for the artist: turns a deliberate alias into the main name.
- Merging two identities: earlier decisions would then be about an artist that no longer exists, and undoing it
  has no clear result.

**Consequences:** A spelling that differs from the chosen name only in capitals, accents, punctuation or spaces
is covered, now and on tracks added later. Any other spelling is covered only if ticked, so a new one is shown and
waits. A mapping outlives the matches it came from and does nothing while there are none. Changing or withdrawing
it affects proposals only.

**Verification:** 20 cases were run through a prototype on 2026-12-28 with the intended results, including a shared
name, a kept alias and a new spelling. **Not verified:** the owner's library.
