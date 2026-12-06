# 0027. Client-side user preferences: one namespaced versioned store, discarded rather than migrated

**Status:** Accepted
**Date:** 2026-12-05
**Deviates from specification:** No — resolves an item the baseline left open.
`TECHNICAL_ARCHITECTURE.md` §10 fixes the UI stack and says nothing about where a user's own display
choices live. [ADR-0001](0001-toolchain-and-runtime-versions.md) governs the dependency this builds on,
and [ADR-0026](0026-a-dom-test-environment-and-an-explicit-media-fake.md) governs where the logic is
tested.

## Context

Release 0.3.10's WORK-023 makes the catalogue's columns configurable and requires the chosen set and its
order to survive a page refresh and a browser restart. Release planning already decided that this is
stored client side rather than in a per-user server-side preference store, and that the limitation —
it does not follow the owner to another browser or device — is accepted and stated.

That makes WORK-023 the project's first persisted client-side *preference*, and whatever it does will be
copied by every preference after it. Two things force a decision now rather than later.

**The two existing uses of `localStorage` are not preferences and are not a pattern to copy.**
`frontend/src/components/RecordingRulePanel.tsx:18` reads `recordingReviewJob` and
`frontend/src/pages/DuplicatesPage.tsx:189` reads `keeperBatch`. Both are handles to an in-flight job:
bare unnamespaced keys, no version, no validation on read, read once into `useState` and written by an
explicit `setItem` at each call site. The failure mode they risk is small — a stale job id produces a
request for a job that no longer exists — and it is a different failure mode from a preference's. A
preference drives what is *rendered*, so a stored shape the code no longer understands does not produce
a failed request, it produces a broken page.

**Stored shape drifts, and most of the drift is not a version change.** Two cases will happen
repeatedly and neither may break the page: a stored column that the code no longer offers, and a field
the code has gained since the value was written. Treating either as a version mismatch would discard a
user's whole configuration for a routine change. Treating neither carefully would render an unknown
column id as a blank cell.

A third constraint comes from the acceptance criteria: the available column set must be "driven by what
the catalogue actually holds, so a field the scanner records becomes offerable without a UI change
listing it by hand."

## Options considered

### Option A — bare keys and ad-hoc reads, as the two existing call sites do

Cheapest, and consistent with what is already there. Rejected: it has no answer for stored-shape drift,
and the drift is certain. It also leaves every future preference to re-decide the same questions, which
is the definition of a pattern that drifts.

### Option B — a hand-rolled `useStoredPreference` hook

Full control, no dependency question. Rejected on one concrete point: it would not react to the browser's
`storage` event, so the catalogue open in two tabs would disagree about its own columns until a reload.
Self-hosting a library browser in two tabs is ordinary use, not an edge case.

### Option C — `useLocalStorage` from `@mantine/hooks`, with the policy supplied to it

