# 0028. The theme is a shared module, and an app-wide component override is bounded to the defect it answers

**Status:** Accepted
**Date:** 2026-12-05
**Deviates from specification:** No — resolves an item the baseline left open.
`TECHNICAL_ARCHITECTURE.md` §10 fixes Mantine, dark mode only and "layout and visual styling delegated to
implementation" without saying how an app-wide visual rule is expressed or how it is proved.
[ADR-0026](0026-a-dom-test-environment-and-an-explicit-media-fake.md) states the guarantee this protects.

**Decision:** The theme moves out of the application entry point into its own exported module, imported by
both the entry point and the test harness, and an app-wide component override may change only the properties
of the defect it answers — never colour, variant, radius, font family, size or weight, and never default
props.

**Forced-by:** WORK-036 requires that every badge renders its whole label at 1440, 1024, 768 and 390 pixels
and that no table's row height increases as a result. There are 28 badges across nine files, the frontend has
no stylesheets of its own, and the clipping comes from Mantine's own `Badge`, whose label sets
`white-space: nowrap` with hidden overflow and an ellipsis while its root caps at `max-width: 100%` inside a
narrow flex parent. Release planning already decided the answer is given once in the central theme rather
than at the 28 call sites. The theme currently overrides two components and both overrides are structural, so
this would be the first override that changes how a component *looks* everywhere, including in places nobody
has looked at since they were written. Two questions follow and neither is answered by "put it in the theme".

**What may an app-wide override change?** The blast radius is the point of the instrument and also its
hazard: an override that fixes clipping is what was asked for, and one that quietly resizes every badge in
the app is a visual regression in eight files that nothing in this release looks at.

**How is an app-wide override proved?** The test harness mounts the Mantine provider with **no theme prop**
while the application mounts the same provider *with* the theme, and the harness's own docstring claims its
provider stack matches. It does not. So no test has ever exercised the two existing overrides, and more
seriously, a WORK-036 test written through the harness would render badges against unmodified Mantine
defaults and could still pass — because an assertion on text content passes whether or not the text is
visually clipped. That is a green suite over a broken interface, which is the failure ADR-0026 was written
about.

A third trap is specific to this item. The state badge already sets an aria-label carrying the full label, so
it reaches a screen reader whatever happens visually. ADR-0026's guarantee is not about the accessible name:
its stated reason is that a state survives into a pasted screenshot, and a screenshot carries only pixels.
An implementer who asserts on the accessible name will believe the guarantee is met when it is not.

**Rejected:**

- Fix the 28 call sites — 28 chances to miss one, 28 chances to drift, and a 29th badge added next month
  gets it wrong by default.
- A global stylesheet rule on text wrapping — it would reach everything, including the sortable column
  header's deliberate `nowrap`, and it would put the first stylesheet into a frontend that has none, a new
  mechanism to maintain alongside the theme that already exists for this purpose.
- Extending the component with default props — a default-prop change applies to every badge that does not
  set the prop itself and leaves alone every badge that does, so the catalogue's explicitly sized badges
  diverge from the rest and the divergence is invisible at the call sites. An override whose effect depends
  on which call sites happen to be explicit is not an app-wide guarantee.
- Letting the label wrap — gives the full label and a taller badge, and a taller badge in a table row is a
  taller row, which WORK-034 exists in this same release to prevent.

**Consequences:** One object imported twice is the only arrangement in which the application and its tests
cannot drift, and a theme-level guarantee the tests do not render is not a guarantee. The move spans two
ownerships, the frontend and its tests, and must be made in that order or the WORK-036 tests prove nothing.
Every later app-wide visual rule then has one home, one shape and a stated limit on what it may touch, and
the tests render what the application renders. The two existing overrides become testable for the first
time; nothing in this release tests them, and that remains true, but the gap stops being structural.

