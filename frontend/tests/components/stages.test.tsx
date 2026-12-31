// @vitest-environment jsdom
//
// The clean-up steps on the Overview: the backend chooses the next one, any can
// be opened, and the list follows skips and finished jobs (ADR-0046).
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { App } from '../../src/App';
import type { Stage, Workspace } from '../../src/api';
import { WorkspaceSummary } from '../../src/components/WorkspaceSummary';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, renderWithProviders,
} from '../support/app';
import { withMediaFake } from '../support/media';
import { stage, waiting, workspaceOf } from '../support/workspace';

installDomPolyfills();
withMediaFake();

const toCheck = (count: number | null): Stage['figures'][number] => ({
  key: 'matched', label: 'Matches to check', unit: 'track', count,
  state: count === null ? 'not_analysed' : 'ok', detail: null, keeps_open: true,
  opens: { page: 'metadata', filters: { tab: 'matches', state: 'matched' } },
});

// The step the backend calls next is deliberately not the first unfinished one.
const chosen = { page: 'metadata' as const, filters: { tab: 'matches', state: 'ambiguous' } };
const example = () =>
  workspaceOf(
    [
      stage('duplicates', { step: 1 }),
      stage('musicbrainz', { step: 2, figures: [toCheck(9600), { ...toCheck(null), key: 'x', label: 'Albums to find' }] }),
      waiting('naming', 'the first scan', { page: 'naming', filters: { status: 'clash' } }),
      stage('covers', { step: 4, state: 'skipped', can_skip: true, figures: [toCheck(3)] }),
    ],
    {
      next_step: {
        key: 'review_matches', stage: 'musicbrainz', title: 'Check the matches', reason: 'Yours to judge.',
        count: 9600, opens: chosen,
      },
    },
  );

function mount(answer: () => Workspace, jobs: () => unknown = () => ({ jobs: [] })) {
  const net = mockFetch({
    [`${API}/workspace`]: () => json(answer()),
    [`${API}/jobs`]: () => json(jobs()),
  });
  const onOpen = vi.fn();
  const onScan = vi.fn();
  const rendered = renderWithProviders(<WorkspaceSummary onOpen={onOpen} onScan={onScan} />);
  return { ...net, ...rendered, onOpen, onScan };
}

const steps = async () =>
  within(await screen.findByRole('list', { name: 'Clean-up steps' })).getAllByRole('listitem');

it('lists the steps with their state in words and marks the one the backend chose', async () => {
  mount(example);

  const [first, second, third, fourth] = await steps();
  expect(first?.textContent).toContain('To do');
  expect(first?.getAttribute('aria-current')).toBeNull();
  expect(second?.getAttribute('aria-current')).toBe('step');
  expect(within(second as HTMLElement).getByText('Next')).toBeTruthy();
  expect(within(second as HTMLElement).getByRole('button', { name: 'Matches to check: 9,600 tracks' })).toBeTruthy();
  // Never looked at is said in words, not counted as none.
  expect(second?.textContent).toContain('Albums to find: Not checked yet');
  expect(third?.textContent).toContain('Waiting for the first scan.');
  expect(fourth?.textContent).toContain('Skipped');
  expect(fourth?.textContent).not.toContain('Matches to check');
});

const counted = (
  label: string, count: number | null, keepsOpen = true, detail: string | null = null,
): Stage['figures'][number] => ({
  ...toCheck(count), key: label, label, detail, keeps_open: keepsOpen,
});

const onlyStep = async (figures: Stage['figures']) => {
  mount(() => workspaceOf([stage('musicbrainz', { figures })]));
  return (await steps())[0] as HTMLElement;
};

it('leaves out a count of none', async () => {
  const step = await onlyStep([counted('Matches to check', 0), counted('Albums to find', 2)]);

  expect(step.textContent).toContain('Albums to find: 2 tracks');
  expect(step.textContent).not.toContain('Matches to check');
});

it('gives the reason counts were never taken once, without showing them as none', async () => {
  const why = 'No simulation has been run yet.';
  const step = await onlyStep([
    counted('Matches to check', null, true, why), counted('Albums to find', null, true, why),
  ]);

  expect(within(step).getAllByText(why)).toHaveLength(1);
  expect(step.textContent).not.toMatch(/(Matches to check|Albums to find): 0/);
});

it('shows what has been counted, what keeps the step open first, beside what has not', async () => {
  const why = 'No lookup has been run yet.';
  const step = await onlyStep([
    counted('Covers on offer', 5, false), counted('Albums to find', null, true, why),
    counted('Matches to check', 4),
  ]);

  expect(within(step).getByText(why)).toBeTruthy();
  const listed = within(step).getAllByRole('button', { name: /: / }).map((b) => b.textContent);
  expect(listed).toEqual(['Matches to check: 4 tracks', 'Covers on offer: 5 tracks']);
});

