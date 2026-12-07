# 0026. A DOM test environment, opted into per file, and an explicit media fake

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — the position this revisits was recorded in `frontend/vitest.config.ts`
and a test comment, not in the specifications. §11 requires frontend tests and an E2E suite without naming a
mechanism, and [ADR-0001](0001-toolchain-and-runtime-versions.md) governs how the two new development
dependencies are pinned.
**Decides two things together:** the test environment and the shape of the media fake. They are one record
because the environment choice is nearly forced and the fake is not, and the fake is only needed *because*
of what the environment does not implement.

**Decision:** `jsdom` and `@testing-library/react` are added as exactly pinned development dependencies, but
`node` stays the default environment and a DOM is opted into per file. Pure logic is extracted into
framework-free modules and tested without a DOM — mandatorily, not as a preference. Playback is tested
through one shared media fake that drives the real element with real events, emits what a browser emits in
the order a browser emits it, does nothing on its own, and is installed and removed explicitly.

**Forced-by:** The config set `environment: 'node'` on a stated position: component tests need a DOM and a
testing library, neither declared, and adding one is an architectural decision rather than a side effect of
wiring up a test runner. That was right when the only component under test was a badge whose requirement is
fully expressed in static markup, and this is the decision it reserved. Release 0.3.5's four remaining
frontend items have approved criteria that static markup cannot express: that the audio element "is not
remounted" across navigation and that media states are "driven by real media events, never by a timer"; that
activating a control does not navigate, change row selection or toggle a checkbox, and is keyboard operable
with accessible labels; advance-on-end, the visible skip of an unplayable item, and termination rather than
looping; and click-to-seek, drag-to-seek, the pending and failure fallbacks, with no interval timer driving
the display.

**One criterion settles the environment question by itself.** "The audio element is not remounted" is a
statement about React's reconciliation and about the identity of a DOM node across renders, and there is no
way to assert it without mounting: static rendering returns a string, so there is no node to compare, and
the failure mode the criterion exists to catch — someone placing the player inside a route instead of above
it — is exactly a tree-structure fact that only mounting reveals.

**The fake is the part that is not forced, and it matters more.** jsdom does not implement playback: `play`
is unimplemented, `currentTime` does not advance, and no media event fires on its own. So a DOM alone
satisfies none of the criteria. Whatever stands in for a media element becomes the shape of every playback
test this project ever writes, and a fake that is tidier than a browser is worse than no test — the suite
passes and the player breaks in Chrome.

**Rejected:**

- Keep `node` and test playback as an extracted state machine — genuinely right for a large part of the
  work, and part 3 below adopts that part. It cannot satisfy the remount criterion, and it cannot
  distinguish "driven by real media events" from "driven by a timer", because both reduce to the same state
  transitions once the events are abstracted away. Chosen alone it would convert the two criteria that
  describe a real regression risk into criteria about a module that cannot exhibit that risk.
- `jsdom` with a project-owned mount helper — technically available in about forty lines, and weaker where
  it matters: testing "keyboard operable with accessible labels" means querying by role and accessible name,
  which means computing accessible names, which is not something to hand-roll, and querying an aria-label
  attribute directly is a proxy that passes when the label is wrong. The helper would also own correct `act`
  wrapping under concurrent React and cleanup between tests, and both failure modes are intermittent — the
  kind of flake that teaches people to re-run rather than to read.
- Vitest browser mode with Playwright — the most faithful and the wrong tool: browser binaries in CI for
  unit tests, far slower, and making `currentTime` advance requires serving real audio and waiting on it,
  which makes the tests timing-dependent, the opposite of what these criteria need. §11 already reserves
  Playwright for E2E journeys, and that is where a real media element belongs if one is ever needed.
- Verify these criteria by the owner's manual pass — honest if recorded honestly and legitimate for a
  one-off, but here it is roughly a dozen criteria across four items covering every state transition of the
  thing the release exists to add. A release whose playback behaviour is verified only by hand is one whose
  playback regressions are found by the owner months later as "the player stopped working at some point".