The bound is stated as a list of properties because it is then checkable by reading the override call, which
is the only review a theme change realistically gets. For WORK-036 that is the label's white-space, overflow
and text-overflow, and the root's max-width, height, padding and shrink behaviour where accommodating the
label requires it. The theme module becomes a file that affects every screen and is changed by one agent, so
its docstring carries the bound, and the next person to extend a component reads the rule before adding to
the list rather than after.

**The mechanism is to stop the badge being squeezed**, not to let the label wrap: let the root take the width
its label needs and refuse to shrink it, rather than letting the label be cut to fit. The two criteria
determine that between them rather than leaving it open. The exact declarations are the implementer's; the
direction is not. The cost is horizontal rather than vertical: a table grows wider by a few pixels. That
is acceptable only where the table has somewhere to scroll. The implementer measures rather than reasoning from
declared column widths.

**Correction, 2026-12-29.** As first written, this record said that cost was "already paid", because the catalogue
table was wider than a 390-pixel viewport and "already scrolls horizontally there". That was false when written, and
had been inferred from the declared column widths, not observed. The table sat in a card that clips and had no scroll
container: measured in 0.3.11, it was 584 pixels wide inside 348, and every column past "Time", the state badge's own
included, could not be reached. So growing a badge was not free: it pushed more of the table out of reach. WORK-042
gave the table a scroll container in 0.4.0, and only since then has the cost been what is stated above. The decision
does not depend on the false premise: a whole label and no taller row leave no other direction than a wider badge.
What the premise hid was the missing scroll container. It is corrected here rather than superseded because nothing
decided has changed.

**An exception is a named artefact; a workaround is a local style.** The criteria permit a per-context
exception with a stated reason and forbid a per-file workaround, and the line is this: a style prop on a
badge at a call site that re-fixes what the theme was supposed to fix is a workaround and is refused. An
exception is declared once — a named variant in the theme, or a named wrapper component — carries its reason
in a docstring, and is then used by the call sites that need it. The test to apply is whether a 29th badge
added tomorrow would get the right behaviour without being told: if it would, it is an exception, and if it
would need the same local style repeated, it is a workaround. Every exception is named with its reason in the
release's verification record.

**The assertion is about rendered visible text and layout, not the accessible name.** ADR-0026's guarantee
holds in full and is in fact restored by this change rather than threatened by it, because the state badge
renders its glyph and label inside the very element Mantine clips — so "Degraded", named in REQ-033 among the
longest labels, is today the clearest case of the guarantee being broken in pixels while intact in markup.
Shortening, abbreviating or replacing a label with a tooltip would break it, which is why the criteria forbid
all three; a tooltip may be added as well, never instead. The existing static-markup badge test renders with
no DOM, deliberately and per ADR-0026, and it proves the text and glyph are present and must keep doing so —
it cannot prove anything about clipping and must not be stretched to try, so the visibility assertion is a
separate, jsdom, theme-rendered test.

**This override does not interact with the sortable column header's own `nowrap`.** They are different
elements, the header sets its value directly on its own button, and nothing here cascades. What keeps them
independent is the bound above, scoped to the component and never to the document — so an answer reached
through a global rule would couple them, and is refused for that reason as well.

The extraction itself is behaviour-preserving and must be verified as such: the theme object's contents are
unchanged by the move, and the footer-offset behaviour of the drawers and modals is unchanged. If the
extraction and the badge override land in one commit, a regression in the drawers cannot be attributed.

**Verification:** The clipping mechanism was read from the component rather than assumed — the label sets
`white-space: nowrap`, hidden overflow and an ellipsis, and the root caps at `max-width: 100%`, as recorded
in REQ-033 and restated in WORK-036's refinement. The harness gap was confirmed by reading both files: the
entry point passes the theme and the harness passes only a forced colour scheme. The badge count was
confirmed by counting occurrences in the frontend source — 28 across nine files, matching REQ-033.

**Not verified when written:** that the catalogue table scrolled at 390 pixels, which proved false (see the
correction above). The row-height and label-visibility criteria are measured by the implementer at the four stated
widths, with the numbers recorded in the release's verification section. Until that is done this record's mechanism
is reasoned rather than observed, and it is the measurement that settles it.
