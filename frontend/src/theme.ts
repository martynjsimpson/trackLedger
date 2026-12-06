/**
 * The Mantine theme, shared by the application (`main.tsx`) and the test
 * harness (`tests/support/app.tsx`). One object imported twice is the only
 * arrangement in which what is tested and what ships cannot drift (ADR-0028).
 *
 * What may go in here. An app-wide component override reaches every screen,
 * including ones nobody has looked at recently, so it is bounded:
 *
 * - An override is restricted to the properties of the defect it answers. It
 *   may not quietly change colour, variant, radius, font family, font size or
 *   font weight as a side effect of fixing something else.
 * - Overrides use `styles`, never `defaultProps`. A `defaultProps` change
 *   applies only to call sites that do not set the prop themselves, so its
 *   effect depends on which call sites happen to be explicit and is not an
 *   app-wide guarantee.
 * - A global stylesheet rule is not an option. The frontend has no
 *   stylesheets of its own, and a document-wide rule would reach elements the
 *   override was never meant to touch.
 * - A context that needs different treatment gets a named variant or wrapper
 *   component, declared once with its reason in a docstring. It does not get a
 *   `style` or `styles` prop repeated at call sites: if a new instance added
 *   tomorrow would need the same local style again, that is a workaround, not
 *   an exception.
 */
import { Badge, Drawer, Modal, createTheme } from '@mantine/core';

export const theme = createTheme({
  primaryColor: 'indigo',
  components: {
    // A badge shows its whole label (WORK-036). Mantine's label is nowrap, but
    // its root and label both clip (`overflow: hidden`, ellipsis), and a grid
    // item that clips has an automatic minimum size of zero, so a narrow flex
    // parent squeezes the badge and the label is cut. The fix is to stop the
    // squeeze, not to wrap: wrapping makes the badge taller, and a taller badge
    // in a table row is a taller row. Height, padding, colour, variant, radius
    // and typography are deliberately untouched.
    Badge: Badge.extend({
      styles: {
        root: {
          flexShrink: 0,
          maxWidth: 'none',
          minWidth: 'max-content',
          overflow: 'visible',
        },
        label: { whiteSpace: 'nowrap', overflow: 'visible', textOverflow: 'clip' },
      },
    }),
    Drawer: Drawer.extend({
      styles: { inner: { bottom: 'var(--app-shell-footer-offset, 0px)' } },
    }),
    Modal: Modal.extend({
      styles: {
        inner: { bottom: 'var(--app-shell-footer-offset, 0px)' },
        content: { maxHeight: 'calc(100dvh - var(--app-shell-footer-offset, 0px) - 2 * var(--modal-y-offset))' },
      },
    }),
  },
  fontFamily:
    '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
  fontFamilyMonospace: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
  defaultRadius: 'md',
});
