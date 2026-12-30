// @vitest-environment jsdom
//
// Tag problems and credit tidying on the Metadata page: each count opens the list it
// counted, and switching off says what stops counting before it does (ADR-0070, 0075).
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import type { CreditFormat, ProblemKind, ProblemSummary } from '../../src/api';
import { MetadataPage } from '../../src/pages/MetadataPage';
import { PlaybackProvider } from '../../src/playback/PlaybackProvider';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, renderWithProviders, type RouteHandler,
} from '../support/app';

installDomPolyfills();

const none = { now: 0, once_approved: 0 };

function problems(overrides: Partial<ProblemSummary> = {}): ProblemSummary {
  const kinds: Record<ProblemKind, { now: number; once_approved: number }> = {
    placeholder: { now: 7, once_approved: 4 },
    malformed: { now: 2, once_approved: 2 },
    conflicting: none,
    spelled: none,
    credit: none,
  };
  return { kinds, simulated_at: '2026-12-28T09:00:00Z', behind: false, ...overrides };
}

const provider = {
  provider: { key: 'musicbrainz', name: 'MusicBrainz', enabled: false, changed_at: null },
  sound: {
    key: 'acoustid', name: 'AcoustID', enabled: false, changed_at: null, configured: false,
    missing: [], refused: null,
  },
  covers: {
    key: 'coverartarchive', name: 'Cover Art Archive', enabled: false, changed_at: null,
    refused: null,
  },
  counts: {
    matched: 0, ambiguous: 0, unmatched: 0, accepted: 0, none_right: 0, needs_another_look: 0,
    out_of_date: 0, not_looked_up: 0,
  },
  lookup: null,
};

const projection = {
  simulated: true,
  metrics: [{ key: 'missing_artist', observed: 5, approved: 3, all_proposed: 1 }],
};

const listed = {
  total: 1, page: 1, page_size: 50, pages: 1,
  files: [{
    file_id: 'f1', relative_path: 'in/3.mp3', artist: 'Unknown Artist', title: 'Three',
    problems: [{
      field: 'artist', kind: 'placeholder', reason: 'stands_for_unknown', value: 'Unknown Artist',
      reason_text: 'This stands for an unknown value.', other: null, other_file_id: null,
    }],
  }],
};

function mount(
  summary: ProblemSummary,
  format: CreditFormat = { mode: 'feat_in_title', version: 1, approvals_resting: 0 },
  routes: Record<string, RouteHandler> = {},
) {
  const net = mockFetch(
    appRoutes({
      [`${API}/metadata/summary`]: () => json(provider),
      [`${API}/metadata/problems/summary`]: () => json(summary),
      [`${API}/metadata/problems`]: () => json(listed),
      [`${API}/catalogue/projection`]: () => json(projection),
      [`${API}/metadata/credit-format`]: () => json(format),
      ...routes,
    }),
  );
  const onOpenCatalogue = vi.fn();
  renderWithProviders(
    <PlaybackProvider>
      <MetadataPage onOpenCatalogue={onOpenCatalogue} />
    </PlaybackProvider>,
  );
  const lists = () =>
    net.requests
      .filter((r) => /\/metadata\/problems\?/.test(r.url))
      .map((r) => new URL(r.url, 'http://x').searchParams)
      .map((query) => `${query.get('kind')} ${query.get('view')}`);
  return { ...net, onOpenCatalogue, lists };
}

const click = async (name: string | RegExp) =>
  fireEvent.click(await screen.findByRole('button', { name }));