it('continues to what the backend chose, and offers one such button', async () => {
  const { onOpen, onScan } = mount(example);

  const buttons = await screen.findAllByRole('button', { name: /^Continue/ });
  expect(buttons).toHaveLength(1);
  fireEvent.click(buttons[0] as HTMLElement);

  expect(onOpen).toHaveBeenCalledExactlyOnceWith(chosen);
  expect(onScan).not.toHaveBeenCalled();
});

it('opens a step that is waiting', async () => {
  const { onOpen } = mount(example);

  fireEvent.click(await screen.findByRole('button', { name: 'Stage naming' }));

  expect(onOpen).toHaveBeenCalledExactlyOnceWith({ page: 'naming', filters: { status: 'clash' } });
});

it('skips a step and brings it back, showing what the backend then says', async () => {
  let skipped = false;
  const net = mockFetch({
    [`${API}/workspace/stages/covers/skip`]: (request) => {
      skipped = (JSON.parse(request.body ?? '{}') as { skipped: boolean }).skipped;
      return json({ stage: 'covers', skipped, changed_at: '2026-12-27T09:00:00Z' });
    },
    [`${API}/workspace`]: () =>
      json(workspaceOf([stage('covers', { state: skipped ? 'skipped' : 'left', can_skip: true })])),
    [`${API}/jobs`]: () => json({ jobs: [] }),
  });
  renderWithProviders(<WorkspaceSummary />);

  fireEvent.click(await screen.findByRole('button', { name: 'Skip Stage covers' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Bring back Stage covers' }));

  expect(await screen.findByRole('button', { name: 'Skip Stage covers' })).toBeTruthy();
  expect(net.requests.filter((r) => r.method === 'PUT').map((r) => r.body)).toEqual([
    '{"skipped":true}', '{"skipped":false}',
  ]);
});

it('reloads the steps when a metadata lookup finishes', async () => {
  let done = false;
  const { client } = mount(
    () => workspaceOf([stage('musicbrainz', { figures: [toCheck(done ? 12 : 4)] })]),
    () => ({ jobs: [{ job_id: 'j1', kind: 'metadata_lookup', state: done ? 'succeeded' : 'running' }] }),
  );
  await screen.findByRole('button', { name: 'Matches to check: 4 tracks' });
  await waitFor(() => expect(client.getQueryData(['jobs'])).toBeDefined());

  done = true;
  // Stands in for the timer of whichever part of the page is asking about jobs.
  await client.invalidateQueries({ queryKey: ['jobs'] });

  expect(await screen.findByRole('button', { name: 'Matches to check: 12 tracks' })).toBeTruthy();
});

const off = { enabled: false, changed_at: null, refused: null };
const metadataSummary = {
  provider: { key: 'musicbrainz', name: 'MusicBrainz', enabled: false, changed_at: null },
  sound: { ...off, key: 'acoustid', name: 'AcoustID', configured: false, missing: [] },
  covers: { ...off, key: 'coverartarchive', name: 'Cover Art Archive' },
  counts: {
    matched: 0, ambiguous: 0, unmatched: 0, accepted: 0, none_right: 0, needs_another_look: 0,
    out_of_date: 0, not_looked_up: 9,
  },
  lookup: null,
};

describe('on the Overview inside the application', () => {
  function app(answer: Workspace) {
    const net = mockFetch(
      appRoutes({
        [`${API}/metadata/summary`]: () => json(metadataSummary),
        [`${API}/catalogue/overview`]: () =>
          json({
            library: { id: 'lib', name: 'Main', root_path: '/music', quarantine_path: '_q', exclusions: [] },
            last_scan: null, metrics: [],
          }),
        [`${API}/workspace`]: () => json(answer),
      }),
    );
    renderWithProviders(<App />);
    return net;
  }

  it('starts Scan for changes when the next step is a scan', async () => {
    const net = app(
      workspaceOf([waiting('duplicates', 'the first scan')], {
        next_step: {
          key: 'scan', stage: 'scan', title: 'Scan your library', reason: 'Nothing is known yet.',
          count: null, opens: null,
        },
      }),
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Continue: scan for changes' }));

    await waitFor(() =>
      expect(net.requests.filter((r) => r.method === 'POST').map((r) => [r.url, r.body])).toEqual([
        [`${API}/catalogue/scans`, '{"mode":"incremental"}'],
      ]),
    );
  });

  it('lands on the tab a waiting step names', async () => {
    app(workspaceOf([waiting('covers', 'an album to be chosen', { page: 'metadata', filters: { tab: 'covers' } })]));

    fireEvent.click(await screen.findByRole('button', { name: 'Stage covers' }));

    const tab = await screen.findByRole('tab', { name: 'Covers' });
    expect(tab.getAttribute('aria-selected')).toBe('true');
  });
});
