// @vitest-environment jsdom
//
// Confirming a batch is the owner's yes to an exact list, so these guard when it
// is offered, what is sent, and what the owner is told was recorded.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { BatchPage } from '../../src/pages/BatchPage';
import {
  API, installDomPolyfills, json, mockFetch, renderWithProviders, type RouteHandler,
} from '../support/app';

installDomPolyfills();

const HASH = 'abcdef0123456789'.repeat(4);

const batch = (overrides: Record<string, unknown> = {}) => ({
  id: 'b1', state: 'draft', created_at: '2026-12-27T09:00:00Z', confirmed_at: null,
  confirmed_by: null, closed_at: null, operation_count: 3, files_affected: 2,
  by_type: { set_tag_fields: 3 }, dependency_count: 0, manifest_hash: HASH, ...overrides,
});

const confirmed = batch({ state: 'confirmed', confirmed_at: '2026-12-27T10:00:00Z', confirmed_by: 'owner' });

const readiness = (overrides: Record<string, unknown> = {}) => ({
  can_assemble: false, ready: { operations: 3, files_affected: 2, by_type: { set_tag_fields: 3 } },
  left_out: { total: 0, reasons: [] }, conflicts: { total: 0, action_ids: [], items: [] },
  open_batch: batch(), ...overrides,
});

const changes = (overrides: Record<string, unknown> = {}) => ({
  batch_id: 'b1', still_matches: true, total: 0, reasons: [], approved_since: 0,
  last_scan_at: null, items: [], page: 1, pages: 0, ...overrides,
});

function routes(extra: Record<string, RouteHandler> = {}) {
  return mockFetch({
    [`${API}/batches/readiness`]: () => json(readiness()),
    [`${API}/batches/b1/changes`]: () => json(changes()),
    [`${API}/batches/b1/operations`]: () => json({ operations: [], total: 0, page: 1, pages: 0 }),
    ...extra,
  });
}

const mount = (onOpenProposals = vi.fn()) =>
  renderWithProviders(<BatchPage onOpenProposals={onOpenProposals} />);

const button = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name });
const holds = () => screen.findByText(/Everything here still holds/);

async function confirmThroughDialog() {
  await waitFor(() => expect(button('Confirm batch').disabled).toBe(false));
  fireEvent.click(button('Confirm batch'));
  const dialog = await screen.findByRole('dialog');
  fireEvent.click(within(dialog).getByRole('button', { name: 'Confirm batch' }));
  // The page behind stays hidden from queries until the dialog has gone.
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
}

describe('what a batch was checked against', () => {
  it.each([
    ['2026-12-27T08:00:00Z', `, on ${new Date('2026-12-27T08:00:00Z').toLocaleString()}`],
    [null, ''],
  ])('says the last scan, and that later changes are not seen (%s)', async (at, when) => {
    routes({ [`${API}/batches/b1/changes`]: () => json(changes({ last_scan_at: at })) });
    mount();

    const said = await screen.findByText(/Files are checked against the last scan/);
    expect(said.textContent).toBe(
      `Files are checked against the last scan${when}. A change since then is not seen.`,
    );
  });
});

describe('putting a batch together', () => {
  it('is unavailable while approvals conflict, and names the proposals involved', async () => {
    const competing = (id: string) => ({
      id, type: 'set_tag_fields', facet: 'genre', status: 'proposed', decision: null,
      target_path: `Music/${id}.flac`,
    });
    routes({
      [`${API}/batches/readiness`]: () => json(readiness({
        open_batch: null,
        conflicts: {
          total: 1, action_ids: ['a1', 'a2'],
          items: [{
            kind: 'tag_value', key: 'k1', message: 'Two proposals set different genres.',
            competing: [competing('a1'), competing('a2')],
          }],
        },
      })),
    });
    const open = vi.fn();
    mount(open);
    await screen.findByText('Two proposals set different genres.');

    expect(screen.getByText(/Music\/a1\.flac/)).toBeTruthy();
    expect(screen.getByText(/Music\/a2\.flac/)).toBeTruthy();
    expect(button('Put together a batch').disabled).toBe(true);
    fireEvent.click(button('Show approved proposals with a conflict'));
    expect(open).toHaveBeenCalledWith(true);
  });

  it('is not offered again after an unanswered attempt until the state has been read', async () => {
    let answering = true;
    const net = routes({
      [`${API}/batches/readiness`]: () => answering
        ? json(readiness({ open_batch: null, can_assemble: true }))
        : json({ message: 'Bad gateway' }, 502),
      [`${API}/batches`]: () => {
        answering = false;
        return json({ message: 'Bad gateway' }, 502);
      },
    });
    mount();
    await screen.findByText(/Ready: 3 changes/);
    fireEvent.click(button('Put together a batch'));
    await screen.findByText('The outcome is unknown');
    expect(button('Put together a batch').disabled).toBe(true);

    answering = true;
    fireEvent.click(button('Check what happened'));
    await waitFor(() => expect(button('Put together a batch').disabled).toBe(false));
    expect(net.requests.filter((r) => r.method === 'POST')).toHaveLength(1);
  });
});

