# 0028. The theme is a shared module, and an app-wide component override is bounded to the defect it answers

**Status:** Accepted
**Date:** 2026-12-05
**Deviates from specification:** No — resolves an item the baseline left open.
`TECHNICAL_ARCHITECTURE.md` §10 fixes Mantine, dark mode only and "layout and visual styling delegated to
implementation" without saying how an app-wide visual rule is expressed or how it is proved.
[ADR-0026](0026-a-dom-test-environment-and-an-explicit-media-fake.md) states the guarantee this protects.

## Context

Release 0.3.10's WORK-036 requires that every badge in the application renders its whole label at 1440,
1024, 768 and 390 pixels, and that no table's row height increases as a result. There are 28 badges across
nine files; the frontend has no stylesheets of its own; and the clipping comes from Mantine's own `Badge`,
whose label sets `white-space: nowrap` with hidden overflow and an ellipsis while its root caps at
`max-width: 100%` inside a narrow flex parent. Release planning already decided the answer is given once
in the central theme in `frontend/src/main.tsx` rather than at the 28 call sites.

That theme currently overrides two components, `Drawer` and `Modal`, and both overrides are structural —
a footer offset. WORK-036 would be the first override that changes how a component *looks* everywhere,
including in places nobody has looked at since they were written. Two questions follow, and neither is
answered by "put it in the theme".

**What may an app-wide override change?** The blast radius is the point of the instrument and also its
hazard. An override that fixes clipping is what was asked for; an override that quietly resizes every
badge in the app is a visual regression in eight files that nothing in this release looks at.

**How is an app-wide override proved?** `frontend/tests/support/app.tsx:83` mounts
`<MantineProvider forceColorScheme="dark">` with **no `theme` prop**, while `frontend/src/main.tsx:47`
mounts the same provider *with* the theme. The harness's own docstring says its provider stack matches
`main.tsx`; it does not. So no test has ever exercised the `Drawer` or `Modal` overrides, and more
seriously, a WORK-036 test written through `renderApp` would render badges against unmodified Mantine
defaults and could still pass — because an assertion on text content passes whether or not the text is
visually clipped. That is a green suite over a broken interface, which is the failure ADR-0026 was written
about.

There is a third trap specific to this item. `StateBadge` already sets
`aria-label={`Status: ${label}`}` (`frontend/src/components/StateBadge.tsx:25`), so the full label reaches
a screen reader whatever happens visually. ADR-0026's guarantee is not about the accessible name: its
stated reason is that "a state survives into a pasted screenshot", and a screenshot carries only pixels.
An implementer who asserts on the accessible name will believe the guarantee is met when it is not.

## Options considered

### Option A — fix the 28 call sites

Rejected by release planning and correctly: 28 chances to miss one, 28 chances to drift, and a 29th badge
added next month gets it wrong by default.

### Option B — a global stylesheet rule on text wrapping

Rejected. It would reach everything, including the sortable column header's deliberate
`white-space: nowrap`, and it would put the first stylesheet into a frontend that has none — a new
mechanism to maintain alongside the theme that already exists for this purpose.

### Option C — `Badge.extend` with `defaultProps`

Rejected as the instrument. A `defaultProps` change (a larger `size`, say) applies to every badge that
does not set the prop itself and leaves alone every badge that does — so the catalogue's explicit
`size="xs"` and `size="sm"` badges diverge from the rest, and the divergence is invisible at the call
sites. An override whose effect depends on which call sites happen to be explicit is not an app-wide
guarantee.

### Option D — `Badge.extend` with `styles`, bounded to the properties that cause the clipping

Chosen. The instrument reaches every badge, which is what the requirement asks for, and the bound is what
keeps it from reaching anything else.

## Decision

**The theme moves out of `main.tsx` into `frontend/src/theme.ts` and is exported.** `main.tsx` imports it.
`frontend/tests/support/app.tsx` imports the same object and passes it to its `MantineProvider`. A
theme-level guarantee that the tests do not render is not a guarantee, and one object imported twice is the
only arrangement in which the two cannot drift. This is a change in two ownerships — `frontend/` and
`frontend/tests/` — and must be made in that order, or the WORK-036 tests prove nothing.

**An app-wide component override may change only the properties of the defect it answers.** For WORK-036
that is the label's `white-space`, `overflow` and `text-overflow`, and the root's `max-width`, `height`,
`padding` and shrink behaviour where accommodating the label requires it. It may not change colour,
variant, radius, font family, font size or font weight, and it may not set `defaultProps`. The bound is
stated as a list because it is then checkable by reading the `extend` call, which is the only review a
theme change realistically gets.

