// @vitest-environment jsdom
//
// WORK-009: projected values must never read as the files themselves, and the
// owner must be told when an approval stops counting.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { CataloguePage } from '../../src/pages/CataloguePage';
import { ProposalsPage } from '../../src/pages/ProposalsPage';
import { API, installDomPolyfills, json, mockFetch, renderWithProviders } from '../support/app';
import { listingWhere, mockCatalogue, playableFile, renderPage } from '../support/catalogue';

installDomPolyfills();

describe('the projected catalogue', () => {
  it('asks the list and the selection for the same view, and labels it', async () => {
    const net = mockCatalogue([
      playableFile('f1', {
        artist: 'New Artist',
        projected_changes: [
          { field: 'artist', observed: null, projected: 'New Artist', action_id: 'a1', approved: true },
        ],
      }),
    ]);
    renderPage(<CataloguePage />);
    await screen.findByText('New Artist');
    expect(screen.queryByText(/Your files have not changed/)).toBeNull();

    fireEvent.change(screen.getByLabelText('Showing'), { target: { value: 'approved' } });
    await listingWhere(net, (p) => p.get('view') === 'approved');
    expect(screen.getByText('Projected. Your files have not changed.')).toBeTruthy();
    expect(await screen.findByText('Changed. Now: empty')).toBeTruthy();

    const select = screen.getByRole<HTMLButtonElement>('button', { name: 'Select all matching' });
    await waitFor(() => expect(select.disabled).toBe(false));
    fireEvent.click(select);
    await waitFor(() => expect(net.selections()).toHaveLength(1));
    expect(JSON.parse(net.selections()[0]?.body ?? '{}')).toMatchObject({ view: 'approved' });
  });
});

const summary = {
  by_type: {}, by_status: { proposed: 1, stale: 0 }, by_decision: { undecided: 0, approved: 1, rejected: 0 },
  moves: { proposed: 0, undecided: 0, approved: 0, rejected: 0, lapsed: 0, approval_ended: 0 },
  contested: 0, conflicts: {}, conflicting_proposals: 0, files_affected: 1, inputs_changed: [],
  needs_revalidation: 1, approval_ended: 0, waiting: 0,
  last_run: {
    id: 'run1', job_id: 'j1', status: 'completed', error: null, started_at: '2026-12-27T09:00:00Z',
    finished_at: '2026-12-27T09:01:00Z', counters: { sets_held: 0 }, held: [],
  },
};

const approval = {
  id: 'd1', verdict: 'approved', source: 'owner', note: null, decided_at: '2026-12-27T10:00:00Z',
};

const row = {
  id: 'a1', type: 'set_tag_fields', facet: 'genre', status: 'proposed', evidence_class: 'bytes',
  confidence: 'proven', changes: [{ field: 'genre', before: null, after: 'House' }], reasons: [],
  target: { file_id: 'f1', revision_id: 'r1', path: 'Music/a1.flac' },
  counterpart: { file_id: 'f2', revision_id: 'r2', path: 'Copies/a1.flac' },
  conflict_count: 0, undecided_dependency_count: 0, decision: approval, blocked: null,
  blocked_message: null, contested: false, needs_revalidation: false, waiting_count: 0,
};

function routes() {
  return mockFetch({
    [`${API}/jobs`]: () => json({ jobs: [] }),
    [`${API}/simulations`]: () => json({ simulations: [] }),
    [`${API}/actions/summary`]: () => json(summary),
    [`${API}/actions`]: () => json({ actions: [row], total: 1, page: 1, pages: 1 }),
    [`${API}/actions/a1`]: () =>
      json({
        ...row, predecessors: [], conflicts: [], decision_history: [], previous_decisions: [],
        successors: [{ id: 'b2', type: 'quarantine_file', changes: [], target_path: 'Music/dependent.flac' }],
      }),
    [`${API}/actions/a1/decision/revoke`]: () =>
      json({ ...approval, dependents_flagged: { count: 1, action_ids: ['b2'] } }),
  });
}

describe('approvals that no longer stand', () => {
  it('says how many need revalidation and lists exactly those', async () => {
    const net = routes();
    renderWithProviders(<ProposalsPage />);
    expect(await screen.findByText('1 approval needs revalidation')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Show which need revalidation' }));
    await waitFor(() =>
      expect(
        net.requests.some(
          (r) => r.url.startsWith(`${API}/actions?`) && r.url.includes('decision=approved') &&
            r.url.includes('needs_revalidation=true'),
        ),
      ).toBe(true),
    );
  });

  it('shows which approvals a revoke left waiting', async () => {
    routes();
    renderWithProviders(<ProposalsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Review Music/a1.flac' }));
    const drawer = await screen.findByRole('dialog');
    fireEvent.click(await within(drawer).findByRole('button', { name: 'Revoke approval' }));
    const title = await within(drawer).findByText('Approval revoked. Other approvals depend on it');
    const alert = within(title.closest('[role="alert"]') as HTMLElement);
    expect(alert.getByText('Music/dependent.flac')).toBeTruthy();
  });
});
