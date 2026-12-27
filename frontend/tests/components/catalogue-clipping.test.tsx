// @vitest-environment jsdom
//
// jsdom has no layout, so clipping is read from the cascade: the first ancestor
// of a badge that sets horizontal overflow decides whether a badge off the edge
// can be scrolled to. Mantine's real stylesheet is loaded because the Card's
// `overflow: hidden` comes from there, not from an inline style.
import { Badge, Card } from '@mantine/core';
import { screen, waitFor } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';

import { CataloguePage } from '../../src/pages/CataloguePage';
import { installDomPolyfills, renderWithProviders } from '../support/app';
import { mockCatalogue, playableFile, renderPage } from '../support/catalogue';
import { withMediaFake } from '../support/media';

installDomPolyfills();
withMediaFake();

const stylesheet = document.createElement('style');
beforeAll(() => {
  stylesheet.textContent = readFileSync(createRequire(import.meta.url).resolve('@mantine/core/styles.css'), 'utf8');
  document.head.append(stylesheet);
});
afterAll(() => stylesheet.remove());

function horizontalFate(text: string): 'scrolls' | 'clips' | 'neither' {
  // From the badge's parent: the badge clips its own label by design.
  let node = screen.getByText(text).closest('.mantine-Badge-root')?.parentElement;
  for (; node; node = node.parentElement) {
    const style = getComputedStyle(node);
    const overflow = style.overflowX || style.overflow.split(' ')[0];
    if (overflow === 'auto' || overflow === 'scroll') return 'scrolls';
    if (overflow === 'hidden' || overflow === 'clip') return 'clips';
  }
  return 'neither';
}

describe('the files table on a narrow screen (WORK-042)', () => {
  it('can scroll to the state badge before anything clips it', async () => {
    // Control: the check does see a Card clipping a badge.
    const control = renderWithProviders(<Card><Badge>clipped</Badge></Card>);
    expect(horizontalFate('clipped')).toBe('clips');
    control.unmount();

    mockCatalogue([playableFile('f1', { state: 'present', parse_status: 'ok' })]);
    renderPage(<CataloguePage />);
    await screen.findByText('Title f1');

    // The viewport only turns scrolling on once its scrollbar has mounted.
    await waitFor(() => expect(horizontalFate('ok')).toBe('scrolls'));
  });
});
