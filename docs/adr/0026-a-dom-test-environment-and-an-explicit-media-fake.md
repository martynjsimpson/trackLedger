# 0026. A DOM test environment, opted into per file, and an explicit media fake

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — the position this revisits was recorded in
`frontend/vitest.config.ts` and a test comment, not in the specifications.
`TECHNICAL_ARCHITECTURE.md` §11 requires frontend tests and an E2E suite without naming a mechanism, and
[ADR-0001](0001-toolchain-and-runtime-versions.md) governs how the two new development dependencies are
pinned.

## Context

`frontend/vitest.config.ts` sets `environment: 'node'` and states why:

> No DOM. Component tests need jsdom and a testing library, neither of which is a declared dependency,
> and adding one is an architectural decision rather than a side effect of wiring up a test runner.

`tests/components/StateBadge.test.tsx` repeats the reasoning and renders through
`renderToStaticMarkup`. That was the right call when the only component under test was a badge whose
requirement — a text label and a distinct glyph for every state, never colour alone — is fully expressed
in static markup. It is a deliberate standing position, and this decision is the one it reserved.

Release 0.3.5's four remaining frontend items have approved criteria that static markup cannot express:

| Item | Criterion that needs a DOM |
|---|---|
| WORK-002 | the audio element "is not remounted" across navigation; media states "driven by real media events, never by a timer"; playback state cleared on every route out of a session |
| WORK-003 | activating a control "does not navigate, does not change row selection, and does not toggle a checkbox"; keyboard operable with accessible labels |
| WORK-004 | advance-on-end, the visible skip of an unplayable item, termination rather than looping |
| WORK-006 | click-to-seek, drag-to-seek, the pending and failure fallbacks, "no interval timer drives the display" |

Two things make this more than a test-runner question, and the second is the one that will outlive the
release.

**The environment choice is nearly forced; the media fake is not.** jsdom does not implement playback.
`HTMLMediaElement.prototype.play` is unimplemented, `currentTime` does not advance, and no media event
fires on its own. So a DOM alone satisfies none of the criteria above. Whatever stands in for a media
element becomes the shape of every playback test this project ever writes, and a fake that is tidier than
a browser is worse than no test: the suite passes and the player breaks in Chrome.

**One criterion settles the environment question by itself.** "The audio element is not remounted" is a
statement about React's reconciliation and about the identity of a DOM node across renders. There is no
way to assert it without mounting. The coordinator's doubt here was correct and it is worth being precise
about why: `renderToStaticMarkup` returns a string, so there is no node to compare, and the failure mode
the criterion exists to catch — someone placing the player inside a route instead of above it — is
exactly a tree-structure fact that only mounting reveals.

## Options considered

### Option A — keep `environment: 'node'` and test playback as an extracted state machine

Pull the logic out of the components into framework-free modules and test them without rendering. The
cheapest option, and it fits the project's existing stance.

It is genuinely right for a large part of the work, and the decision below adopts that part. WORK-004's
queue semantics — advance on end, skip an unplayable item visibly, terminate rather than loop, bounded
history — are pure functions over a list and a cursor. So is the bucket-to-time mapping WORK-006 seeks
with, and so is decoding the envelope payload.

It cannot satisfy the remount criterion, as above, and it cannot distinguish "driven by real media
events" from "driven by a timer", because both reduce to the same state transitions once the events are
abstracted away. Chosen alone, it would convert the two criteria that describe a real regression risk
into criteria about a module that cannot exhibit that risk.

### Option B — `jsdom` only, with a project-owned `mount()` helper

Technically available: React 19.3.1 exports `act` from `react` itself and `react-dom/client` provides
`createRoot`, so roughly forty lines gets a mount helper. One new dependency instead of two.

It is weaker where it matters. WORK-003 requires controls that are "keyboard operable with accessible
labels", and the way to test that is to query by role and accessible name — which means computing
accessible names, which is not something to hand-roll. Querying `[aria-label="Play"]` with
`querySelector` is a proxy that passes when the label is wrong. The helper would also own correct `act()`
wrapping under concurrent React and cleanup between tests, and both failure modes are intermittent,
which is the kind of test flake that teaches people to re-run rather than to read.

### Option C — `jsdom` plus `@testing-library/react`

Two new development dependencies. Mounting, role and accessible-name queries, correct `act()` handling
and cleanup between tests, and a shape a later reader recognises.

### Option D — Vitest browser mode with Playwright

