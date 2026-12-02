# 0025. Equality indexes cover only the mechanisms that group, and the value they index is bounded

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — it corrects an index that contradicts the grouping model
`TECHNICAL_ARCHITECTURE.md` §4 and §6 already specify, and which
[ADR-0018](0018-equality-groups-and-fuzzy-pairs.md) and
[ADR-0021](0021-fingerprint-thresholds-and-coverage.md) record.

## Context

The owner's first duplicate analysis over the real NAS library failed outright, captured as REQ-025:

```
psycopg.errors.ProgramLimitExceeded
index row size 7384 exceeds btree version 4 maximum 2704
for index ix_file_evidence_value
```

The failing rows are `mechanism = 'fingerprint'`, comparison domain
`chromaprint:v1:algorithm2`, with `value` holding a comma-separated Chromaprint vector of roughly ten
thousand characters. The index, at `persistence/analysis.py:439`, is:

```python
Index("ix_file_evidence_value", "mechanism", "comparison_domain", "value",
      postgresql_where=text("status = 'ok'"))
```

Its own comment states its purpose: "Grouping equality: find every revision sharing a value within one
comparison domain."

**It is indexing rows that nothing groups.** `GroupRelation` has exactly three members — `BYTES`,
`PAYLOAD`, `DECODED` — and that enum is what decides what can be grouped at all. `rebuild_groups` calls
`_evidence_groups` for `PAYLOAD` and `DECODED` only; `BYTES` comes from `file_revision.sha256` and never
touches this table. Fingerprints are handled by `_pair_stage`, which aligns them and measures coverage,
because ADR-0021 requires that and §6 forbids the alternative in as many words: "Do not compare
fingerprint strings via ordinary string distance." Text evidence is "candidate generation only, and never
evidence of equivalence" and has no relation to group into either.

So the index covers four mechanisms, serves two, and the two it serves hold 64-character SHA-256 digests.
The two it does not serve are the only ones that can exceed a btree page-third — and one of them does so
on virtually every real track.

This is not a large-library problem. The btree limit is 2704 bytes, which is around 250 to 350
sub-fingerprints after the index tuple's inline compression — somewhere between thirty and forty-five
seconds of audio. **Every track longer than about half a minute is affected.** It has never been caught
because the synthetic fixtures are short tones whose fingerprints fit.

The crash also raised a more serious question, since the `detail` JSONB on these rows records
`truncated: True`. If a fingerprint were being silently shortened, then ADR-0021's similarity and coverage
comparison would be running on damaged input even when the insert succeeded, and that would matter far
more than a failed run. **It is not.** `truncated` is set by
`fingerprint.py:291` as `analysed >= length_seconds - 0.5`: it records that `fpcalc` was given
`-length 120` from `TRACKLEDGER_FINGERPRINT_LENGTH_SECONDS`, so the fingerprint describes the opening of
a longer track rather than all of it. The value stored is the complete vector `fpcalc` returned for that
window — `encode_fingerprint(result.fingerprint)`, with no shortening anywhere on the path. The flag is a
statement about how much audio was analysed, which is exactly what ADR-0021's coverage rule exists to
account for, and the row's `limitations` list already says so in words. The one other use of the word
"truncated" nearby, at `engine.py:231`, is about the progress line fitting a display column and has
nothing to do with evidence.

## Options considered

### Option A — restrict the partial index to the mechanisms that group

Change the predicate to `status = 'ok' AND mechanism IN ('payload', 'decoded')`, leaving the key columns
alone. Fingerprint and text rows stop being indexed on `value`.

This makes the index say what its comment already claims, and it makes the index agree with
`GroupRelation`. It also makes it smaller: at 45,000 files it stops carrying 45,000 fingerprint vectors
and 45,000 text values that no query reads through it.

The objection to weigh is whether the index remains *usable* afterwards: a query filtering
`mechanism = 'payload'` only benefits if the planner can prove that implies the index's predicate. That is
a question about PostgreSQL's predicate-implication prover, not a matter of opinion, so it was tested
rather than assumed — see **Verification**. It is proven, and the index is used.

### Option B — index a hash of the value instead of the value

An expression index on `md5(value)`, preserving equality semantics for every mechanism including a future
one.

It pays real complexity for a capability that must never be exercised. Every grouping query would have to
be written against the expression, and `duplicate_group.shared_value` and the group key — which ADR-0018
makes `relation:domain:value` precisely so that a decision survives regrouping — would then carry a hash
of a fingerprint rather than a fingerprint. For `payload` and `decoded` the value *is already* a SHA-256
digest, so this hashes a hash. And for `fingerprint` it would preserve equality grouping for a mechanism
that has no `GroupRelation` to group into, in a model where ADR-0021 establishes that fingerprint equality
is not how fingerprints are compared. Keeping a door open that two decision records say must stay shut is
not forward compatibility; it is an invitation.

### Option C — a separate stored hash column with its own index

