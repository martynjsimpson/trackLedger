// @vitest-environment jsdom
//
// Planning moves and finding them again (ADR-0052, ADR-0095). Planning is agreed
// to by count, so these guard what is sent and what the owner is told first.
import { MantineProvider } from '@mantine/core';
import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { MovePlanCheck } from '../../src/api';
import { PlanMoves } from '../../src/components/PlanMoves';
import { ProposalsPage } from '../../src/pages/ProposalsPage';
import { theme } from '../../src/theme';
import {
  API, installDomPolyfills, json, mockFetch, renderWithProviders, type RouteHandler,
} from '../support/app';

installDomPolyfills();

const PLAN = `${API}/naming/previews/p1/plan`;

const check = (overrides: Partial<MovePlanCheck> = {}): MovePlanCheck => ({
  preview_id: 'p1', search: '', matched: 70, moves: 9, already_planned: 0, will_end: 3, approvals_ending: 2,
  left: {
    total: 61,
    reasons: [{ code: 'swap', message: 'These tracks would take each other’s names.', count: 61 }],
    files: [{
      file_id: 'f1', current_path: 'in/one.mp3', projected_path: 'A/two.mp3', code: 'swap',
      message: 'Clashes.', in_the_way: 'A/held.mp3',
    }],
  },
  problems: [],
  ...overrides,
});

const job = (state: string, extra: Record<string, unknown> = {}) => ({
  job_id: 'j1', kind: 'move_planning', state, error: null, events: [], ...extra,
});

function panel(props: { previewId?: string; search?: string; savedVersion?: number } = {}) {
  return (
    <PlanMoves previewId="p1" search="" savedVersion={1} onOpenProposals={() => undefined} {...props} />
  );
}

function routes(extra: Record<string, RouteHandler> = {}) {
  return mockFetch({
    [`${API}/jobs`]: () => json({ jobs: [] }),
    [PLAN]: (request) =>
      request.method === 'POST' ? json({ job_id: 'j1', state: 'queued' }, 202) : json(check()),
    ...extra,
  });
}

const button = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name });
const runCheck = async () => {
  fireEvent.click(button('Check what can move'));
  await screen.findByText('9 files can move.');
};

it('plans only once the files left behind are agreed to, sending the counts shown', async () => {
  let state = 'running';
  const opened = vi.fn();
  const net = routes({
    [`${API}/jobs/j1`]: () =>
      json(job(state, state === 'succeeded'
        ? { events: [{ event: 'succeeded', at: 'x', detail: { planned: 9, kept: 0 } }] }
        : {})),
  });
  renderWithProviders(
    <PlanMoves previewId="p1" search="" savedVersion={1} onOpenProposals={opened} />,
  );
  await runCheck();

  expect(screen.getByText('61 files would stay where they are')).toBeTruthy();
  expect(screen.getByText('In the way: A/held.mp3')).toBeTruthy();
  expect(screen.getByText('And 60 more.')).toBeTruthy();
  expect(screen.getByText('3 earlier moves would end, 2 of them approved.')).toBeTruthy();
  expect(button('Plan 9 moves').disabled).toBe(true);
  fireEvent.click(screen.getByRole('checkbox', { name: 'Leave these 61 files where they are' }));
  fireEvent.click(button('Plan 9 moves'));

  expect(await screen.findByText('Planning moves. This can take a minute.')).toBeTruthy();
  expect(screen.queryByText('9 files can move.')).toBeNull();
  const sent = net.requests.find((r) => r.method === 'POST');
  expect(JSON.parse(sent?.body ?? '')).toEqual({ search: '', expected_count: 9, expected_left: 61 });

  state = 'succeeded';
  expect(await screen.findByText('9 moves planned. None is approved yet.', {}, { timeout: 3000 })).toBeTruthy();
  fireEvent.click(button('Go to Proposals'));
  expect(opened).toHaveBeenCalled();
});

