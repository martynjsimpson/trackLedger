// @vitest-environment jsdom
//
// Proposal review records the owner's decisions, so these guard what is sent and
// what the owner is told was, or will be, decided.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ProposalsPage } from '../../src/pages/ProposalsPage';
import {
  API, installDomPolyfills, json, mockFetch, renderWithProviders, type RecordedRequest,
  type RouteHandler,
} from '../support/app';

installDomPolyfills();

const run = (overrides: Record<string, unknown> = {}) => ({
  id: 'run1', job_id: 'j1', status: 'completed', error: null, started_at: '2026-12-27T09:00:00Z',
  finished_at: '2026-12-27T09:01:00Z', counters: { proposals_current: 3, sets_considered: 3, sets_held: 0 },
  held: [], path_proposals: { produced: false, reason: 'x' }, ...overrides,
});

const summary = {
  by_type: {}, by_status: { proposed: 3, stale: 0 }, by_decision: { undecided: 3, approved: 0, rejected: 0 },
  contested: 0, conflicts: {}, conflicting_proposals: 0, files_affected: 3, last_run: run(), inputs_changed: [],
  moves: { proposed: 0, undecided: 0, approved: 0, rejected: 0, lapsed: 0, approval_ended: 0 },
};

const genre = (after: string) => [{ field: 'genre', before: null, after }];

const proposal = (id: string, overrides: Record<string, unknown> = {}) => ({
  id, type: 'set_tag_fields', facet: 'genre', status: 'proposed', stale_reason: null, evidence_class: 'bytes',
  confidence: 'proven', changes: genre('House'), reasons: [{ code: 'fills_blank', message: 'Fills a blank.' }],
  target: { file_id: 'f1', revision_id: 'r1', path: `Music/${id}.flac` },
  counterpart: { file_id: 'f2', revision_id: 'r2', path: `Copies/${id}.flac` },
  conflict_count: 0, dependency_count: 0, undecided_dependency_count: 0, source_changed: false,
  decision: null, blocked: null, blocked_message: null, contested: false, ...overrides,
});

const detail = (overrides: Record<string, unknown> = {}) => ({
  ...proposal('a1'), predecessors: [], successors: [], conflicts: [], decision_history: [],
  previous_decisions: [], ...overrides,
});

const approval = {
  id: 'd1', verdict: 'approved', source: 'owner', note: null, decided_at: '2026-12-27T10:00:00Z',
  revoked_at: null, revoke_reason: null,
};

function routes(extra: Record<string, RouteHandler> = {}) {
  return mockFetch({
    [`${API}/jobs`]: () => json({ jobs: [] }),
    [`${API}/simulations`]: () => json({ simulations: [run()] }),
    [`${API}/actions/summary`]: () => json(summary),
    [`${API}/actions`]: () => json({ actions: [proposal('a1')], total: 1, page: 1, pages: 1 }),
    ...extra,
  });
}

const posts = (requests: RecordedRequest[]) =>
  requests.filter((r) => r.method === 'POST').map((r) => [r.url, r.body === null ? null : (JSON.parse(r.body) as unknown)]);

const button = (name: string | RegExp) => screen.getByRole<HTMLButtonElement>('button', { name });
const choose = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const tick = (name: string) => fireEvent.click(screen.getByRole('checkbox', { name }));