Same objection as B, plus a second column that can drift out of agreement with the first, plus a backfill
and an invariant to maintain — all in service of a query nobody runs.

### Option D — Option A, plus a constraint that bounds what the index must hold

Option A fixes today's failure but leaves the same class of failure reachable: a future mechanism added to
`_evidence_groups` with a large value would reintroduce it, as a runtime error during a batch insert at
the end of a long run. A `CHECK` turns that into a rejected write naming the constraint, at the moment the
row is written, which is where the requirement actually lives.

## Decision

**Option D.** Three changes, one migration, no data repair.

### 1. The index predicate is restricted to the grouped mechanisms

```python
Index(
    "ix_file_evidence_value",
    "mechanism",
    "comparison_domain",
    "value",
    postgresql_where=text("status = 'ok' AND mechanism IN ('payload', 'decoded')"),
)
```

The key columns are unchanged, so the grouping query's shape is unchanged. `mechanism` stays a leading key
column even though the predicate now restricts it: the probe below shows the planner using it as the index
condition, and keeping it makes this a predicate change and nothing more.

The comment on the index should say *why* it is restricted, not only what it is for — that the mechanisms
listed are the ones with a `GroupRelation`, and that a fingerprint is compared by alignment rather than
equality.

### 2. A bound on the values the index has to hold

```sql
CONSTRAINT ck_file_evidence_grouped_value_fits_an_index CHECK (
  status <> 'ok'
  OR mechanism NOT IN ('payload', 'decoded')
  OR length(value) <= 128
)
```

128 characters is twice what a SHA-256 hex digest needs, so it constrains nothing the two grouped
mechanisms do today while being far inside the 2704-byte btree limit. Its purpose is to make the failure
mode a named constraint violation on one row rather than a `ProgramLimitExceeded` on a batch.

### 3. `value` stays `Text`, with no global length limit

This is deliberate, and it is the answer to whether the column should be constrained at all. The four
mechanisms have legitimately different magnitudes: a 64-character digest and a ten-thousand-character
vector are both correct values. A single bound would either be loose enough to let an unindexable value
into an index again, or tight enough to reject a valid fingerprint. The constraint belongs where the
requirement is — on the mechanisms that are indexed — and that is what Option D does.

A fingerprint's size is already bounded by configuration rather than by the column:
`TRACKLEDGER_FINGERPRINT_LENGTH_SECONDS` caps the analysed audio, so the value is around 10.5 KB at the
default 120 seconds and around 315 KB at the configured maximum of 3600. `Text` holds that out of line
without complaint, and nothing indexes it.

### 4. No existing rows need repair

The insert is a single batched transaction in `_flush`, with no per-file savepoint, so a batch that
contains one oversized value aborts whole. **No oversized row was ever stored, and no row was recorded as
`failed` because of this** — which matters, because `_is_current` reuses a `failed` row on an incremental
run, and a poisoned row would have survived the fix and been skipped silently. It did not happen.

What is stored is valid: fingerprints of short tracks, and the `truncated: True` rows, which are complete
vectors of a 120-second window and are exactly what ADR-0021 expects to compare.

So the remedy after the migration is an ordinary analysis run. Evidence is reused only when algorithm,
version and configuration match, and absent evidence is computed, so the run fills in what the aborted one
never reached without any backfill. The owner's library has never completed a run, so nothing is being
left half-corrected.

### 5. The downgrade will fail on a populated database, by design

`downgrade` drops the constraint and restores the original unrestricted index. On a database that by then
holds real fingerprint evidence, recreating that index **will fail** — because the index cannot hold the
data, which is the whole finding. The migration must say so in its docstring rather than leave it to be
discovered.

The alternative — deleting oversized fingerprint rows during the downgrade so the old index can be built —
was rejected. A migration that silently destroys derived evidence to make itself succeed is worse than one
that stops and explains, even though the data is regenerable. The owner's remedy, if they ever genuinely
need to go back, is a deliberate `DELETE FROM file_evidence WHERE mechanism = 'fingerprint'` followed by
the downgrade, and that belongs in a runbook where a person reads it.

CONTRIBUTING.md's required round-trip — `upgrade head`, `downgrade base`, `upgrade head` — runs against an
empty schema and is unaffected.

## Consequences

- Analysis can complete on a real library. This is the only thing standing between the owner and a first
  successful run.
- The index gets smaller and the grouping query gets faster, because 90,000 rows that no query reads
  through it leave it.
- The schema now states an invariant it previously only implied: a mechanism is indexed for equality if and
  only if it has a `GroupRelation`. Adding a mechanism to `_evidence_groups` means touching the predicate,
  and the `CHECK` fails loudly if someone adds one whose values do not fit.
- Fingerprint equality grouping is now impossible rather than merely unused. That is the intent. If a later
  release ever wants it, it needs an ADR explaining why alignment and coverage are not the right
  comparison, and it would also have to contend with `duplicate_group.group_key` being `String(256)` —
  a second place the model already assumes a grouped value is short.
