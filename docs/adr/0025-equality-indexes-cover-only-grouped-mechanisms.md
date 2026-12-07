# 0025. Equality indexes cover only the mechanisms that group, and the value they index is bounded

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — corrects an index that contradicts the grouping model
`TECHNICAL_ARCHITECTURE.md` §4 and §6 already specify, and which
[ADR-0018](0018-equality-groups-and-fuzzy-pairs.md) and
[ADR-0021](0021-fingerprint-thresholds-and-coverage.md) record.

**Decision:** The equality index on the evidence value is restricted to the mechanisms that have a group
relation, a check constraint bounds the length of a value for exactly those mechanisms, and the column itself
stays unbounded text. One migration, no data repair.

**Forced-by:** The owner's first duplicate analysis over the real NAS library failed outright with
`index row size 7384 exceeds btree version 4 maximum 2704`. The failing rows are fingerprint evidence, whose
value holds a comma-separated Chromaprint vector of roughly ten thousand characters, and the index's own
comment states its purpose: find every revision sharing a value within one comparison domain.

**It was indexing rows that nothing groups.** The group relation enum has exactly three members, and that
enum is what decides what can be grouped at all: group rebuilding asks for payload and decoded only, byte
equality comes from the revision's own hash and never touches this table, fingerprints are handled by the
pair stage that aligns them and measures coverage because ADR-0021 requires it and §6 forbids ordinary
string distance in as many words, and text evidence is candidate generation only and never evidence of
equivalence. So the index covered four mechanisms, served two, and the two it served hold 64-character
digests — while the two it did not serve are the only ones that can exceed a btree page-third, and one of
them does so on virtually every real track.

This is not a large-library problem. The 2704-byte limit is around 250 to 350 sub-fingerprints after the
index tuple's inline compression — somewhere between thirty and forty-five seconds of audio — so **every
track longer than about half a minute is affected**. It had never been caught because the synthetic fixtures
are short tones whose fingerprints fit.

The crash also raised a more serious question, because the detail on these rows records truncation. If a
fingerprint were being silently shortened then ADR-0021's similarity and coverage comparison would be
running on damaged input even when the insert succeeded, which would matter far more than a failed run. **It
is not.** The flag is computed from how much audio was analysed against the configured length cap, so it
records that the fingerprint describes the opening of a longer track rather than all of it; the value stored
is the complete vector the tool returned for that window, with no shortening anywhere on the path. That is
exactly what ADR-0021's coverage rule exists to account for, and the row's limitations list already says so
in words.

**Rejected:**

- Index a hash of the value instead of the value — pays real complexity for a capability that must never be
  exercised. Every grouping query would be written against the expression, and the group key — which
  ADR-0018 makes relation, domain and value precisely so a decision survives regrouping — would carry a hash
  of a fingerprint rather than a fingerprint. For the two grouped mechanisms the value *is already* a digest,
  so it hashes a hash; and for fingerprints it would preserve equality grouping for a mechanism with no
  group relation to group into, in a model where ADR-0021 establishes that fingerprint equality is not how
  fingerprints are compared. Keeping a door open that two decision records say must stay shut is not forward
  compatibility; it is an invitation.
- A separate stored hash column with its own index — the same objection, plus a second column that can drift
  out of agreement with the first, plus a backfill and an invariant to maintain, all in service of a query
  nobody runs.
- Restricting the index without the constraint — fixes today's failure and leaves the same class of failure
  reachable, since a future mechanism added to grouping with a large value reintroduces it as a runtime error
  during a batch insert at the end of a long run. The constraint turns that into a rejected write naming the
  constraint, at the moment the row is written, which is where the requirement actually lives.
- A single global length limit on the column — the four mechanisms have legitimately different magnitudes,
  and a 64-character digest and a ten-thousand-character vector are both correct values. One bound would
  either be loose enough to let an unindexable value into an index again, or tight enough to reject a valid
  fingerprint. A fingerprint's size is already bounded by configuration rather than by the column.

**Consequences:** Analysis can complete on a real library, which is the only thing standing between the owner
and a first successful run. The index gets smaller and the grouping query faster, because 90,000 rows no
query reads through it leave it. The bound chosen is twice what a hex digest needs, so it constrains nothing
the grouped mechanisms do today while sitting far inside the btree limit; its purpose is to make the failure
mode a named constraint violation on one row rather than a batch-level limit error.

The schema now states an invariant it previously only implied: a mechanism is indexed for equality if and
only if it has a group relation. Adding a mechanism to grouping means touching the predicate, and the check
fails loudly if someone adds one whose values do not fit. Fingerprint equality grouping is now impossible
rather than merely unused, which is the intent — if a later release ever wants it, it needs a decision record
explaining why alignment and coverage are not the right comparison, and it would also have to contend with
the group key column being bounded at 256 characters, a second place the model already assumes a grouped
value is short. The index comment should say *why* it is restricted rather than only what it is for: that
the listed mechanisms are the ones with a group relation, and that a fingerprint is compared by alignment
rather than equality. §4, §6 and §11 of the architecture are updated with the invariant and with the fixture
requirement that would have caught this.