Vitest 5 has a browser mode, and a real browser genuinely implements `HTMLMediaElement`: `play()`
resolves, `currentTime` advances, media events fire.

It is the wrong tool even though it is the most faithful. It puts browser binaries in CI for unit tests,
it is far slower, and making `currentTime` advance requires serving real audio and waiting on it — which
makes the tests timing-dependent, the opposite of what these criteria need. §11 already reserves
Playwright for E2E journeys, and that is where a real media element belongs if one is ever needed.

### Option E — verify these criteria by the owner's manual pass

Honest if recorded honestly, and legitimate for a one-off. Here it would mean roughly a dozen criteria
across four items, covering every state transition of the thing the release exists to add. A release
whose playback behaviour is verified only by hand is one whose playback regressions are found by the
owner, months later, as "the player stopped working at some point".

### On `happy-dom` instead of `jsdom`

Lighter and faster, and a legitimate choice in general. It does not win here on the thing that matters,
because neither implements `HTMLMediaElement` playback, so both need the same fake. jsdom is the more
complete and more widely exercised of the two, `@testing-library/react` is validated against it, and its
gaps are loudly documented — "Not implemented: HTMLMediaElement.prototype.play" is a better failure than
a silent no-op. It is also a reversible choice: nothing in a test should depend on which DOM implements
it, so a later swap is one config line and one dependency.

## Decision

**Option C, with Option A's good half made mandatory rather than optional.** Five parts.

### 1. Two development dependencies, exactly pinned

`jsdom` and `@testing-library/react`, both in `devDependencies`.

**They are development-only, so the shipped bundle is unaffected, and the argument this project uses
against new runtime dependencies does not transfer.** That argument is about what executes on the owner's
hardware and what has to be licence-reviewed and distributed; a package that only ever runs in CI and on
a developer's machine is not that. It should not be borrowed to resist this, and equally this decision is
no precedent for a runtime dependency.

Pinned exactly, with no caret, matching every other entry in `package.json` and ADR-0001's instruction to
pin after compatibility testing rather than assume the latest version works. Two things must be confirmed
at install rather than assumed: that the chosen `@testing-library/react` declares a peer range accepting
React 19.3.1, and that `npm ci` and `make verify` both pass with the lockfile updated — CI runs
`npm ci`, which fails if `package.json` and the lockfile disagree.

`@testing-library/jest-dom` is **not** added. Its custom matchers are convenience; Vitest's own `expect`
with explicit assertions is enough, and a smaller surface is worth more here than terser assertions.
`@testing-library/user-event` is **not** added now either: its main value is faithful click and keyboard
sequences, and the drag case needs manual pointer-event dispatch and a `setPointerCapture` stub whatever
we do, because jsdom implements neither. The signal that it should be added is tests hand-assembling
multi-step keyboard sequences; that is a smaller decision than this one and does not need its own ADR if
this reasoning still holds.

### 2. `node` stays the default; a DOM is opted into per file

`vitest.config.ts` keeps `environment: 'node'`. A test that needs a DOM declares it at the top of the
file:

```ts
// @vitest-environment jsdom
```

This is deliberate and it is the part most likely to be "simplified" later. Flipping the global default
to `jsdom` would be one character less work and would quietly remove the pressure that keeps logic
testable without a DOM. Keeping `node` as the default means every DOM test states that it needs one, and
a reviewer seeing that line on a test of pure logic has a question to ask. The existing comment in
`vitest.config.ts` should be rewritten to say this rather than deleted — the position it records is still
the default, and this ADR is what changed about it.

### 3. Pure logic is extracted, and is tested without a DOM

Not a suggestion. The following belong in framework-free modules with `node` tests, and a mounted test is
not an acceptable substitute for any of them:

- the queue and its semantics: append, advance on end, stop when empty, skip an unplayable entry,
  terminate rather than loop when every entry is unplayable, and the bounded history including what
  "previous" does partway through a track;
- the mapping between a waveform bucket, a fraction of the width and a time;
- decoding the envelope payload, and the three-state envelope response;
- any reduction of media events to a display state.

A pure function is a better place to pin the bounded-history rules than a rendered component, because the
test says what the rule is instead of how to provoke it. Mounted tests are then for the things that are
genuinely about the DOM: node identity across navigation, event wiring, side effects of activation, and
focus and accessible names.

### 4. The media fake is explicit, browser-faithful, and shared

