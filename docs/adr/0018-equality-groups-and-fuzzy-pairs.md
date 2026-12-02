# 0018. Equality is grouped, similarity is paired, and group identity is derived

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — implements `TECHNICAL_ARCHITECTURE.md` §7's "exact equivalence
groups can use union-find, fuzzy groups are review neighborhoods with explicit pair decisions" and
"Avoid quadratic materialisation of exact groups".

## Context

Five mechanisms produce evidence, and they do not all have the same shape.

Byte, payload and decoded equality are **transitive within one comparison domain**: if A and B share a
payload hash and B and C share it, then A and C do too, necessarily. Fingerprint and text similarity
are **not**: A resembling B and B resembling C says nothing about A and C, and the architecture
forbids merging them — "Do not transitively merge fuzzy edges".

Two consequences had to be designed for, and getting either wrong produces something that looks
plausible and is wrong.

**Scale.** At 45,204 supported files an unblocked pairwise comparison is over a billion pairs. Within
a single exact group the problem recurs: a track that ended up in twelve playlist folders, an album
imported four times, a 500-file group of identical copies is 124,750 pairs on its own.

**Decision durability.** A keeper decision has to still be attached to the same question after the
next analysis run, or the owner's work is quietly lost.

## Options considered

### Option A — one table of pairs for everything

Uniform and simple to query. It is also the quadratic materialisation the architecture rules out:
124,750 rows for one group of identical files, slow to produce, enormous to store and impossible to
review. Worse, it would present 124,750 "duplicates" where there are 499 removable copies — counting
overlapping evidence as separate removable files, which DUP-07 forbids in as many words.

### Option B — one table of groups for everything

Compact, and wrong for fuzzy evidence. Putting A, B and C in one group because B resembles each of
them asserts exactly the transitivity that does not hold, and invites the owner to discard two files
that are not copies of each other. The fixture library contains this case deliberately.

### Option C — group what is transitive, pair what is not

Equality relations produce a group and N member rows. Similarity produces one row per pair, where the
pair is the unit of truth and stays visible as one.

## Decision

**Option C**, with three supporting rules.

**A pair already in an equality group does not also become a candidate.** The two files with the same
payload hash will also fingerprint identically, and recording both would ask the same question twice
and imply two removable copies where there is one. Group membership is loaded once per run — linear in
files, not quadratic — and such pairs are skipped and counted. On the fixture library this took
recorded pairs from 361 to 55.

**Group identity is derived, never generated.** The key is
`<relation>:<comparison domain>:<shared value>` — for instance
`payload:mp3-frames:v1:mp3:<hash>`. A `uuid4()` primary key would change every time groups were
rebuilt and orphan every decision attached to the old one, silently, because nothing would error. A
derived key means the same five identical files compute the same key on every run for ever, and a
decision made today is still attached to the same question next month. A group that splits and later
reforms finds its decisions waiting.

**The comparison domain is in the key.** Two payload hashes are comparable only within one codec and
algorithm version; two decoded hashes only at the same sample format, rate and channel count. Putting
the domain in the key makes an incomparable pair *unable* to share a group, rather than relying on a
check somewhere.

A pair the owner confirms equivalent becomes a review group of exactly two, addressed by
`pair:<revision>:<revision>`. One key space addresses both kinds, so comparison, recommendation,
decisions and inheritance work the same way for each — but a confirmed pair is **not** treated as
established equality, because the owner's judgement about two different encodings leaves the quality
question genuinely open.

## Consequences

- A group of 500 identical files is 501 rows. Grouping is one `GROUP BY` per relation, in the
  database, with no file read: byte equality comes from the SHA-256 the scan already recorded.
- Groups are reconciled rather than rebuilt, so an unchanged group keeps its row, its id and its
  `first_seen_at` — "this group has been here since March" stays true.
- Counts have to be reported separately, and are. There is deliberately no single "duplicates" number
  anywhere in the API or the interface.
- Fuzzy neighbourhoods are reviewed pair by pair, which is more clicks than a group would be. That is
  the cost of not asserting something untrue, and the review shows a pair's evidence and
  contradictions so each judgement is informed.
- **Bulk acceptance is restricted to the equality relations**, and the restriction is not
  configurable. The brief is explicit: "never silently bulk-mark weak candidates as unwanted".

## Verification

Measured on 2026-12-02 against the fixture library, through the engine and the release gate:

- Three byte-identical copies form **one** group of three, including a copy named `dl_0049823.mp3`
  that shares no text with its siblings and that text matching would never have paired.
- The same audio under three containers forms three separate payload groups, one per codec; a test
  asserts no payload group ever mixes codecs.
- `A - only master.flac`, `B - shared intro.flac` and `C - only alt.flac` produce **two edges and no
  group containing two of the three**. A and C are not related at all, and both edges involving B are
  classified below "probably the same recording".
- A group whose members vanish is removed on the next run; one that returns finds its key unchanged.
- The release gate records a decision, re-runs analysis, and asserts the decision is **unchanged**
  afterwards.