**Wrapping is not the mechanism.** The two criteria determine this between them rather than leaving it
open. Letting the label wrap gives the full label and a taller badge, and a taller badge in a table row is
a taller row — which WORK-034 exists in this same release to prevent. The mechanism that satisfies both is
to stop the badge being squeezed: let the root take the width its label needs and refuse to shrink it,
rather than letting the label be cut to fit. The exact declarations are the implementer's; the direction is
not.

The cost is horizontal rather than vertical. That cost is already paid: the catalogue's own declared
column widths (`frontend/src/pages/CataloguePage.tsx:375-383`) total 525 pixels across six fixed columns
before Artist, Title and Album are given anything, so the table is wider than a 390-pixel viewport today
and already scrolls horizontally there. Growing a badge by a few pixels inside a table that already scrolls
is not a new failure. The implementer measures rather than taking that arithmetic as the verification.

**An exception is a named artefact; a workaround is a local style.** The criteria permit a per-context
exception with a stated reason and forbid a per-file workaround, and the line between them is this: a
`style` or `styles` prop on a `<Badge>` at a call site that re-fixes what the theme was supposed to fix is
a workaround and is refused. An exception is declared once — a named variant in the theme, or a named
wrapper component — carries its reason in a docstring, and is then used by the call sites that need it. The
test to apply is whether a 29th badge added tomorrow would get the right behaviour without being told. If
it would, it is an exception. If it would need the same local style repeated, it is a workaround. Every
exception is named with its reason in the release's verification record.

**The assertion is about rendered visible text and layout, not the accessible name.** ADR-0026's guarantee
holds in full and is in fact restored by this change rather than threatened by it: `StateBadge` renders
`<span aria-hidden="true">{glyph}</span> {label}` inside the very element Mantine clips, so "Degraded" —
named in REQ-033 among the longest labels — is today the clearest case of the guarantee being broken in
pixels while intact in markup. Shortening, abbreviating or replacing a label with a tooltip would break it,
which is why the criteria forbid all three; a tooltip may be added as well, never instead.

Note that the existing `frontend/tests/components/StateBadge.test.tsx` renders through
`renderToStaticMarkup` with no DOM, deliberately and per ADR-0026. That test proves the text and glyph are
present and must keep doing so. It cannot prove anything about clipping, and must not be stretched to try:
the visibility assertion is a separate, jsdom, theme-rendered test.

**This override does not interact with the sortable column header's `white-space: nowrap`.** They are
different elements, the header sets its value directly on its own button, and nothing here cascades. What
keeps them independent is the bound above — scoped to the `Badge` component, never to the document — so an
answer reached through a global rule would couple them and is refused for that reason as well as Option B's.

## Consequences

Every later app-wide visual rule has one home, one shape and a stated limit on what it may touch, and the
tests render what the application renders. The `Drawer` and `Modal` overrides become testable for the first
time; nothing in this release tests them, and that remains true, but the gap stops being structural.

`frontend/src/theme.ts` becomes a file that affects every screen and is changed by one agent. Its
docstring carries the bound above, so the next person to extend a component reads the rule before adding to
the list rather than after.

The move itself is behaviour-preserving and must be verified as such: the theme object's contents are
unchanged by the extraction, and the footer-offset behaviour of the drawers and modals is unchanged. If the
extraction and the badge override land in one commit, a regression in the drawers cannot be attributed.

## Verification

The clipping mechanism was read from the component rather than assumed: Mantine's `Badge` label sets
`white-space: nowrap`, hidden overflow and an ellipsis, and its root caps at `max-width: 100%`, as recorded
in REQ-033 and restated in WORK-036's refinement.

The harness gap was confirmed by reading both files: `frontend/src/main.tsx:47` passes `theme={theme}`;
`frontend/tests/support/app.tsx:83` passes `forceColorScheme="dark"` and no theme. The badge count was
confirmed by counting `<Badge` occurrences in `frontend/src/` — 28 across nine files, matching REQ-033.

The horizontal-overflow claim rests on the declared widths in `CataloguePage.tsx` arithmetic above, which
is evidence from the code and not a measurement. The row-height and label-visibility criteria are measured
by the implementer at the four stated widths and the numbers recorded in the release's verification section;
until that is done this ADR's mechanism is reasoned rather than observed, and it is the measurement that
settles it.
