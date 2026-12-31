// @vitest-environment jsdom
//
// What each page says it is waiting for, and where its next button leads.
// Working the workspace out takes seconds on a large library, so a page reuses
// a cached copy unless it is waiting on it.
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { expect, it } from 'vitest';

import { App } from '../../src/App';
import type { Stage } from '../../src/api';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, renderWithProviders,
} from '../support/app';
import { withMediaFake } from '../support/media';
import { stage, waiting, workspaceOf } from '../support/workspace';

installDomPolyfills();
withMediaFake();

function mount(stages: () => Stage[], jobs: () => unknown = () => ({ jobs: [] })) {
  const net = mockFetch(
    appRoutes({
      [`${API}/workspace`]: () => json(workspaceOf(stages())),
      [`${API}/jobs`]: () => json(jobs()),
    }),
  );
  const rendered = renderWithProviders(<App />);
  const asked = () => net.requests.filter((r) => r.url === `${API}/workspace`).length;
  return { ...net, ...rendered, asked };
}

const menu = async (name: string) =>
  fireEvent.click(await screen.findByText(name, { selector: '[class*="NavLink-label"]' }));
const page = (name: string) => screen.findByRole('heading', { level: 2, name });

it('leads from each page to the one that usually comes next', async () => {
  mount(() => []);
  await menu('Duplicates');

  for (const next of ['Metadata', 'Naming', 'Proposals', 'Batch', 'Overview']) {
    fireEvent.click(await screen.findByRole('button', { name: `Next: ${next}` }));
    // The Overview has no summary here, so its menu entry stands for the page.
    await waitFor(() =>
      expect(
        screen.getByText(next, { selector: '[class*="NavLink-label"]' }).closest('a')?.getAttribute('data-active'),
      ).toBe('true'),
    );
  }
});

it('says that only looking tracks up is waiting on Metadata', async () => {
  mount(() => [waiting('musicbrainz', 'the duplicate check')]);
  await menu('Metadata');

  expect(await screen.findByText('Looking tracks up is waiting for the duplicate check.')).toBeTruthy();
});

it('stops asking for what a page needs once a finished job has met it', async () => {
  let met = false;
  const { client } = mount(
    () => [met ? stage('duplicates') : waiting('duplicates', 'the first scan')],
    () => ({ jobs: [{ job_id: 'j1', kind: 'library_scan', state: met ? 'succeeded' : 'running' }] }),
  );
  await menu('Duplicates');
  expect(await screen.findByText('Waiting for the first scan.')).toBeTruthy();

  met = true;
  // Stands in for the ten seconds between asks.
  await client.invalidateQueries({ queryKey: ['jobs'] });

  await waitFor(() => expect(screen.queryByText(/Waiting for the first scan/)).toBeNull());
});

it('asks again on the next visit while the page is still waiting', async () => {
  let met = false;
  const { asked } = mount(() => [met ? stage('duplicates') : waiting('duplicates', 'the first scan')]);
  await menu('Duplicates');
  await screen.findByText('Waiting for the first scan.');
  await menu('Jobs');
  await page('Jobs');
  const before = asked();

  met = true;
  await menu('Duplicates');
  await page('Duplicates');

  await waitFor(() => expect(screen.queryByText(/Waiting for the first scan/)).toBeNull());
  expect(asked()).toBe(before + 1);
});

it('reuses a recent copy on the next visit when the page is not waiting', async () => {
  const { asked, client } = mount(() => [stage('duplicates')]);
  await menu('Duplicates');
  await waitFor(() => expect(client.getQueryData(['workspace'])).toBeDefined());
  await menu('Jobs');
  await page('Jobs');
  const before = asked();

  await menu('Duplicates');
  await page('Duplicates');
  await screen.findByRole('button', { name: 'Next: Metadata' });

  expect(asked()).toBe(before);
});
