# 0027. Client-side user preferences: one namespaced versioned store, discarded rather than migrated

**Status:** Accepted
**Date:** 2026-12-05
**Deviates from specification:** No — resolves an item the baseline left open.
`TECHNICAL_ARCHITECTURE.md` §10 fixes the UI stack and says nothing about where a user's own display
choices live. [ADR-0001](0001-toolchain-and-runtime-versions.md) governs the dependency this builds on, and
[ADR-0026](0026-a-dom-test-environment-and-an-explicit-media-fake.md) governs where the logic is tested.

**Decision:** One module declares every client-side preference as a descriptor carrying its key, version,
default and validator together, and components read and write a preference only through its hook, which
wraps `useLocalStorage` from the already-declared `@mantine/hooks`. Keys are namespaced and typed by
purpose, the stored value is a versioned envelope, and **no preference is ever migrated between versions** —
a version bump discards every stored value for that key.

**Forced-by:** WORK-023 makes the catalogue's columns configurable and requires the chosen set and order to
survive a refresh and a browser restart. Release planning already decided this is client-side rather than a
server-side per-user store, with the limitation — it does not follow the owner to another browser or device
— accepted and stated. That makes it the project's first persisted client-side *preference*, and whatever it
does will be copied by every preference after it.

**The two existing uses of local storage are not preferences and are not a pattern to copy.** Both are
handles to an in-flight job: bare unnamespaced keys, no version, no validation on read, read once into state
and written by an explicit call at each site. Their failure mode is small — a stale job id produces a
request for a job that no longer exists — and it is a different failure mode from a preference's, because a
preference drives what is *rendered*, so a stored shape the code no longer understands does not produce a
failed request, it produces a broken page.

**Stored shape drifts, and most of the drift is not a version change.** Two cases will happen repeatedly and
neither may break the page: a stored column the code no longer offers, and a field the code has gained since
the value was written. Treating either as a version mismatch would discard a user's whole configuration for
a routine change; treating neither carefully would render an unknown column id as a blank cell. A third
constraint comes from the criteria: the available column set must be driven by what the catalogue actually
holds, so a field the scanner records becomes offerable without a UI change listing it by hand.

**Rejected:**

- Bare keys and ad-hoc reads, as the two existing call sites do — cheapest and consistent with what is
  there, with no answer for stored-shape drift, which is certain. It also leaves every future preference to
  re-decide the same questions, which is the definition of a pattern that drifts.
- A hand-rolled storage hook — full control and no dependency question, rejected on one concrete point: it
  would not react to the browser's `storage` event, so the catalogue open in two tabs would disagree about
  its own columns until a reload. Self-hosting a library browser in two tabs is ordinary use, not an edge
  case.
- A runtime schema validator such as zod or valibot — the validation a preference needs is "an array of
  strings, each one a key the registry knows, deduplicated, non-empty", about ten lines. A dependency whose
  purpose is to express schemas is not justified by one schema, and CONTRIBUTING.md asks for a stated
  requirement before a new dependency. There is none here.
- **A migration chain per preference version** — the one most worth recording, because the instinct runs the
  other way. A migration path is permanent code that must be kept correct for versions nobody is running any
  more, and what it buys for a *preference* is that a user does not have to re-pick their columns once. That
  is not worth it: a preference carries nothing the user cannot see and nothing they cannot re-set in
  seconds. Discarding is the correct migration for a preference and would be the wrong one for anything
  durable — which is why this record is about preferences specifically and **must not be cited for stored
  state that is not one.**

**Consequences:** Later preferences are a descriptor in one module and nothing else — no new key convention
to invent, no new fallback policy to decide. The cost is that a shape change loses the user's setting, which
is the trade this accepts deliberately.

Namespacing matters because local storage is per origin, and a reverse-proxy deployment sharing an origin
with another application is a realistic self-hosted configuration, so a bare key is a collision waiting on
somebody's Portainer setup. A preference's key carries a `pref` segment and anything that is not a
preference uses a different one.

**On read there are four outcomes and three of them are the default:** the key is absent, the JSON does not
parse, the envelope's version is not the one the code expects, or the payload fails validation. The default
must be one exported frozen constant, because the hook reaches it by two different paths — deserialisation
runs only when a stored string exists, and an absent key returns the default directly — and two spellings of
the default would differ eventually.

**Within a version, drift is absorbed and is not a version event.** The payload is the user's chosen list
stated positively, an ordered list of column ids, never a diff against the default. On read, an id the
registry no longer knows is dropped and the rest are kept; an id the registry knows that the list does not
mention is simply not shown, because the user did not choose it. Storing the inverse would silently surface
every field added later, which is a worse default than not showing it. If dropping unknown ids leaves the
list empty, the default is used.