This is the cross-cutting pattern, and it matters more than the environment. One shared helper — test-engineer
owns the location; `frontend/tests/support/media.ts` is the obvious one — providing a prototype-level stub
for what jsdom does not implement (`play`, `pause`, `load`, and writable `currentTime`, `duration`,
`paused`, `buffered`) and, per mounted element, a controller with explicit transitions.

Four rules, each because the opposite produces a green suite and a broken player:

- **It drives the real element through real events.** `el.dispatchEvent(new Event('playing'))`, not a
  call into the component. A fake that bypasses the element would let a timer-driven implementation pass
  the criterion that says it must not be one.
- **It emits what a browser emits, in the order a browser emits it.** A seek produces `seeking`, then
  `timeupdate`, then `seeked` — the seek algorithm sets `seeking` to false, fires `timeupdate`, and fires
  `seeked` last. `play()` on media with enough data produces `play` then `playing`; `play()` without data
  produces `play` then `waiting`, with `playing` only once data arrives. Reaching the end produces
  `timeupdate` then `ended`. A tidier sequence than a browser's is the single most likely way for these
  tests to be worthless.

  **Where an example here and the specification disagree, the specification wins and this document is
  wrong.** That is not a disclaimer; it is the rule, and the sequences above are an illustration of it.
  The fake's own tests are its specification, and they are the thing to read before changing it.
- **Nothing happens on its own.** The fake has no internal timer and never advances `currentTime` by
  itself; the test says when time moves. This is what makes the "no interval timer" criterion assertable
  at all: if neither the component nor the fake owns a timer, then a timer that exists is the
  component's.
- **It is installed and removed explicitly.** `restoreMocks: true` restores `vi.spyOn` mocks; it does not
  undo a raw `Object.defineProperty` on `HTMLMediaElement.prototype`, so the teardown has to be written
  and has to be proved. Within one file a stub left installed is visible to every later test in it. Across
  files it is not, in this configuration — see the correction below — and the rule does not rest on that:
  it rests on not coupling the correctness of a teardown to a runner isolation setting that CI or a
  developer can change. Prove the teardown by descriptor identity rather than by behaviour, and make a
  second install while one is live throw, so a missing `uninstall` is a loud failure instead of a nested
  stub nobody can see.

**Correction, 2026-12-02.** Two things in this section were wrong as first written, both found by
test-engineer while building the fake, and both reported rather than quietly followed — which is the
right precedence and the reason they were caught.

The seek sequence read `seeking`, `seeked`, `timeupdate`. The specification's seek algorithm fires
`timeupdate` *before* `seeked`, and the implementation follows the specification with a test asserting
that order. This mattered more than a typo: anyone comparing the fake with this document would have found
a discrepancy, concluded the fake was wrong, and "corrected" it into being less faithful than a browser —
defeating the very rule the example was illustrating, in a change that would have passed review *because*
it made code agree with a decision record. Hence the precedence now stated above the correction.

Rule 4's justification claimed a stub would leak "into every later file in the same worker". That is not
reachable here: test-engineer tested it by deliberately skipping `uninstall()` and running with
`--no-isolate --maxWorkers=1`, and the next file still saw a pristine prototype, because Vitest
re-creates the jsdom globals per file regardless. The rule stands, on the better grounds it supplied —
within-file visibility, and not making a teardown's correctness depend on an isolation setting — and its
two guarantees, descriptor-identity teardown and a throwing double-install, are stronger than the
argument they replace. A rule defended by a harm that turns out to be fictional is a rule somebody
deletes the day they discover it is fictional, which is why this is corrected rather than left alone.

The distinction between `play()` with and without buffered data is test-engineer's elaboration, not a
contradiction of the original text, and it is now part of the pattern above. It is what makes WORK-002's
"loading, buffering, playing, paused, ended and error states each render distinctly" testable at all, so
it should not be flattened back to one sequence for tidiness.

### 5. What "no interval timer drives the display" means

This needs settling now, because frontend-developer and test-engineer will otherwise read it differently
and the disagreement will surface as a rejected implementation.

- **Forbidden:** a `setInterval` or `setTimeout` that advances the displayed position by arithmetic —
  inventing progress independently of the element. That is the regression the criterion exists to catch,
  and it is what drifts out of sync the moment playback stalls, buffers or is seeked.
- **Permitted:** reading `audio.currentTime` on `timeupdate`, and a `requestAnimationFrame` loop that
  *reads* `currentTime` while playing in order to move the position marker more smoothly than
  `timeupdate`'s roughly four-times-a-second cadence. The source of truth is still the element, which is
  what the criterion's companion clause — "driven by media events and currentTime" — asks for.