describe('deciding many at once', () => {
  it('needs one kind of change and ticked evidence, and forgets the ticks when a filter changes', async () => {
    routes();
    renderWithProviders(<ProposalsPage />);
    await screen.findByText('Decide many at once');

    tick('Identical files');
    expect(button('Approve…').disabled).toBe(true);
    expect(button('Reject…').disabled).toBe(true);
    choose('Kind of change', 'set_tag_fields');
    expect(button('Approve…').disabled).toBe(true);
    tick('Identical files');
    expect(button('Approve…').disabled).toBe(false);

    choose('What it changes', 'genre');
    expect(screen.getByRole<HTMLInputElement>('checkbox', { name: 'Identical files' }).checked).toBe(false);
    expect(button('Approve…').disabled).toBe(true);
  });

  it('confirms only the previewed count, and after a refusal changes nothing and does not retry', async () => {
    const preview = `${API}/actions/decisions/previews`;
    const net = routes({
      [preview]: () => json({
        id: 'pv1', verb: 'approve', type: 'set_tag_fields', evidence_classes: ['decoded'],
        expires_at: '2026-12-27T12:00:00Z', matched: 12, eligible: 9, files_affected: 7, groups_affected: 5,
        exceptions: [{ code: 'conflicting', message: 'These contradict another proposal.', count: 3 }],
        notices: [],
      }, 201),
      [`${preview}/pv1/items`]: ({ url }) => {
        const view = new URL(url, 'http://x').searchParams.get('view');
        const page = { total: 1, page: 1, pages: 1 };
        if (view === 'groups') {
          return json({ ...page, groups: [{ group_keys: ['g'], paths: ['Group/one.flac'], count: 2 }] });
        }
        if (view === 'files') return json({ ...page, files: [{ path: 'File/two.flac', count: 2 }] });
        return json({ ...page, items: [] });
      },
      [`${preview}/pv1/confirm`]: () =>
        json({ code: 'preview_expired', message: 'This preview has expired.' }, 409),
    });
    renderWithProviders(<ProposalsPage />);
    await screen.findByText('Decide many at once');
    choose('Kind of change', 'set_tag_fields');
    tick('Identical when decoded');
    fireEvent.click(button('Approve…'));

    const dialog = await screen.findByRole('dialog');
    const inside = within(dialog);
    expect(inside.getByText('9 proposals will be approved')).toBeTruthy();
    expect(inside.getByText(/These contradict another proposal/).textContent).toContain('3');
    fireEvent.click(inside.getByRole('radio', { name: 'Groups' }));
    expect(await inside.findByText('Group/one.flac')).toBeTruthy();
    fireEvent.click(inside.getByRole('radio', { name: 'Files' }));
    expect(await inside.findByText('File/two.flac')).toBeTruthy();

    const confirm = inside.getByRole<HTMLButtonElement>('button', { name: 'Approve 9 proposals' });
    fireEvent.click(confirm);
    expect(await inside.findByText('Nothing was changed')).toBeTruthy();
    expect(inside.getByText('This preview has expired.')).toBeTruthy();
    await waitFor(() => expect(confirm.disabled).toBe(true));
    fireEvent.click(confirm);

    expect(posts(net.requests)).toEqual([
      [preview, { verb: 'approve', type: 'set_tag_fields', evidence_classes: ['decoded'] }],
      [`${preview}/pv1/confirm`, { expected_count: 9 }],
    ]);
  });

  async function confirmWithNoAnswer(stored: Record<string, unknown>) {
    const preview = `${API}/actions/decisions/previews`;
    const shown = {
      id: 'pv1', verb: 'approve', type: 'set_tag_fields', evidence_classes: ['bytes'],
      expires_at: '2026-12-27T12:00:00Z', matched: 9, eligible: 9, files_affected: 7, groups_affected: 5,
      exceptions: [], notices: [],
    };
    const net = routes({
      [preview]: () => json(shown, 201),
      [`${preview}/pv1`]: () => json({ ...shown, ...stored }),
      [`${preview}/pv1/items`]: () => json({ total: 0, page: 1, pages: 0, items: [] }),
      [`${preview}/pv1/confirm`]: () => json({ message: 'Server error.' }, 500),
    });
    renderWithProviders(<ProposalsPage />);
    await screen.findByText('Decide many at once');
    choose('Kind of change', 'set_tag_fields');
    tick('Identical files');
    fireEvent.click(button('Approve…'));
    const inside = within(await screen.findByRole('dialog'));
    fireEvent.click(inside.getByRole('button', { name: 'Approve 9 proposals' }));
    expect(await inside.findByText('The outcome is unknown')).toBeTruthy();
    expect(inside.queryByText('Nothing was changed')).toBeNull();
    fireEvent.click(inside.getByRole('button', { name: 'Check the result' }));
    return { net, inside };
  }

  it('shows the recorded result when checking finds an unanswered confirm was saved', async () => {
    const { inside } = await confirmWithNoAnswer({
      state: 'confirmed',
      result: { applied: 8, skipped: 1, skips: [], confirmed_at: '2026-12-27T11:00:00Z' },
    });
    expect(await inside.findByText(/Approved 8 proposals\. Skipped 1\./)).toBeTruthy();
    expect(inside.queryByRole('button', { name: 'Approve 9 proposals' })).toBeNull();
  });

  it('lets the owner confirm again when checking finds nothing was recorded', async () => {
    const { net, inside } = await confirmWithNoAnswer({ state: 'open', result: null });
    expect(await inside.findByText('Not recorded yet')).toBeTruthy();
    fireEvent.click(inside.getByRole('button', { name: 'Approve 9 proposals' }));
    await waitFor(() =>
      expect(posts(net.requests).filter(([url]) => String(url).endsWith('/confirm'))).toHaveLength(2),
    );
  });
});

