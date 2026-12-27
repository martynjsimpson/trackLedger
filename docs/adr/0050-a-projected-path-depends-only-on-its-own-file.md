# 0050. A projected path depends only on its own file, and a clash is reported, never resolved

**Status:** Accepted
**Date:** 2026-12-27
**Deviates from specification:** No — settles EXEC-01's "handle case/Unicode collisions without silent overwrite"

**Decision:** A path is computed from the template, the file's approved tags and its own extension, and from
nothing else. When two names could not coexist in one folder, ignoring case and Unicode form, every file
involved is reported as clashing and none is given a different name.

**Forced-by:** The same inputs must always give the same path, and nothing may be overwritten or guessed.

**Rejected:**

- Adding "(2)" to later files — which file gets it depends on the others, so removing one copy renames another.
- Choosing one spelling when folders differ only in capitals — the same dependence, and it changes a tag's
  spelling without asking.
- Treating folders that differ only in capitals as harmless — on a share that ignores case, one of the two
  cannot be opened.
- Using a fallback for a missing title — it would replace the filename, which is the only name the track has.
- Leaving out a guest or version a template does not mention — it loses part of a tag silently, so such a
  template is refused.

**Consequences:** Inconsistent capitals in artist names can block many tracks, and tags cannot be edited until
0.5. Undecided copies clash with each other until they are settled in Duplicates. The guest and version are
recognised by their spelling only; text that is not recognised stays in the title.

**Verification:** A prototype rendered the PRD example exactly from three ways of tagging it, gave identical
output in three processes with different hash seeds, and found each kind of clash. **Not verified:** how the
owner's NAS treats names differing in case or Unicode form.