- `happy-dom` instead of `jsdom` — lighter and faster, and it does not win on the thing that matters,
  because neither implements media playback so both need the same fake. jsdom is the more complete and more
  widely exercised, the testing library is validated against it, and its gaps are loudly documented, where
  "Not implemented: HTMLMediaElement.prototype.play" is a better failure than a silent no-op. It is a
  reversible choice: nothing in a test should depend on which DOM implements it, so a later swap is one
  config line and one dependency.
- `@testing-library/jest-dom` — its custom matchers are convenience, and a smaller surface is worth more
  here than terser assertions.
- `@testing-library/user-event`, for now — its main value is faithful click and keyboard sequences, and the
  drag case needs manual pointer-event dispatch and a pointer-capture stub whatever we do, because jsdom
  implements neither. The signal that it should be added is tests hand-assembling multi-step keyboard
  sequences; that is a smaller decision than this one and needs no record of its own if this reasoning
  still holds.

**Consequences:** Four items and roughly a dozen criteria become testable, including every one that
describes a real regression risk in what this release ships. The frontend suite now has two layers with a
stated rule for which is which — logic without a DOM by default, a DOM where the requirement is about the
DOM — and §11 is updated to record it. The suite gets slower in the files that opt in, which is a small
price at this size, and if it stops being small the DOM swap is cheap by construction.

**The dependencies are development-only, so the shipped bundle is unaffected and the argument this project
uses against new runtime dependencies does not transfer.** That argument is about what executes on the
owner's hardware and what has to be licence-reviewed and distributed; a package that only ever runs in CI
and on a developer's machine is not that. It should not be borrowed to resist this, and equally this is no
precedent for a runtime dependency. Both are pinned exactly, with no caret, per ADR-0001's instruction to
pin after compatibility testing. The testing library creates a peer relationship with React, so every
future React upgrade has one more compatibility check — ADR-0001's practice already covers it, so this adds
a package to that list rather than a new kind of risk.

**Keeping `node` as the default is the part most likely to be "simplified" later.** Flipping the global
default would be one character less work and would quietly remove the pressure that keeps logic testable
without a DOM. With `node` as the default, every DOM test states that it needs one, and a reviewer seeing
that line on a test of pure logic has a question to ask. The existing comment in the config should be
rewritten to say this rather than deleted, since the position it records is still the default and this
record is what changed about it.

**Extraction is mandatory, not a suggestion.** The queue and its semantics — append, advance on end, stop
when empty, skip an unplayable entry, terminate rather than loop when every entry is unplayable, and the
bounded history including what "previous" does partway through a track — belong in framework-free modules
with `node` tests, as do the mapping between a waveform bucket, a fraction of the width and a time, the
decoding of the envelope payload and its three-state response, and any reduction of media events to a
display state. A mounted test is not an acceptable substitute for any of them: a pure function is a better
place to pin the bounded-history rules than a rendered component, because the test says what the rule is
instead of how to provoke it. Mounted tests are for what is genuinely about the DOM — node identity across
navigation, event wiring, side effects of activation, and focus and accessible names.

**The media fake's four rules, each because the opposite produces a green suite and a broken player.** It
drives the real element through real events rather than calling into the component, because a fake that
bypassed the element would let a timer-driven implementation pass the criterion saying it must not be one.
It emits what a browser emits in the order a browser emits it — a tidier sequence than a browser's is the
single most likely way for these tests to be worthless. Nothing happens on its own: the fake has no
internal timer and never advances `currentTime` by itself, which is what makes the "no interval timer"
criterion assertable at all, because if neither the component nor the fake owns a timer then a timer that
exists is the component's. And it is installed and removed explicitly, because the runner's mock
restoration does not undo a raw property definition on the media prototype, so the teardown has to be
written and has to be proved — by descriptor identity rather than by behaviour, with a second install while
one is live throwing, so a missing uninstall is a loud failure instead of a nested stub nobody can see.

**Where an example in this record and the specification disagree, the specification wins and this document
is wrong.** That is not a disclaimer; it is the rule. The fake's own tests are its specification, and they
are the thing to read before changing it.

**Correction, 2026-12-02.** Two things above were wrong as first written, both found by test-engineer while
building the fake, and both reported rather than quietly followed — which is the right precedence and the
reason they were caught.