describe('deciding one proposal', () => {
  const rival = (id: string, after: string, overrides: Record<string, unknown> = {}) => ({
    id, is_this: false, type: 'set_tag_fields', facet: 'genre', status: 'proposed', changes: genre(after),
    target_path: `Music/${id}.flac`, counterpart_path: `Copies/${id}.flac`, opposes: true, decision: null,
    ...overrides,
  });
  const conflicted = (competing: unknown[]) =>
    detail({
      blocked: 'conflicting', blocked_message: 'Another proposal disagrees.',
      conflicts: [{ kind: 'competing_values', key: 'k', message: 'These disagree.', competing }],
    });

  async function open(net: Record<string, RouteHandler>) {
    const made = routes(net);
    renderWithProviders(<ProposalsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Review Music/a1.flac' }));
    const drawer = await screen.findByRole('dialog');
    await within(drawer).findByText('Why this is proposed');
    return made;
  }

  it('lists what choosing one will reject, and rejects only the undecided opponents', async () => {
    const net = await open({
      [`${API}/actions/a1`]: () => json(conflicted([
        rival('a1', 'House', { is_this: true, opposes: false }),
        rival('a2', 'Techno'),
        rival('a3', 'Garage'),
        rival('agrees', 'House', { opposes: false }),
        rival('gone', 'Dub', { decision: { ...approval, verdict: 'rejected' } }),
      ])),
      [`${API}/actions/a1/decision`]: () => json({ id: 'd2', verdict: 'approved', rejected_competing: [] }),
    });

    fireEvent.click(button('Choose this one'));
    const confirm = button('Approve this and reject 2');
    const listed = within(confirm.closest('[role="alert"]') as HTMLElement)
      .getAllByRole('listitem')
      .map((item) => item.textContent ?? '');
    expect(listed).toHaveLength(2);
    expect(listed[0]).toContain('Music/a2.flac');
    expect(listed[1]).toContain('Music/a3.flac');
    fireEvent.click(confirm);

    await waitFor(() =>
      expect(posts(net.requests)).toEqual([
        [`${API}/actions/a1/decision`, { verdict: 'approved', reject_competing: ['a2', 'a3'] }],
      ]),
    );
  });

  it('will not override an opponent that is already approved', async () => {
    await open({
      [`${API}/actions/a1`]: () =>
        json(conflicted([rival('a2', 'Techno', { decision: approval }), rival('a3', 'Garage')])),
    });
    expect(button('Choose this one').disabled).toBe(true);
  });

  it('refuses to approve a blocked proposal and says why', async () => {
    await open({
      [`${API}/actions/a1`]: () => json(detail({
        blocked: 'rules_changed', blocked_message: 'The rules changed since this was proposed.',
      })),
    });
    expect(button('Approve').disabled).toBe(true);
    expect(within(screen.getByRole('dialog')).getByText('The rules changed since this was proposed.')).toBeTruthy();
  });

  it('does not claim nothing changed when no answer arrives, and reloads the proposal', async () => {
    const net = await open({
      [`${API}/actions/a1`]: () => json(detail()),
      [`${API}/actions/a1/decision`]: () => json({ message: 'Server error.' }, 500),
    });
    const reads = () => net.requests.filter((r) => r.url === `${API}/actions/a1`).length;
    const before = reads();
    fireEvent.click(button('Approve'));
    expect(await screen.findByText('The outcome is unknown')).toBeTruthy();
    expect(screen.queryByText('Nothing was changed')).toBeNull();
    await waitFor(() => expect(reads()).toBeGreaterThan(before));
  });

  it('revokes an approval and keeps the revoked row in the history', async () => {
    let revoked = false;
    const net = await open({
      [`${API}/actions/a1`]: () => json(revoked
        ? detail({ decision_history: [
            { ...approval, revoked_at: '2026-12-27T11:00:00Z', revoke_reason: 'owner_revoked' },
          ] })
        : detail({ decision: approval, decision_history: [approval] })),
      [`${API}/actions/a1/decision/revoke`]: () => {
        revoked = true;
        return json(approval);
      },
    });
    fireEvent.click(button('Revoke approval'));
    expect(await screen.findByText(/Revoked .*: you withdrew it/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Revoke approval' })).toBeNull();
    expect(posts(net.requests)).toEqual([[`${API}/actions/a1/decision/revoke`, null]]);
  });
});

describe('a simulation that failed', () => {
  it('says the previous result still stands and keeps it on screen', async () => {
    routes({
      [`${API}/simulations`]: () =>
        json({ simulations: [run({ status: 'failed', error: 'worker stopped' })] }),
    });
    renderWithProviders(<ProposalsPage />);
    expect(await screen.findByText('The previous result still stands.')).toBeTruthy();
    expect(await screen.findByRole('button', { name: 'Review Music/a1.flac' })).toBeTruthy();
  });
});

it.each([
  ['an accepted match', { recording_id: 'm1', url: 'https://musicbrainz.org/recording/m1' }, 1],
  ['no match', undefined, 0],
])('warns that rejecting a tidied credit turns down a spelling, with %s', async (_, match, shown) => {
  routes({
    [`${API}/actions/a1`]: () =>
      json(detail({
        facet: 'credit', evidence_class: 'credit_format', confidence: 'rule_accepted',
        evidence: { match },
        changes: [
          { field: 'artist', before: 'A feat. B', after: 'A' },
          { field: 'title', before: 'T', after: 'T (feat. B)' },
        ],
      })),
  });
  renderWithProviders(<ProposalsPage />);

  fireEvent.click(await screen.findByRole('button', { name: 'Review Music/a1.flac' }));
  const drawer = within(await screen.findByRole('dialog'));

  expect(await drawer.findByText(/Evidence: Tidied credit/)).toBeTruthy();
  expect(drawer.queryAllByText(/Rejecting it turns that down too/)).toHaveLength(shown);
});