- **The assertion** is therefore that the displayed position never changes unless the element's
  `currentTime` changed: install fake timers, advance them, assert the rendered position is unchanged;
  then move `currentTime` and emit `timeupdate`, and assert it moved. `vi.getTimerCount()` is a useful
  additional check for the interval case specifically, and `vi.advanceTimersToNextFrame()` exists for
  exercising a rAF loop deliberately.

## Consequences

- Four items and roughly a dozen criteria become testable, including every one that describes a real
  regression risk in the thing this release ships.
- The frontend test suite now has two layers with a stated rule for which is which: logic without a DOM
  by default, a DOM where the requirement is about the DOM. §11 updated to record it.
- The suite gets slower, in the files that opt in. That is the price and it is small at this size; if it
  ever stops being small, `happy-dom` is the swap and it is cheap by construction.
- A standing position changed. The comment in `vitest.config.ts` and the one in `StateBadge.test.tsx`
  both need rewriting to point here rather than being left to contradict the dependency list — that is a
  frontend-developer and test-engineer change, and leaving them stale would make the next person
  re-litigate this.
- `@testing-library/react` creates a peer relationship with React, so every future React upgrade has one
  more compatibility check. ADR-0001's practice of pinning after testing already covers it; this adds a
  package to that list rather than a new kind of risk.
- `StateBadge.test.tsx` is left alone. Static markup is the right test for what it asserts, and this
  decision is not a licence to rewrite passing tests against a new mechanism.
- **A criterion may need rewording, which is not mine to change.** WORK-006's "a test asserts no interval
  timer drives the display" is satisfied by part 5 above as written, but part 5's permitted case — a rAF
  loop reading `currentTime` — is arguably excluded by a literal reading of the criterion. If the owner
  or Product Manager reads it that way, it is the criterion that should be narrowed to "no timer invents
  progress independently of the element", not the implementation that should give up smooth position
  updates. Reported rather than acted on.

## Verification

Read from the installed toolchain on 2026-12-02 — `vitest 5.1.2`, `react 19.3.1`, `react-dom 19.3.1` —
rather than recalled, because three of these claims decide between the options above:

- **Vitest 5.1.2's built-in environments are exactly `"node" | "jsdom" | "happy-dom" | "edge-runtime"`,
  and each needs its package installed.** The type is `BuiltinEnvironment`, and `getEnvPackageName` maps
  `jsdom` to the `jsdom` package and `happy-dom` to `happy-dom`. There is no bundled DOM, so this is
  genuinely a new dependency and not a configuration flag.
- **The per-file opt-in works, and `node` remains the default for files that do not use it.**
  `detectCodeBlock` matches `/@(?:vitest|jest)-environment\s+([\w-]+)\b/` against the file's contents,
  and `getSpecificationDocblock` falls back to `spec.project.config.environment || "node"`. So part 2 of
  the decision rests on a mechanism that was read, not assumed.
- **`vi.getTimerCount()` exists** in this version ("Get the number of waiting timers"), alongside
  `vi.advanceTimersToNextFrame()`. Part 5's assertions are available without anything further.
- **React 19.3.1 exports `act` from `react` itself**, and `react-dom` still exports `./client`,
  `./server` and `./test-utils`. This is what made Option B real enough to be weighed rather than
  dismissed.
- **None of the candidate packages is present, even transitively.** `jsdom`, `happy-dom`,
  `@testing-library/react`, `@testing-library/dom`, `@testing-library/user-event` and `playwright` are
  all absent from `node_modules`, so nothing here is already paid for.

**Settled at install, 2026-12-02**, and recorded here because this ADR deliberately named no version
until one had been installed and run: `jsdom 31.0.1` and `@testing-library/react 16.3.3`, both pinned
exactly. The latter declares `react: "^18.0.0 || ^19.0.0"`, so React 19.3.1 is within its peer range. The
`environment: 'node'` default is preserved with the per-file opt-in working, and the shared fake carries
eleven tests of its own.

**Not verified here:**

- That jsdom's gaps are limited to what part 4 stubs. `play`, `currentTime` and spontaneous media events
  are known absent; `setPointerCapture` is expected to be absent and is named above. Anything further
  surfaces as a "Not implemented" message on first use, which is a discoverable failure rather than a
  silent one, and the fake grows to cover it.
