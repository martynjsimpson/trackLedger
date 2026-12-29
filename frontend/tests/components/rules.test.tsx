// @vitest-environment jsdom
//
// Accepting from a stored preview, saving a rule and asking by hand: each sends
// exactly what the owner was shown (ADR-0081, ADR-0083).
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { expect, it } from 'vitest';

import { AcceptDialog } from '../../src/components/AcceptDialog';
import { ManualSearch } from '../../src/components/ManualSearch';
import { RuleForm } from '../../src/components/RuleForm';
import type { MetadataDetail } from '../../src/api';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, renderWithProviders, type RouteHandler,
} from '../support/app';

installDomPolyfills();

function mount(ui: Parameters<typeof renderWithProviders>[0], routes: Record<string, RouteHandler>) {
  const net = mockFetch(appRoutes(routes));
  renderWithProviders(ui);
  const bodies = (method: string, path: string) =>
    net.requests
      .filter((r) => r.method === method && r.url === `${API}${path}`)
      .map((r) => JSON.parse(r.body ?? 'null') as unknown);
  return { ...net, bodies };
}

const refusal = (code: string, message: string) => json({ code, message }, 409);

const item = (id: string) => ({
  file_id: id, relative_path: `House/${id}.mp3`, artist: 'SOLO', title: id, new_artist: null,
  new_title: null, strength: 'agrees', changes: 'nothing', left_out: false,
});

it('keeps a track left out when a refused acceptance takes a new preview', async () => {
  let made = 0;
  const net = mount(<AcceptDialog filter={{}} onClose={() => {}} />, {
    [`${API}/metadata/accept-previews`]: () => {
      made += 1;
      return json({
        id: `p${made}`, matched: 3, eligible: 3, left_out: 0, rule_suggestion: null,
        respelled: { artist: 0, title: 0 }, exceptions: [], expires_at: '2030-01-01T00:00:00Z',
      }, 201);
    },
    [`${API}/metadata/accept-previews/p1/leave-out`]: () => json({ eligible: 2, left_out: 1 }),
    [`${API}/metadata/accept-previews/p2/leave-out`]: () => json({ eligible: 2, left_out: 1 }),
    [`${API}/metadata/accept-previews/p1/confirm`]: () =>
      refusal('preview_expired', 'This preview has expired. Take a new one.'),
    [`${API}/metadata/accept-previews/p2/confirm`]: () =>
      json({ applied: 2, skipped: 0, left_out: 1, skips: [], confirmed_at: null }),
    [`${API}/metadata/accept-previews/`]: () =>
      json({ total: 1, page: 1, page_size: 24, pages: 1, items: [item('a')] }),
  });

  fireEvent.click(await screen.findByRole('button', { name: 'Leave out' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Accept 2 matches' }));
  expect(await screen.findByText(/This preview has expired/)).toBeTruthy();
  await waitFor(() =>
    expect(net.bodies('POST', '/metadata/accept-previews/p2/leave-out')).toEqual([
      { file_ids: ['a'], left_out: true },
    ]));
  const accept = screen.getByRole('button', { name: 'Accept 2 matches' });
  await waitFor(() => expect(accept).toHaveProperty('disabled', false));
  fireEvent.click(accept);

  expect(await screen.findByText('Accepted 2 matches. Skipped 0. Left out 1.')).toBeTruthy();
});

it('shows the next part of the same sample', async () => {
  const net = mount(<AcceptDialog filter={{}} onClose={() => {}} />, {
    [`${API}/metadata/accept-previews`]: () =>
      json({
        id: 'p1', matched: 30, eligible: 30, left_out: 0, rule_suggestion: null,
        respelled: { artist: 0, title: 0 }, exceptions: [], expires_at: '2030-01-01T00:00:00Z',
      }, 201),
    [`${API}/metadata/accept-previews/p1/sample`]: () =>
      json({ total: 30, page: 1, page_size: 24, pages: 2, items: [item('a')] }),
  });

  fireEvent.click(await screen.findByRole('button', { name: 'Show others' }));

  await waitFor(() =>
    expect(net.requests.some((r) => r.url.endsWith('/p1/sample?page=2'))).toBe(true));
});

it('saves a rule only with a name, and asks again when what it covers moved', async () => {
  let looked = 0;
  const net = mount(
    <RuleForm
      initial={{ name: '', kind: 'accept_match', folder: 'House', settings: {} }}
      onClose={() => {}}
    />,
    {
      [`${API}/metadata/rules/preview`]: () => {
        looked += 1;
        return json({ digest: `d${looked}`, sentence: 'In House/.', covers: looked, approvals_ending: 0 });
      },
      [`${API}/metadata/rules`]: () => refusal('tracks_changed', 'Look again.'),
    },
  );

  expect(await screen.findByText('Covers 1 track now.')).toBeTruthy();
  const save = screen.getByRole('button', { name: 'Save rule' });
  expect(save).toHaveProperty('disabled', true);
  fireEvent.change(screen.getByRole('textbox', { name: /^Name/ }), { target: { value: ' Home ' } });
  fireEvent.click(save);

  expect(await screen.findByText('Covers 2 tracks now.')).toBeTruthy();
  expect(net.bodies('POST', '/metadata/rules')).toEqual([{
    kind: 'accept_match', folder: 'House', name: 'Home', digest: 'd1',
    settings: { strengths: ['named', 'agrees'], respell: [] },
  }]);
});

it('tries a search that did not finish again with the same words', async () => {
  const data = {
    file: { file_id: 'f1' },
    current: { artist: 'Tag', title: 'Tag' },
    search: {
      kind: 'words', artist: 'Typed', title: 'Words', recording_id: null, status: 'failed',
      reason: 'provider_busy', reason_text: 'MusicBrainz was too busy.', candidates: [],
    },
  } as unknown as MetadataDetail;
  const net = mount(<ManualSearch data={data} offered bySound={false} result={() => null} />, {
    [`${API}/metadata/files/f1/searches`]: () => json(data, 202),
  });

  const card = screen.getByRole('group', { name: 'Search by hand' });
  expect(within(card).getByText('MusicBrainz was too busy.')).toBeTruthy();
  fireEvent.click(within(card).getByRole('button', { name: 'Try again' }));

  await waitFor(() =>
    expect(net.bodies('POST', '/metadata/files/f1/searches')).toEqual([
      { artist: 'Typed', title: 'Words' },
    ]));
});