it.each([
  ['search', { search: 'live' }],
  ['preview', { previewId: 'p2' }],
  ['saved template', { savedVersion: 2 }],
])('discards the check when the %s changes', async (_, changed) => {
  routes();
  const { client, rerender } = renderWithProviders(panel());
  await runCheck();

  rerender(
    <MantineProvider theme={theme} forceColorScheme="dark">
      <QueryClientProvider client={client}>{panel(changed)}</QueryClientProvider>
    </MantineProvider>,
  );

  expect(screen.queryByText('9 files can move.')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Plan 9 moves' })).toBeNull();
});

it('can end earlier moves when no file is left to move', async () => {
  const net = routes({
    [PLAN]: (request) =>
      request.method === 'POST'
        ? json({ job_id: 'j1', state: 'queued' }, 202)
        : json(check({ moves: 0, will_end: 1, approvals_ending: 1, left: { total: 0, reasons: [], files: [] } })),
    [`${API}/jobs/j1`]: () =>
      json(job('succeeded', {
        events: [{ event: 'succeeded', at: 'x', detail: { planned: 0, kept: 0, ended: 1 } }],
      })),
  });
  renderWithProviders(panel());
  fireEvent.click(button('Check what can move'));
  fireEvent.click(await screen.findByRole('button', { name: 'End 1 earlier move' }));

  expect(await screen.findByText('1 earlier move ended.')).toBeTruthy();
  const sent = net.requests.find((r) => r.method === 'POST');
  expect(JSON.parse(sent?.body ?? '')).toEqual({ search: '', expected_count: 0, expected_left: 0 });
});

it('shows why planning would be refused and does not offer it', async () => {
  routes({
    [PLAN]: () =>
      json(check({ problems: [{ code: 'library_busy', message: 'A scan is running.' }] })),
  });
  renderWithProviders(panel());
  await runCheck();

  fireEvent.click(screen.getByRole('checkbox', { name: /^Leave these/ }));
  expect(screen.getByText('A scan is running.')).toBeTruthy();
  expect(button('Plan 9 moves').disabled).toBe(true);
});

it('shows the refusal when the request to plan is turned down', async () => {
  routes({
    [PLAN]: (request) =>
      request.method === 'POST'
        ? json({ code: 'count_changed', message: 'The number of files has changed. Check again.' }, 409)
        : json(check({ left: { total: 0, reasons: [], files: [] } })),
  });
  renderWithProviders(panel());
  await runCheck();

  fireEvent.click(button('Plan 9 moves'));

  expect(await screen.findByText('The number of files has changed. Check again.')).toBeTruthy();
  expect(screen.queryByRole('status')).toBeNull();
});

it('picks up a planning job already running and shows why it failed', async () => {
  let state = 'running';
  routes({
    [`${API}/jobs`]: () => json({ jobs: [job('running')] }),
    [`${API}/jobs/j1`]: () =>
      json(job(state, state === 'failed' ? { error: 'Something this preview rests on has changed.' } : {})),
  });
  renderWithProviders(panel());

  expect(await screen.findByText('Planning moves. This can take a minute.')).toBeTruthy();
  expect(button('Check what can move').disabled).toBe(true);

  state = 'failed';
  expect(await screen.findByText('No moves were planned', {}, { timeout: 3000 })).toBeTruthy();
  expect(screen.getByText('Something this preview rests on has changed.')).toBeTruthy();
});

describe('moves in Proposals', () => {
  const summary = {
    by_type: {}, by_status: { proposed: 0, stale: 0 }, by_decision: { undecided: 0, approved: 0, rejected: 0 },
    contested: 0, conflicts: {}, conflicting_proposals: 0, files_affected: 0, last_run: null, inputs_changed: [],
    needs_revalidation: 0, approval_ended: 0, waiting: 0,
    moves: { proposed: 5, undecided: 3, approved: 2, rejected: 0, lapsed: 2, approval_ended: 0 },
  };

  const move = (blocked: string | null, overrides: Record<string, unknown> = {}) => ({
    id: 'm1', type: 'move_file', facet: 'path', status: 'proposed', stale_reason: null,
    evidence_class: 'path_template', confidence: 'rule_accepted',
    changes: [{ field: 'path', before: 'in/one.mp3', after: 'A/one.mp3' }],
    reasons: [{ code: 'template', message: 'Named by your saved template.' }],
    target: { file_id: 'f1', revision_id: 'r1', path: 'in/one.mp3' },
    counterpart: { file_id: 'f1', revision_id: 'r1', path: 'in/one.mp3' },
    conflict_count: 0, dependency_count: 0, undecided_dependency_count: 0, source_changed: false,
    decision: null, blocked, blocked_message: blocked && 'It has changed.', contested: false,
    needs_revalidation: false, waiting_count: 0, ...overrides,
  });

  function mount(detail: unknown = move(null), initialFilters: Record<string, string> = {}) {
    const onOpenNaming = vi.fn();
    const net = mockFetch({
      [`${API}/jobs`]: () => json({ jobs: [] }),
      [`${API}/simulations`]: () => json({ simulations: [] }),
      [`${API}/actions/summary`]: () => json(summary),
      [`${API}/actions`]: () => json({ actions: [move(null)], total: 1, page: 1, pages: 1 }),
      [`${API}/actions/m1`]: () => json(detail),
    });
    renderWithProviders(<ProposalsPage onOpenNaming={onOpenNaming} initialFilters={initialFilters} />);
    const listed = () =>
      net.requests.filter((r) => r.url.split('?')[0] === `${API}/actions`)
        .map((r) => new URL(r.url, 'http://x').searchParams);
    return { onOpenNaming, listed };
  }

  it('lists moves although nothing has been simulated, and says which no longer count', async () => {
    const { onOpenNaming, listed } = mount();

    expect(await screen.findByText('Moves are listed separately: 5 planned, 2 approved.')).toBeTruthy();
    expect(screen.getByText('2 approved moves no longer count')).toBeTruthy();
    fireEvent.click(button('Go to Naming'));
    expect(onOpenNaming).toHaveBeenCalled();
    fireEvent.click(button('Show moves'));
    await waitFor(() => expect(listed().at(-1)?.get('type')).toBe('move_file'));
  });

  it('keeps the kind and the stage a workspace figure asked for', async () => {
    const { listed } = mount(move(null), { stage: 'approved_ready', type: 'move_file' });

    await waitFor(() => expect(listed().length).toBeGreaterThan(0));
    expect([listed()[0]?.get('type'), listed()[0]?.get('stage')]).toEqual(['move_file', 'approved_ready']);
  });

  it.each([
    'move_file_changed', 'template_changed', 'tags_changed', 'places_changed', 'destination_taken',
  ])('sends a move held back as %s to Naming, never to a simulation', async (code) => {
    const { onOpenNaming } = mount({
      ...move(code, { decision: { verdict: 'approved' }, needs_revalidation: code === 'tags_changed' }),
      predecessors: [], successors: [], conflicts: [], decision_history: [], previous_decisions: [],
    }, { type: 'move_file' });

    fireEvent.click(await screen.findByRole('button', { name: 'Review in/one.mp3' }));
    const drawer = within(await screen.findByRole('dialog'));
    fireEvent.click(await drawer.findByRole('button', { name: 'Go to Naming' }));

    expect(onOpenNaming).toHaveBeenCalled();
    expect(drawer.queryByRole('button', { name: 'Simulate again' })).toBeNull();
  });

  it('does not send a move whose file may be removed to be planned again, which would end it', async () => {
    mount({
      ...move('may_be_removed', { decision: { verdict: 'approved' }, needs_revalidation: true }),
      predecessors: [], successors: [], conflicts: [], decision_history: [], previous_decisions: [],
    }, { type: 'move_file' });

    fireEvent.click(await screen.findByRole('button', { name: 'Review in/one.mp3' }));
    const drawer = within(await screen.findByRole('dialog'));

    expect(await drawer.findByText(/counts again once the removal is rejected/)).toBeTruthy();
    expect(drawer.queryByRole('button', { name: 'Go to Naming' })).toBeNull();
  });
});
