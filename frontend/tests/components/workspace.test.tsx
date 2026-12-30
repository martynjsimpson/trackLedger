// @vitest-environment jsdom
//
// The cleanup workspace on the Overview: unmeasured is never 0, projected is
// never verified, and the suggested step gates nothing (ADR-0046 to ADR-0048).
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { App } from '../../src/App';
import type { Workspace, WorkspaceFigure, WorkspaceTarget } from '../../src/api';
import { WorkspaceSummary } from '../../src/components/WorkspaceSummary';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, renderWithProviders,
} from '../support/app';
import { withMediaFake } from '../support/media';
import { stage } from '../support/workspace';
import { PAGE_NAME } from '../../src/components/navigation';

installDomPolyfills();
withMediaFake();

const figure = (
  key: string, label: string, count: number | null, opens: WorkspaceTarget | null,
): WorkspaceFigure => ({
  key, label, unit: 'proposal', count, opens,
  state: count === null ? 'not_analysed' : 'ok',
  detail: count === null ? 'No simulation has been run yet.' : null,
});

const proposals = (stage: string): WorkspaceTarget => ({ page: 'proposals', filters: { stage } });

const FIGURES = [
  figure('ready_to_approve', 'Ready', 7, proposals('ready_to_approve')),
  figure('held_up', 'Held up', 2, proposals('held_up')),
  figure('pairs', 'Pairs', 0, { page: 'duplicates', filters: { tab: 'candidates' } }),
  figure('needs_choice', 'Contradicting', null, null),
];

const measure = (count: number, filters: Record<string, string>) => ({
  state: 'ok' as const, count, detail: null, opens: { page: 'catalogue' as const, filters },
});

function workspace(step: Partial<Workspace['next_step']> = {}): Workspace {
  return {
    computed_at: '2026-12-27T09:00:00Z',
    stages: [stage('duplicates')],
    next_step: {
      key: 'compare', stage: 'duplicates', title: 'Compare 3 possible duplicates', reason: 'Only you can decide.',
      count: 3, opens: { page: 'duplicates', filters: {} }, ...step,
    },
    not_available: 'This release does not carry out changes.',
    states: [{ key: 'review', label: 'Needs your judgement', figures: FIGURES }],
    issues: [{
      key: 'missing_album', label: 'Missing album',
      now: measure(16667, { issue: 'missing_album' }),
      projected: measure(5128, { issue: 'missing_album', view: 'approved' }),
    }],
    approved_in_projection: 12,
    verified: {
      key: 'verified_changes', label: 'Changes carried out and checked', unit: 'change',
      state: 'unavailable', count: null, detail: 'TrackLedger cannot carry out changes yet.',
      opens: null,
    },
  };
}

function summary(step: Partial<Workspace['next_step']> = {}) {
  mockFetch({
    [`${API}/workspace`]: () => json(workspace(step)),
    [`${API}/jobs`]: () => json({ jobs: [] }),
  });
  const open = vi.fn();
  renderWithProviders(<WorkspaceSummary onOpen={open} />);
  return open;
}

const link = (label: string) => screen.getByRole('button', { name: new RegExp(`^${label}`) });

it('words a measured zero and a figure nobody has measured differently', async () => {
  summary();

  expect((await screen.findByRole('button', { name: /^Pairs/ })).textContent).toContain('0 proposals');
  const unmeasured = screen.getByText('Contradicting').parentElement as HTMLElement;
  expect(unmeasured.textContent).toContain('Not checked yet');
  expect(unmeasured.textContent).not.toMatch(/\d/);
  expect(within(unmeasured).queryByRole('button')).toBeNull();
});

it('keeps projected and verified apart, with no number for what was never carried out', async () => {
  summary();

  const row = (await screen.findByText('Missing album')).closest('tr') as HTMLElement;
  expect(within(row).getByRole('button', { name: 'Missing album, now: 16,667' })).toBeTruthy();
  expect(within(row).getByRole('button', { name: 'Missing album, projected: 5,128' })).toBeTruthy();
  const verified = screen.getByText(/^Changes carried out and checked/);
  expect(verified.textContent).toBe('Changes carried out and checked: Not available yet');
});