describe('confirming a batch', () => {
  it('sends the hash of the batch shown, then says nothing has been carried out', async () => {
    let done = false;
    const net = routes({
      [`${API}/batches/readiness`]: () => json(readiness({ open_batch: done ? confirmed : batch() })),
      [`${API}/batches/b1/confirm`]: () => {
        done = true;
        return json(confirmed);
      },
    });
    mount();
    await confirmThroughDialog();

    expect(await screen.findByText(/Confirmed by owner on .*Nothing has been carried out\./)).toBeTruthy();
    expect(net.requests.filter((r) => r.method === 'POST').map((r) => [r.url, r.body])).toEqual([
      [`${API}/batches/b1/confirm`, JSON.stringify({ manifest_hash: HASH })],
    ]);
  });

  it('is unavailable while the check is loading and after it has failed', async () => {
    let answer: (response: Response) => void = () => undefined;
    routes({
      [`${API}/batches/b1/changes`]: () => new Promise<Response>((resolve) => { answer = resolve; }),
    });
    mount();
    await screen.findByText('Checking that this still holds');
    expect(button('Confirm batch').disabled).toBe(true);

    answer(json({ message: 'Database unavailable' }, 503));
    await screen.findByText('Could not check this batch');
    expect(button('Confirm batch').disabled).toBe(true);
  });

  it('is unavailable when the batch no longer holds', async () => {
    routes({
      [`${API}/batches/b1/changes`]: () => json(changes({ still_matches: false, total: 1 })),
    });
    mount();
    await screen.findByText('No longer holds: 1 change');
    expect(button('Confirm batch').disabled).toBe(true);
  });

  it('shows why a changed batch was refused and stays unavailable', async () => {
    const net = routes({
      [`${API}/batches/b1/confirm`]: () => json({
        code: 'batch_changed', message: 'Some of this batch no longer holds.',
        changes: changes({
          still_matches: false, total: 2,
          reasons: [{ code: 'revision_changed', message: 'The file changed.', count: 2 }],
        }),
      }, 409),
    });
    mount();
    await confirmThroughDialog();

    expect(await screen.findByText('Some of this batch no longer holds.')).toBeTruthy();
    expect(screen.getByText('2: The file changed.')).toBeTruthy();
    // The re-read says it holds again; the refusal still has to be acknowledged.
    await waitFor(() => expect(net.requests.filter((r) => r.url.includes('/changes'))).toHaveLength(2));
    await holds();
    expect(button('Confirm batch').disabled).toBe(true);
  });

  it.each([
    ['a server error', () => json({ message: 'Bad gateway' }, 502)],
    ['a lost response', () => Promise.reject(new TypeError('Failed to fetch'))],
  ])('after %s, offers no retry until the state has been read again', async (_, fail) => {
    let reading = true;
    const net = routes({
      [`${API}/batches/readiness`]: () =>
        reading ? json(readiness()) : json({ message: 'Still down' }, 502),
      [`${API}/batches/b1/confirm`]: () => {
        reading = false;
        return fail();
      },
    });
    mount();
    await confirmThroughDialog();
    await screen.findByText('The outcome is unknown');
    expect(button('Confirm batch').disabled).toBe(true);

    fireEvent.click(button('Check what happened'));
    await screen.findByText(/Could not check:/);
    expect(button('Confirm batch').disabled).toBe(true);

    reading = true;
    fireEvent.click(button('Check what happened'));
    await waitFor(() => expect(button('Confirm batch').disabled).toBe(false));
    expect(net.requests.filter((r) => r.method === 'POST')).toHaveLength(1);
  });
});