- `docs/TECHNICAL_ARCHITECTURE.md` §4, §6 and §11 updated: the invariant in §4 and §6, and the fixture
  requirement in §11 that would have caught this.
- **Two findings outside this decision are recorded here because they are on the same code path and the
  second one is the next wall.** Neither is fixed here; `backend/` and `fixtures/` belong to other roles.
  1. `_existing_evidence` (`engine.py:668`) loads every row for a mechanism into one dict per library, and
     its docstring justifies carrying the fingerprint value by saying "it is needed anyway". It is not:
     the result is consumed only by `_is_current`, which reads `status`, `algorithm`, `algorithm_version`
     and `config_hash`. At 45,000 files that is roughly 470 MB of Python strings held for the duration of
     the fingerprint stage, on a NAS, for columns nothing reads. Selecting the four columns
     `_is_current` needs is the fix; the fingerprint itself is already fetched separately by
     `_fingerprint()` through a bounded LRU cache, which is the right shape.
  2. No fixture produces a full-length fingerprint. Every audio fixture is short enough that its
     fingerprint fits a btree page-third, which is exactly why a defect affecting every real track over
     about half a minute reached the owner's NAS. A fixture of sixty seconds or more would have failed this
     insert in CI.

## Verification

Executed on 2026-12-02 against the project's own development database — PostgreSQL 16.16 on
`aarch64-unknown-linux-gnu`, `block_size` 8192 — in a throwaway schema, against a table mirroring
`file_evidence`'s columns and index. Not reasoned about; run.

**The current index rejects a realistic fingerprint.** Inserting one row with 960 comma-separated
sub-fingerprints, which is what `-length 120` produces at roughly eight per second:

```
ERROR:  index row requires 10360 bytes, maximum size is 8191
```

This probe hit the generic index-tuple limit at 8191 bytes because random decimals compress poorly; the
owner's library hit the btree-specific limit, `7384 exceeds btree version 4 maximum 2704`, because its
real value compressed to roughly three-quarters of its length. Both are hard refusals, and 2704 is the
one that bounds what is storable.

**The restricted predicate accepts the same row.** With
`WHERE status = 'ok' AND mechanism IN ('payload','decoded')` in place, the identical insert returns
`INSERT 0 1`.

**The restricted index is still used by the grouping query.** This was the one claim that could have
invalidated Option A. With 20,000 payload and decoded rows, `ANALYZE` run and `enable_seqscan = off`:

```
 HashAggregate
   Group Key: comparison_domain, value
   Filter: (count(*) > 1)
   ->  Bitmap Heap Scan on fe
         Recheck Cond: ((mechanism)::text = 'payload'::text) AND ((status)::text = 'ok'::text)
         ->  Bitmap Index Scan on ix_restricted
               Index Cond: ((mechanism)::text = 'payload'::text)
```

The planner proves that `mechanism = 'payload'` implies `mechanism IN ('payload','decoded')`, so the
`IN` form is sufficient and no `OR`-of-equalities rewrite is needed. The same plan was obtained for
`mechanism = 'decoded'` against a predicate written as
`(mechanism = 'payload' OR mechanism = 'decoded')`, so both forms work; the `IN` form is chosen for
legibility.

**The constraint behaves as intended in both directions.** With
`CHECK (status <> 'ok' OR mechanism NOT IN ('payload','decoded') OR length(value) <= 128)` in place, a
400-character `payload` value is refused by name —

```
ERROR:  new row for relation "fe" violates check constraint "grouped_value_fits_an_index"
```

— while a 20,000-character `fingerprint` value is accepted (`INSERT 0 1`).

**The truncation question was answered by reading the code path end to end**, not inferred from the flag:
`fpcalc` is invoked with `-length {length_seconds}`; `truncated` is computed as
`analysed >= length_seconds - 0.5`; the stored value is `encode_fingerprint(result.fingerprint)` over the
whole tuple `fpcalc` returned. There is no path that shortens the encoded value. Fingerprint matching is
operating on valid input.

**That nothing else reads this index was established by exhaustive search**, since the whole decision rests
on it: the only equality scan on `FileEvidence.value` is `_evidence_groups`
(`grouping.py:179–196`), called for `PAYLOAD` and `DECODED` only (`grouping.py:232–238`); the only other
read is the per-revision lookup at `engine.py:1405`, which filters on `revision_id` and is served by
`unique_current_evidence` on `(revision_id, mechanism)`. Across the whole of `backend/trackledger`, the
only remaining mentions of the index name are the model and the `0004` migration that created it.

**Not verified here:** that a full analysis run over the owner's real library now completes. That is the
acceptance test for REQ-025 and it needs the NAS and the owner's collection; nothing short of it proves
the fix, and the finding about `_existing_evidence`'s memory above is the most likely reason a run would
still not finish.