it.each([
  ['waiting for work', { key: 'wait', opens: { page: 'jobs' as const, filters: {} } }],
  ['a first scan', { key: 'scan', opens: null }],
  ['comparing pairs', {}],
])('leaves every figure link usable while the advice is %s', async (_advice, step) => {
  const open = summary(step);
  await screen.findByText('Where things stand');

  for (const { label, opens } of FIGURES) {
    if (!opens) continue;
    fireEvent.click(link(label));
    expect(open).toHaveBeenLastCalledWith(opens);
  }
});

describe('inside the application', () => {
  const overview = {
    library: {
      id: 'lib', name: 'Main', root_path: '/music', quarantine_path: '_quarantine', exclusions: [],
    },
    last_scan: null,
    metrics: [{
      key: 'total_files', label: 'Total files', state: 'ok', count: 42, detail: null, filter: null,
    }],
  };
  const simulated = {
    by_type: {}, by_status: { proposed: 2, stale: 0 },
    by_decision: { undecided: 2, approved: 0, rejected: 0 }, contested: 0, conflicts: {},
    moves: { proposed: 0, undecided: 0, approved: 0, rejected: 0, lapsed: 0, approval_ended: 0 },
    conflicting_proposals: 0, files_affected: 2, inputs_changed: [],
    last_run: { id: 'r', status: 'completed', counters: {}, held: [], finished_at: null },
  };

  function mount(workspaceRoute = () => json(workspace({ key: 'scan', opens: null }))) {
    const net = mockFetch(appRoutes({
      [`${API}/catalogue/overview`]: () => json(overview),
      [`${API}/workspace`]: workspaceRoute,
      [`${API}/simulations`]: () => json({ simulations: [] }),
      [`${API}/actions/summary`]: () => json(simulated),
      [`${API}/actions`]: () => json({ actions: [], total: 0, page: 1, pages: 1 }),
    }));
    renderWithProviders(<App />);
    return net;
  }

  it('lets every page be opened from the navigation whatever is advised', async () => {
    mount();
    await screen.findByText('Where things stand');

    const items = () =>
      [...document.querySelectorAll<HTMLElement>('[class*="NavLink-root"]')];
    expect(items()).toHaveLength(Object.keys(PAGE_NAME).length);
    // Overview is already showing, so it goes last.
    for (const index of [...items().keys()].slice(1).concat(0)) {
      const item = items()[index] as HTMLElement;
      expect(item.hasAttribute('disabled') || item.hasAttribute('data-disabled')).toBe(false);
      fireEvent.click(item);
      await waitFor(() => expect(item.getAttribute('data-active')).toBe('true'));
    }
    // Every item but Overview sits in a group whose heading is its accessible name.
    const grouped = items().slice(1).map((item) => item.closest('[role="group"]'));
    for (const group of grouped) {
      const heading = document.getElementById(group?.getAttribute('aria-labelledby') ?? '');
      expect(heading?.textContent).toBeTruthy();
    }
  });

  it('opens Proposals from a held-up figure asking for that stage whatever the decision', async () => {
    const net = mount();

    fireEvent.click(await screen.findByRole('button', { name: /^Held up/ }));

    const listed = () =>
      net.requests
        .map((r) => new URL(r.url, 'http://x'))
        .filter((url) => url.pathname === `${API}/actions`);
    await waitFor(() => expect(listed().length).toBeGreaterThan(0));
    for (const url of listed()) {
      expect(url.searchParams.get('stage')).toBe('held_up');
      expect(url.searchParams.has('decision')).toBe(false);
    }
  });

  it('keeps the rest of the Overview working when the workspace cannot be worked out', async () => {
    mount(() => json({ code: 'internal_error', message: 'Something broke.' }, 500));

    expect(await screen.findByText('Could not work out where things stand')).toBeTruthy();
    expect(screen.getByText('42')).toBeTruthy();
    const scan = screen.getByRole<HTMLButtonElement>('button', { name: 'Scan for changes' });
    expect(scan.disabled).toBe(false);
  });
});