The seek sequence was given as `seeking`, `seeked`, `timeupdate`. The specification's seek algorithm fires
`timeupdate` *before* `seeked`, and the implementation follows the specification with a test asserting that
order. This mattered more than a typo: anyone comparing the fake with this document would have found a
discrepancy, concluded the fake was wrong, and "corrected" it into being less faithful than a browser —
defeating the very rule the example was illustrating, in a change that would have passed review *because*
it made code agree with a decision record. Hence the precedence now stated above the correction.

The install rule's justification claimed a stub would leak into every later file in the same worker. That is
not reachable here: test-engineer tested it by deliberately skipping the uninstall and running with
isolation off and a single worker, and the next file still saw a pristine prototype, because the runner
re-creates the jsdom globals per file regardless. The rule stands, on the better grounds it supplied —
within-file visibility, and not coupling a teardown's correctness to an isolation setting CI or a developer
can change — and its two guarantees are stronger than the argument they replace. A rule defended by a harm
that turns out to be fictional is a rule somebody deletes the day they discover it is fictional, which is
why this is corrected rather than left alone.

The distinction between calling `play()` with and without buffered data — `play` then `playing` where there
is enough data, `play` then `waiting` where there is not, with `playing` only once data arrives — is
test-engineer's elaboration rather than a contradiction, and it is part of the pattern. It is what makes
"loading, buffering, playing, paused, ended and error states each render distinctly" testable at all, so it
should not be flattened back to one sequence for tidiness.

**What "no interval timer drives the display" means**, settled here because frontend-developer and
test-engineer would otherwise read it differently and the disagreement would surface as a rejected
implementation. Forbidden: a timer that advances the displayed position by arithmetic, inventing progress
independently of the element — the regression the criterion exists to catch, and what drifts out of sync the
moment playback stalls, buffers or is seeked. Permitted: reading the element's `currentTime` on `timeupdate`,
and an animation-frame loop that *reads* `currentTime` while playing in order to move the marker more
smoothly than `timeupdate`'s roughly four-times-a-second cadence, since the source of truth is still the
element, which is what the criterion's companion clause asks for. The assertion is therefore that the
displayed position never changes unless the element's `currentTime` changed: install fake timers, advance
them, assert the rendered position is unchanged, then move `currentTime`, emit `timeupdate`, and assert it
moved.

Two things are left deliberately alone. The badge's static-markup test stays as it is, because static markup
is the right test for what it asserts and this is not a licence to rewrite passing tests against a new
mechanism. And **a criterion may need rewording, which is not this role's to change:** the "no interval
timer" criterion is satisfied as written, but the permitted animation-frame case is arguably excluded by a
literal reading of it. If the owner or Product Manager reads it that way, it is the criterion that should be
narrowed to "no timer invents progress independently of the element", not the implementation that should
give up smooth position updates. Reported rather than acted on.

**Verification:** Read from the installed toolchain on 2026-12-02 — `vitest 5.1.2`, `react 19.3.1`,
`react-dom 19.3.1` — rather than recalled, because three of these claims decide between the options above.
Vitest's built-in environments are exactly node, jsdom, happy-dom and edge-runtime, and each needs its
package installed: there is no bundled DOM, so this is genuinely a new dependency and not a configuration
flag. The per-file opt-in works and `node` remains the default for files that do not use it, read from the
runner's own docblock detection and its fallback to the project config, so part 2 rests on a mechanism that
was read rather than assumed. The timer-count and advance-to-next-frame helpers both exist in this version,
so the assertions above are available without anything further. React 19.3.1 exports `act` from `react`
itself, which is what made the hand-rolled mount helper real enough to be weighed rather than dismissed. And
none of the candidate packages was present even transitively, so nothing here was already paid for.

**Settled at install, 2026-12-02**, and recorded because this record deliberately named no version until one
had been installed and run: `jsdom 31.0.1` and `@testing-library/react 16.3.3`, both pinned exactly, the
latter declaring a peer range that accepts React 19.3.1. The `node` default is preserved with the per-file
opt-in working, and the shared fake carries eleven tests of its own.

**Not verified:** that jsdom's gaps are limited to what the fake stubs. Playback, `currentTime` and
spontaneous media events are known absent, and pointer capture is expected to be absent and named above.
Anything further surfaces as a "Not implemented" message on first use, which is a discoverable failure
rather than a silent one, and the fake grows to cover it.