`@mantine/hooks` 9.8.3 is already a declared dependency (it is `@mantine/core`'s own peer), so this adds
nothing to install and needs no new approval. It handles cross-tab synchronisation, and its
`serialize`/`deserialize` pair is exactly where a versioned envelope and a validator belong. Chosen.

### Option D — add a runtime schema validator (zod, valibot) for the read path

Rejected. The validation a preference needs is "an array of strings, each one a key the registry knows,
deduplicated, non-empty" — about ten lines. A dependency whose purpose is to express schemas is not
justified by one schema, and `CONTRIBUTING.md` ground rule 4 asks for a stated requirement before a new
dependency. There is none here.

### Option E — a migration chain per preference version

Rejected, and this is the decision most worth recording because the instinct runs the other way. A
migration path is permanent code that must be kept correct for versions nobody is running any more. What
it buys for a *preference* is that a user does not have to re-pick their columns once. That is not worth
it: a preference carries nothing the user cannot see and nothing they cannot re-set in seconds. Discarding
is the correct migration for a preference, and it would be the wrong one for anything durable — which is
why this ADR is about preferences specifically and must not be cited for stored state that is not one.

## Decision

**One module owns every client-side preference.** `frontend/src/preferences.ts` declares each preference
as a descriptor carrying its key, its version, its default and its validator together, so a call site
cannot pair the wrong default with the wrong key. Components read and write a preference only through
that module's hook, which wraps `useLocalStorage` from `@mantine/hooks`.

**Keys are namespaced and typed by purpose.** A preference key is `trackledger:pref:<name>`; WORK-023's
is `trackledger:pref:catalogue-columns`. Anything that is not a preference uses a different second
segment — an in-flight job handle would be `trackledger:job:<name>`. `localStorage` is per origin, and a
reverse-proxy deployment sharing an origin with another application is a realistic self-hosted
configuration, so a bare `keeperBatch` is a collision waiting on somebody's Portainer setup.

**The stored value is a versioned envelope:** `{"v": 1, "value": <payload>}`. The version is per key, not
global.

**On read, four outcomes, and three of them are the default.** The key is absent, or the JSON does not
parse, or the envelope's `v` is not the version the code expects, or the payload fails validation — all
four land on the default. **No preference is ever migrated between versions.** A version is bumped only
when a shape changes incompatibly, and bumping it means every stored value for that key is discarded. The
default must be one exported frozen constant, because `useLocalStorage` reaches it by two different paths:
`deserialize` is called only when a stored string exists, and an absent key returns `defaultValue`
directly without calling it. Two spellings of the default would differ eventually.

**Within a version, drift is absorbed and is not a version event.** The payload is the user's chosen list
stated positively — an ordered list of column ids — never a diff against the default. On read, an id the
registry no longer knows is dropped and the rest are kept; an id the registry knows that the list does not
mention is simply not shown, because the user did not choose it. Storing the inverse ("hidden") would
silently surface every field added later, which is a worse default than not showing it. If dropping
unknown ids leaves the list empty, the default is used.

**The minimum retained column is Title.** WORK-023 must prevent the last column being removed, and Title
is the one to keep, because its cell already falls back to the file's path when the title is null
(`frontend/src/pages/CataloguePage.tsx:427`) and is therefore the only column that always identifies the
row. Artist can be null and renders as an em dash.

**The offerable set is enforced by the type system rather than derived at runtime.** A column needs a
human label, a width, a formatter, the CAT-04 treatment for a value that is unavailable, not applicable,
not analysed or malformed, and where relevant the codec context [ADR-0015](0015-bitrate-is-not-comparable-across-codecs.md)
requires — none of which exists in the payload or can be derived from it. So the registry is a written
list; there is no honest way around that. What the criterion asks for is obtained instead by keying the
registry on the API payload's own field names and requiring it to be exhaustive over them:
`Record<CatalogueColumnId, ColumnSpec>` where `CatalogueColumnId` is `keyof CatalogueFile` minus a named
exclusion set. Adding a field to `CatalogueFile` — which is what happens when the scanner records
something new and the API returns it — then fails `tsc` until the registry says how to show it, and
`make verify` runs `tsc`. A field becomes offerable by being added to the payload, and CI refuses the
commit that forgets to say how.

The exclusion set is a named constant with a reason per entry, not an inline filter, or the exhaustiveness
check means nothing. `parse_error` is excluded: it is unbounded real-world text
([ADR-0012](0012-real-world-text-is-not-storable-text.md)) that belongs in the detail drawer, and the
State column already carries `parse_status`. `revision_id` and `playable` are excluded as mechanism rather
than properties of the file.

**A preference never enters a server request or a query key.** The column configuration is not part of the
`/files` filter object, not part of the TanStack query key, and not part of the frozen-selection request.
This is what makes "hiding a column never narrows a query" structural rather than remembered: the client
asks for the same rows whatever it shows, so pagination, cross-page selection scope and exact counts
cannot move when a column does. For the same reason no table or page may be keyed on its column
configuration — a `key` derived from the column list remounts the subtree and resets the selection state
that lives in it.

**The logic is tested without a DOM; only the round trip needs one.** Per ADR-0026, the envelope parse,
the version check, the unknown-id drop, the empty-list fallback and the corrupt-JSON fallback are pure
functions over a string and are exported and tested in the default `node` environment. The one assertion
that genuinely needs a DOM — a value written, the tree unmounted and remounted, the value still there —
opts into jsdom in its own file.

## Consequences

Later preferences are a descriptor in one module and nothing else: no new key convention to invent, no
new fallback policy to decide. The cost is that a shape change loses the user's setting, which is the
trade this accepts deliberately and which must not be extended to anything durable.

`deserialize`, `serialize` and `defaultValue` must be module-level constants rather than inline literals.
`useLocalStorage` holds them in dependency arrays, and a fresh array literal per render changes identity
and makes the hook churn.

`getInitialValueInEffect` must be set to `false`. It defaults to `true` in `@mantine/hooks` 9.8.3, which
returns the default on first render and the stored value only after an effect — a visible flash of the
wrong columns on every load, and a test that sees the default unless it flushes effects. There is no SSR
in this project, so the default's purpose does not apply.

**Follow-up, falling due in a later release, not this one.** The two existing bare keys
(`recordingReviewJob`, `keeperBatch`) stay as they are in 0.3.10. Bringing them into this namespace means
reading the old key, writing the new one and deleting the old, or an in-flight keeper batch or recording
review becomes untracked in the UI for anyone who upgrades mid-job. That dual read is three lines and a
test per site, and it belongs in an item where it can be tested, not appended to a feature that does not
otherwise touch the duplicates workflow. Until then `preferences.ts` names both as known non-conforming
call sites, so the module does not read as if it is the only use of storage in the app.

## Verification

The behaviour of `useLocalStorage` asserted above was read from the installed package rather than assumed:
`frontend/node_modules/@mantine/hooks/esm/use-local-storage/create-storage.mjs` shows
`getInitialValueInEffect = true` and `sync = true` as defaults, and shows `readStorageValue` returning
`defaultValue` without calling `deserialize` when `getItem` returns `null` — which is why the default must
be a single shared constant. The signature `deserialize?: (value: string | undefined) => T` is from
`create-storage.d.ts` in the same package.

That `@mantine/hooks` 9.8.3 is already a declared dependency was confirmed in
`frontend/package.json`; no dependency is added by this decision. That no runtime schema validator is
present was confirmed from the same file.

The field availability claim was checked against `frontend/src/api.ts`: `CatalogueFile` carries every
field the Metadata, Format and "Audio, measured from the file" groups of
`frontend/src/components/FileDetailDrawer.tsx` display. It carries only `sha256` of that drawer's Identity
group; `tag_versions`, `first_seen_at`, the revision count and the reader version are on `FileDetail`
alone and are not in the list payload. Offering them as columns therefore needs the `/files` response to
carry them, which is backend work outside release 0.3.10 and is raised for the Product Manager rather than
absorbed here. WORK-023's Identity group is SHA-256, path and state.

Untested at the time of writing: that the exhaustiveness check actually fails the build when a field is
added to `CatalogueFile` without a registry entry. The implementer is to confirm it by adding a field,
observing `tsc` fail, and removing it — the mechanism is the whole value of the decision and is worth two
minutes of proof.
