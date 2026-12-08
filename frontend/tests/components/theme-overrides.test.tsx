// @vitest-environment jsdom
//
// WORK-039: the central theme's Drawer and Modal footer-offset overrides
// (src/theme.ts, ADR-0028).
//
// WHAT THE OVERRIDES ARE FOR. The player is an AppShell footer. A drawer or
// modal is position:fixed over the whole viewport, so without an offset its
// bottom edge, and any control on it, sits under the player bar. The theme
// therefore ends the Drawer's and Modal's `inner` layer at the footer's top
// edge, and caps the Modal's own height to what is left.
//
// WHAT THIS CAN AND CANNOT PROVE. jsdom performs no layout and does not
// resolve var(), so no test here can show a pixel. What it can show, and what
// the three together make a contract:
//
//   1. the DECLARATION: the harness's drawer and modal carry the offset, with a
//      0px fallback so a page with no footer is unchanged. Asserted on the
//      rendered element, not on the theme object, so a override that stops
//      reaching the component (a typo in the slot name, a defaultProps
//      rewrite, the theme dropped from the harness) fails.
//   2. the NAME: the custom property the overrides read is the one AppShell
//      publishes when it has a footer, and it publishes none when it has not,
//      which is exactly when the fallback must apply. A rename in Mantine, or
//      in the theme, breaks the pairing silently otherwise.
//   3. the CONTROL: the same components under unmodified Mantine carry nothing,
//      so 1 passes because of the theme and not in spite of it.
//
// The geometry itself rests on the browser check recorded in the changelog.
import { AppShell, Drawer, MantineProvider, Modal } from '@mantine/core';
import { render } from '@testing-library/react';
import type { ReactElement } from 'react';
import { describe, expect, it } from 'vitest';
import { installDomPolyfills, renderWithProviders } from '../support/app';

installDomPolyfills();

const OFFSET = '--app-shell-footer-offset';
const slot = (name: string) => document.querySelector<HTMLElement>(`[class*="${name}"]`);

const drawer = (
  <Drawer opened onClose={() => undefined} title="Detail">
    body
  </Drawer>
);
const modal = (
  <Modal opened onClose={() => undefined} title="Queue">
    body
  </Modal>
);

/** Every :root rule Mantine has injected, as one string. */
const injectedCss = () =>
  [...document.querySelectorAll('style')].map((s) => s.textContent ?? '').join('\n');

describe('the Drawer footer offset (src/theme.ts)', () => {
  it('ends the drawer layer at the footer top edge, falling back to 0px with no footer', () => {
    renderWithProviders(drawer);
    expect(slot('Drawer-inner')?.style.getPropertyValue('bottom')).toBe(`var(${OFFSET}, 0px)`);
  });

  it('is not applied when the drawer is closed, so nothing is rendered to offset', () => {
    renderWithProviders(
      <Drawer opened={false} onClose={() => undefined} title="Detail">
        body
      </Drawer>,
    );
    expect(slot('Drawer-inner')).toBeNull();
  });

  it('CONTROL: under unmodified Mantine the drawer layer has no offset', () => {
    render(<MantineProvider forceColorScheme="dark">{drawer}</MantineProvider>);
    expect(slot('Drawer-inner')?.style.getPropertyValue('bottom')).toBe('');
  });
});

describe('the Modal footer offset (src/theme.ts)', () => {
  it('ends the modal layer at the footer top edge, falling back to 0px with no footer', () => {
    renderWithProviders(modal);
    expect(slot('Modal-inner')?.style.getPropertyValue('bottom')).toBe(`var(${OFFSET}, 0px)`);
  });

  it('caps the modal to the space the footer leaves, net of its own vertical margin', () => {
    renderWithProviders(modal);
    // dvh, not vh, so a mobile browser's collapsing address bar is not counted
    // as space; and the offset is subtracted once while the margin, which the
    // modal leaves above and below it, is subtracted twice.
    expect(slot('Modal-content')?.style.getPropertyValue('max-height')).toBe(
      `calc(100dvh - var(${OFFSET}, 0px) - 2 * var(--modal-y-offset))`,
    );
  });

  it('CONTROL: under unmodified Mantine the modal has neither the offset nor the cap', () => {
    render(<MantineProvider forceColorScheme="dark">{modal}</MantineProvider>);
    expect(slot('Modal-inner')?.style.getPropertyValue('bottom')).toBe('');
    expect(slot('Modal-content')?.style.getPropertyValue('max-height')).toBe('');
  });
});

describe('the offset the overrides read is the one AppShell publishes', () => {
  const shell = (footer: boolean): ReactElement => (
    <AppShell footer={footer ? { height: 80 } : undefined}>
      {footer && <AppShell.Footer>player</AppShell.Footer>}
      <AppShell.Main>
        {drawer}
        {modal}
      </AppShell.Main>
    </AppShell>
  );

  it('defines the custom property when a footer is configured, to the footer height', () => {
    renderWithProviders(shell(true));
    // 80px is 5rem; Mantine emits it scaled. Asserting the property's presence
    // and its equality with the footer height is the pairing; the exact unit is
    // Mantine's.
    const css = injectedCss();
    expect(css).toMatch(new RegExp(`${OFFSET}:calc\\(5rem \\* var\\(--mantine-scale\\)\\)`));
    expect(css).toMatch(/--app-shell-footer-height:calc\(5rem \* var\(--mantine-scale\)\)/);
    // And the layers that read it are the ones inside that shell.
    expect(slot('Drawer-inner')?.style.getPropertyValue('bottom')).toContain(OFFSET);
    expect(slot('Modal-inner')?.style.getPropertyValue('bottom')).toContain(OFFSET);
  });

  it('defines nothing without a footer, which is when the 0px fallback must be what applies', () => {
    renderWithProviders(shell(false));
    expect(injectedCss()).not.toContain(`${OFFSET}:`);
    expect(slot('Drawer-inner')?.style.getPropertyValue('bottom')).toMatch(/, 0px\)$/);
  });
});