it('opens the list behind each count in the view that was counted', async () => {
  // Chrome's returns a promise, which closing one list must not try to call.
  const scroll = vi.fn<() => unknown>(() => Promise.resolve());
  Reflect.set(window.HTMLElement.prototype, 'scrollIntoView', scroll);
  const net = mount(problems());

  await click('Stand-in values, such as "Track 01", once approved: 4');
  expect(await screen.findByText('This stands for an unknown value.')).toBeTruthy();
  await click('Damaged or impossible values, now: 2');

  expect(
    await screen.findByRole('heading', { name: 'Damaged or impossible values: now' }),
  ).toBeTruthy();
  await waitFor(() => expect(net.lists()).toEqual(['placeholder approved', 'malformed now']));
  expect(scroll).toHaveBeenCalledTimes(2);
});

it("sends missing values to the Catalogue's own lists", async () => {
  const net = mount(problems());

  await click('Missing artist, now: 5');
  await click('Missing artist, once approved: 3');

  expect(net.onOpenCatalogue.mock.calls).toEqual([
    [{ issue: 'missing_artist', view: 'observed' }],
    [{ issue: 'missing_artist', view: 'approved' }],
  ]);
  expect(net.lists()).toEqual([]);
});

it('counts only missing values before a first simulation', async () => {
  mount(problems({ simulated_at: null }));

  expect(await screen.findByText('Run a simulation to check your tags.')).toBeTruthy();
  expect(await screen.findByRole('button', { name: 'Missing artist, now: 5' })).toBeTruthy();
  expect(screen.queryByText('Damaged or impossible values')).toBeNull();
});

it('says when the problems are older than a change', async () => {
  mount(problems({ behind: true }));

  expect(await screen.findByText(/As of the simulation on .*Something has\s+changed since/)).toBeTruthy();
});

it('says how many approvals stop counting before switching tidying off', async () => {
  const format: CreditFormat = { mode: 'feat_in_title', version: 4, approvals_resting: 3 };
  const url = `${API}/metadata/credit-format`;
  const net = mount(problems(), format, {
    [url]: ({ method }) =>
      method === 'PUT'
        ? json({ code: 'credit_format_changed', message: 'This setting has changed.' }, 409)
        : json(format),
  });
  const puts = () => net.requests.filter((r) => r.method === 'PUT').map((r) => r.body);
  const toggle = () => screen.findByRole<HTMLInputElement>('switch', { name: /featured artists/ });

  fireEvent.click(await toggle());
  expect(screen.getByText('3 approvals of these changes will stop counting.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(puts()).toEqual([]);

  fireEvent.click(await toggle());
  await click('Turn off');

  expect(await screen.findByText('This setting has changed.')).toBeTruthy();
  expect(puts()).toEqual(['{"mode":"keep","expected_version":4}']);
  expect((await toggle()).checked).toBe(true);
  expect(screen.queryByText('Simulate to update the proposals.')).toBeNull();
});

it("shows a track's problems, naming no field for an unclear credit", async () => {
  mount(problems(), undefined, {
    [`${API}/metadata/files/f1`]: () =>
      json({
        file: { file_id: 'f1', relative_path: 'in/3.mp3', playable: false, title: 'Three' },
        state: 'not_looked_up', status: null, reason: null, looked_up_at: null, revision_id: 'r1',
        answers: { match: null, rejected: [], fields: {} }, current: {}, asked: null, album: null,
        candidates: [],
        problems: [
          ...(listed.files[0]?.problems ?? []),
          {
            field: 'credit', kind: 'credit', reason: 'may_mean_feet', value: 'Swim 20 ft Deep',
            reason_text: '"ft" may mean feet here.', other: null, other_file_id: null,
          },
        ],
      }),
  });
  await click('Stand-in values, such as "Track 01", now: 7');

  fireEvent.click(await screen.findByText('in/3.mp3'));

  const shown = within(await screen.findByRole('group', { name: 'Problems' }));
  expect(shown.getByText('This stands for an unknown value.')).toBeTruthy();
  expect(shown.getByText('"ft" may mean feet here.')).toBeTruthy();
  expect(shown.getByText('Unknown Artist')).toBeTruthy();
  expect(shown.queryByText('Swim 20 ft Deep')).toBeNull();
});