**No existing rows need repair.** The insert is a single batched transaction with no per-file savepoint, so a
batch containing one oversized value aborts whole: no oversized row was ever stored, and no row was recorded
as failed because of this — which matters, because an incremental run reuses a failed row, and a poisoned row
would have survived the fix and been skipped silently. It did not happen. What is stored is valid, so the
remedy after the migration is an ordinary analysis run: evidence is reused only when algorithm, version and
configuration match and absent evidence is computed, so the run fills in what the aborted one never reached
without any backfill. The owner's library has never completed a run, so nothing is being left
half-corrected.

**The downgrade will fail on a populated database, by design.** It drops the constraint and restores the
original unrestricted index, and on a database that by then holds real fingerprint evidence that index cannot
be built — because it cannot hold the data, which is the whole finding. The migration says so in its
docstring rather than leaving it to be discovered. Deleting oversized fingerprint rows during the downgrade
so the old index could be built was rejected: a migration that silently destroys derived evidence to make
itself succeed is worse than one that stops and explains, even though the data is regenerable. The remedy, if
a downgrade is ever genuinely needed, is a deliberate delete of the fingerprint evidence followed by the
downgrade, and that belongs in a runbook where a person reads it. CONTRIBUTING.md's required migration
round-trip runs against an empty schema and is unaffected.

**Two findings outside this decision are recorded because they are on the same code path and the second is
the next wall.** Neither is fixed here, since the backend and fixtures belong to other roles. First, the
evidence preload loads every row for a mechanism into one dict per library and its docstring justifies
carrying the fingerprint value by saying it is needed anyway — it is not, since the result is consumed only
by the currency check, which reads status, algorithm, version and configuration hash. At 45,000 files that is
roughly 470 MB of Python strings held for the duration of the fingerprint stage, on a NAS, for columns
nothing reads; selecting the four columns the check needs is the fix, and the fingerprint itself is already
fetched separately through a bounded LRU cache, which is the right shape. Second, no fixture produces a
full-length fingerprint: every audio fixture is short enough that its fingerprint fits, which is exactly why
a defect affecting every real track over about half a minute reached the owner's NAS. A fixture of sixty
seconds or more would have failed this insert in CI.

**Verification:** Executed on 2026-12-02 against the project's own development database — PostgreSQL 16.16
on `aarch64-unknown-linux-gnu`, 8192-byte blocks — in a throwaway schema, against a table mirroring the
evidence table's columns and index. Not reasoned about; run.

**The original index rejects a realistic fingerprint.** Inserting one row with 960 comma-separated
sub-fingerprints, which is what a 120-second analysis produces at roughly eight per second:

```
ERROR:  index row requires 10360 bytes, maximum size is 8191
```

That probe hit the generic index-tuple limit because random decimals compress poorly, where the owner's
library hit the btree-specific 2704-byte limit because its real value compressed to roughly three-quarters of
its length. Both are hard refusals, and 2704 is the one that bounds what is storable.

**The restricted predicate accepts the same row** — the identical insert returns `INSERT 0 1`.

**The restricted index is still used by the grouping query**, which was the one claim that could have
invalidated the approach. With 20,000 payload and decoded rows, statistics gathered and sequential scans
disabled, the plan is a bitmap index scan on the restricted index with the index condition on the mechanism,
feeding a hash aggregate grouping on domain and value. The planner proves that an equality on one mechanism
implies the `IN` predicate, so no rewrite into an `OR` of equalities is needed; the same plan was obtained
against a predicate written in the `OR` form, so both work, and `IN` is chosen for legibility.

**The constraint behaves as intended in both directions:** a 400-character payload value is refused by name,
while a 20,000-character fingerprint value is accepted.

**The truncation question was answered by reading the code path end to end** rather than inferred from the
flag — the tool is invoked with the configured length, the flag is computed by comparing analysed seconds
against it, and the stored value encodes the whole tuple returned. There is no path that shortens the encoded
value, so fingerprint matching is operating on valid input.

**That nothing else reads this index was established by exhaustive search**, since the whole decision rests
on it: the only equality scan on the value column is the grouping query, called for payload and decoded
only; the only other read is a per-revision lookup filtered on revision id and served by a different unique
index; and across the whole backend the only remaining mentions of the index name are the model and the
migration that created it.

**Not verified:** that a full analysis run over the owner's real library now completes. That is the
acceptance test for REQ-025 and it needs the NAS and the owner's collection; nothing short of it proves the
fix, and the memory finding above is the most likely reason a run would still not finish.
