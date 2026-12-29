// @vitest-environment jsdom
//
// A page that crashes, or whose code cannot be fetched, costs that page only (ADR-0085).
import { act, fireEvent, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import { App } from '../../src/App';
import { appRoutes, installDomPolyfills, mockFetch, renderWithProviders } from '../support/app';
import { withMediaFake } from '../support/media';

vi.mock('../../src/pages/OverviewPage', () => import('../support/harnessOverview'));
vi.mock('../../src/pages/JobsPage', () => ({
  JobsPage: () => {
    throw new Error('crashed');
  },
}));
vi.mock('../../src/pages/SettingsPage', () => {
  throw new Error('the chunk is gone');
});

installDomPolyfills();
const fake = withMediaFake();

const goTo = (name: string) =>
  fireEvent.click(screen.getByText(name, { selector: '[class*="NavLink-label"]' }));

it('keeps the player and the navigation, and clears on choosing another page', async () => {
  // React reports what a boundary caught.
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
  mockFetch(appRoutes());
  renderWithProviders(<App />);
  await screen.findByRole('button', { name: 'Start flac-a' });
  const { element, control } = fake.audio();
  fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
  act(() => {
    control.loadStart();
    control.loadMetadata(200);
    control.canPlay();
  });

  for (const page of ['Jobs', 'Settings']) {
    goTo(page);
    expect(await screen.findByText('This page could not be shown'), page).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Reload' })).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Player' })).toBeTruthy();
    expect(document.querySelector('audio')).toBe(element);
    expect(element.paused).toBe(false);
    goTo('Catalogue');
    expect(await screen.findByRole('heading', { name: 'Catalogue' })).toBeTruthy();
    expect(screen.queryByText('This page could not be shown')).toBeNull();
  }
});