**The minimum retained column is Title**, because its cell already falls back to the file's path when the
title is null and it is therefore the only column that always identifies the row; artist can be null and
renders as an em dash.

**The offerable set is enforced by the type system rather than derived at runtime.** A column needs a human
label, a width, a formatter, the CAT-04 treatment for a value that is unavailable, not applicable, not
analysed or malformed, and where relevant the codec context
[ADR-0015](0015-bitrate-is-not-comparable-across-codecs.md) requires — none of which exists in the payload
or can be derived from it, so the registry is a written list and there is no honest way around that. What
the criterion asks for is obtained instead by keying the registry on the API payload's own field names and
requiring it to be exhaustive over them, minus a named exclusion set. Adding a field to the payload type —
which is what happens when the scanner records something new and the API returns it — then fails the type
check until the registry says how to show it, and the verify target runs it. A field becomes offerable by
being added to the payload, and CI refuses the commit that forgets to say how. The exclusion set is a named
constant with a reason per entry rather than an inline filter, or the exhaustiveness check means nothing:
the parse error is excluded as unbounded real-world text
([ADR-0012](0012-real-world-text-is-not-storable-text.md)) belonging in the detail drawer, where the State
column already carries the parse status, and the revision id and playability are excluded as mechanism
rather than properties of the file.

**A preference never enters a server request or a query key** — not part of the files filter, not part of
the query key, not part of the frozen-selection request. This is what makes "hiding a column never narrows a
query" structural rather than remembered: the client asks for the same rows whatever it shows, so
pagination, cross-page selection scope and exact counts cannot move when a column does. For the same reason
no table or page may be keyed on its column configuration, since a key derived from the column list
remounts the subtree and resets the selection state that lives in it.

**The logic is tested without a DOM; only the round trip needs one.** Per ADR-0026 the envelope parse, the
version check, the unknown-id drop, the empty-list fallback and the corrupt-JSON fallback are pure functions
over a string, exported and tested in the default environment. The one assertion that genuinely needs a DOM
— a value written, the tree unmounted and remounted, the value still there — opts into jsdom in its own
file.

Two hook settings are not free choices. The serialise and deserialise functions and the default must be
module-level constants rather than inline literals, because the hook holds them in dependency arrays and a
fresh literal per render changes identity and makes the hook churn. And initial-value-in-effect must be
turned off: it defaults to on, returning the default on first render and the stored value only after an
effect, which is a visible flash of the wrong columns on every load and a test that sees the default unless
it flushes effects. There is no SSR in this project, so the default's purpose does not apply.

**Follow-up, falling due in a later release, not this one.** The two existing bare keys stay as they are in
0.3.10. Bringing them into this namespace means reading the old key, writing the new one and deleting the
old, or an in-flight keeper batch or recording review becomes untracked in the UI for anyone who upgrades
mid-job. That dual read is three lines and a test per site, and it belongs in an item where it can be
tested, not appended to a feature that does not otherwise touch the duplicates workflow. Until then the
preferences module names both as known non-conforming call sites, so it does not read as if it is the only
use of storage in the app.

**Verification:** The hook's behaviour asserted above was read from the installed package rather than
assumed: its storage factory shows initial-value-in-effect and cross-tab sync both defaulting to on, and
shows the read path returning the default *without* calling deserialisation when the item is absent — which
is why the default must be a single shared constant. The signature of the deserialiser was read from the
same package's type declarations. That `@mantine/hooks` 9.8.3 is already a declared dependency was confirmed
from `frontend/package.json`, so no dependency is added by this decision, and that no runtime schema
validator is present was confirmed from the same file.

The field availability claim was checked against the API types: the list payload carries every field the
Metadata, Format and measured-audio groups of the detail drawer display, but only the content hash of that
drawer's Identity group — the tag versions, first-seen date, revision count and reader version are on the
detail type alone and are not in the list payload. Offering them as columns therefore needs the files
response to carry them, which is backend work outside release 0.3.10 and is raised for the Product Manager
rather than absorbed here. WORK-023's Identity group is the content hash, the path and the state.

**Not verified at the time of writing:** that the exhaustiveness check actually fails the build when a field
is added to the payload type without a registry entry. The implementer is to confirm it by adding a field,
observing the type check fail, and removing it — the mechanism is the whole value of the decision and is
worth two minutes of proof.
