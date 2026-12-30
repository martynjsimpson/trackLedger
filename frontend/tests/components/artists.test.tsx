// @vitest-environment jsdom
//
// One name for an artist: what the preview and the save carry, a refused save, undo, and
// the way in from a spelling problem (ADR-0076 to 0079).
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { expect, it } from 'vitest';

import type { ArtistDetail, ArtistSpelling } from '../../src/api';
import { MetadataPage } from '../../src/pages/MetadataPage';
import { PlaybackProvider } from '../../src/playback/PlaybackProvider';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, renderWithProviders, type RouteHandler,
} from '../support/app';

installDomPolyfills();

const ARTISTS = `${API}/metadata/artists`;

const spelling = (
  text: string, fallback: 'change' | 'keep', tracks = 1,
): ArtistSpelling => ({
  spelling: text, tracks, sources: ['file'], action: null, default: fallback,
});

function detail(id: string, name: string, overrides: Partial<ArtistDetail> = {}): ArtistDetail {
  return {
    provider: 'musicbrainz', artist_id: id, name, provider_name: name, disambiguation: null,
    url: `https://musicbrainz.org/artist/${id}`, tracks: 3, not_found: 0, shares_name: false,
    spellings: [spelling(name.toUpperCase(), 'change', 2), spelling(`${name} Alias`, 'keep')],
    unmatched: [
      { spelling: name.toLowerCase(), tracks: 4, chosen: false, shared: false },
    ],
    mapping: null, history: [], simulated_at: '2026-12-28T09:00:00Z', behind: false,
    ...overrides,
  };
}

const counts = { several_spellings: 2, new_spelling: 0, chosen: 0, all: 2 };

function mount(routes: Record<string, RouteHandler>) {
  const net = mockFetch(
    appRoutes({
      [`${API}/metadata/summary`]: () =>
        json({
          provider: { key: 'musicbrainz', name: 'MusicBrainz', enabled: true, changed_at: null },
          sound: {
            key: 'acoustid', name: 'AcoustID', enabled: false, changed_at: null, configured: false,
            missing: [], refused: null,
          },
          covers: {
            key: 'coverartarchive', name: 'Cover Art Archive', enabled: false, changed_at: null,
            refused: null,
          },
          counts: {
            matched: 0, ambiguous: 0, unmatched: 0, accepted: 3, none_right: 0,
            needs_another_look: 0, out_of_date: 0, not_looked_up: 0,
          },
          lookup: null,
        }),
      [`${ARTISTS}/summary`]: () =>
        json({ counts, simulated_at: '2026-12-28T09:00:00Z', behind: false }),
      [ARTISTS]: () =>
        json({
          total: 2, page: 1, page_size: 50, pages: 1,
          artists: ['one', 'two'].map((id) => ({
            ...detail(id, `Artist ${id}`), spellings: 2, new_spellings: 0, mapping: null,
          })),
        }),
      ...routes,
    }),
  );
  renderWithProviders(
    <PlaybackProvider>
      <MetadataPage />
    </PlaybackProvider>,
  );
  return net;
}

const tracks: RouteHandler = () =>
  json({ total: 0, page: 1, page_size: 50, pages: 0, tracks: [] });

const click = async (name: string | RegExp) =>
  fireEvent.click(await screen.findByRole('button', { name }));

it('sends each spelling as chosen, counts again after a refusal, and can stop', async () => {
  const path = `${ARTISTS}/musicbrainz/one`;
  const mapping = {
    id: 'm1', name: 'Artist one', change: ['ARTIST ONE'], keep: ['Artist one Alias'],
    unmatched: ['artist one'], decided_at: '2026-12-28T09:00:00Z',
  };
  let previews = 0;
  const net = mount({
    [path]: () => json(detail('one', 'Artist one')),
    [`${path}/tracks`]: tracks,
    [`${path}/preview`]: () => {
      previews += 1;
      return json({
        name: 'Artist one', tracks: 3, spellings: [], to_change: previews, to_change_unmatched: 0,
        kept: 1, not_found: 0, unmatched: [], approvals_replaced: 0, seen: `seen-${previews}`,
      });
    },
    [`${path}/mapping`]: (request) =>
      request.body?.includes('seen-1')
        ? json({ code: 'tracks_changed', message: 'The tracks have changed.' }, 409)
        : json(detail('one', 'Artist one', { mapping })),
    [`${path}/mapping/m1/undo`]: () => json(detail('one', 'Artist one')),
  });
  const posted = (suffix: string) =>
    net.requests
      .filter((r) => r.method === 'POST' && r.url === `${path}/${suffix}`)
      .map((r) => JSON.parse(r.body ?? 'null') as unknown);
  const chosen = {
    name: 'Artist one', change: ['ARTIST ONE'], keep: ['Artist one Alias'],
    unmatched: ['artist one'],
  };

  fireEvent.click(await screen.findByRole('tab', { name: 'Artists' }));
  await click('Artist one');
  // Never ticked beforehand.
  const tick = await screen.findByRole<HTMLInputElement>('checkbox', { name: /also written/ });
  expect(tick.checked).toBe(false);
  fireEvent.click(tick);
  await click('Preview');
  const dialog = within(await screen.findByRole('dialog'));
  expect(await dialog.findByText(/^1 track will get a proposal/)).toBeTruthy();

  fireEvent.click(dialog.getByRole('button', { name: 'Use this name' }));
  expect(await dialog.findByText('The tracks have changed.')).toBeTruthy();
  expect(await dialog.findByText(/^2 tracks will get a proposal/)).toBeTruthy();
  await waitFor(() =>
    expect(
      dialog.getByRole('button', { name: 'Use this name' }).hasAttribute('disabled'),
    ).toBe(false),
  );
  fireEvent.click(dialog.getByRole('button', { name: 'Use this name' }));

  await click('Stop using this name');
  expect(posted('preview')).toEqual([chosen, chosen]);
  expect(posted('mapping')).toEqual([
    { ...chosen, seen: 'seen-1' },
    { ...chosen, seen: 'seen-2' },
  ]);
  await click('Stop');
  await waitFor(() =>
    expect(screen.queryByRole('button', { name: 'Stop using this name' })).toBeNull(),
  );
  expect(posted('mapping/m1/undo')).toHaveLength(1);
});

it('starts the next artist with its own name and ticks', async () => {
  mount({
    [`${ARTISTS}/musicbrainz/one`]: () => json(detail('one', 'Artist one')),
    [`${ARTISTS}/musicbrainz/two`]: () => json(detail('two', 'Artist two')),
    [`${ARTISTS}/musicbrainz/one/tracks`]: tracks,
    [`${ARTISTS}/musicbrainz/two/tracks`]: tracks,
  });
  const name = () => screen.findByRole<HTMLInputElement>('textbox', { name: 'Name to use' });

  fireEvent.click(await screen.findByRole('tab', { name: 'Artists' }));
  await click('Artist one');
  fireEvent.change(await name(), { target: { value: 'Typed' } });
  fireEvent.click(screen.getByRole('checkbox', { name: /also written/ }));
  await click('Back to artists');
  await click('Artist two');

  expect((await name()).value).toBe('Artist two');
  expect(screen.getByRole<HTMLInputElement>('checkbox', { name: /also written/ }).checked).toBe(
    false,
  );
});

it('goes from a spelling problem to the artist without opening the track', async () => {
  const net = mount({
    [`${API}/metadata/problems/summary`]: () => {
      const none = { now: 0, once_approved: 0 };
      return json({
        kinds: {
          placeholder: none, malformed: none, conflicting: none, credit: none,
          spelled: { now: 1, once_approved: 1 },
        },
        simulated_at: '2026-12-28T09:00:00Z', behind: false,
      });
    },
    [`${API}/metadata/problems`]: () =>
      json({
        total: 1, page: 1, page_size: 50, pages: 1,
        files: [{
          file_id: 'f1', relative_path: 'in/1.mp3', artist: 'NIRVANA', title: 'One',
          problems: [{
            field: 'artist', kind: 'spelled', reason: 'spelled_differently', value: 'NIRVANA',
            reason_text: 'Also written another way.', other: 'Nirvana', other_file_id: null,
            artists: [
              { provider: 'musicbrainz', artist_id: 'one', name: 'Nirvana UK' },
              { provider: 'musicbrainz', artist_id: 'two', name: 'Nirvana US' },
            ],
          }],
        }],
      }),
    [`${API}/catalogue/projection`]: () => json({ simulated: true, metrics: [] }),
    [`${API}/metadata/credit-format`]: () =>
      json({ mode: 'feat_in_title', version: 1, approvals_resting: 0 }),
    [`${ARTISTS}/musicbrainz/two`]: () => json(detail('two', 'Nirvana US')),
    [`${ARTISTS}/musicbrainz/two/tracks`]: tracks,
  });

  fireEvent.click(await screen.findByRole('tab', { name: 'Problems' }));
  await click(/spell.*, now: 1/i);
  expect(await screen.findByText('These are 2 different artists.')).toBeTruthy();
  await click('Nirvana US');

  expect(await screen.findByRole('heading', { name: 'Nirvana US' })).toBeTruthy();
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(net.requests.some((r) => r.url.includes('/metadata/files/'))).toBe(false);
});

it('changes spellings of a newly typed name unless told otherwise', async () => {
  const one = detail('one', 'DJ Tiesto', {
    spellings: [spelling('TIESTO', 'keep'), spelling('カ', 'keep'), spelling('Other', 'keep')],
  });
  mount({ [`${ARTISTS}/musicbrainz/one`]: () => json(one), [`${ARTISTS}/musicbrainz/one/tracks`]: tracks });
  fireEvent.click(await screen.findByRole('tab', { name: 'Artists' }));
  await click('Artist one');
  const chosen = (name: string) =>
    within(screen.getByRole('radiogroup', { name: `${name}: change or keep` }))
      .getByRole('radio', { checked: true })
      .getAttribute('value');
  const box = await screen.findByLabelText('Name to use');
  expect(chosen('TIESTO')).toBe('keep');
  fireEvent.change(box, { target: { value: 'Tiësto' } });
  expect(chosen('TIESTO')).toBe('change');
  expect(chosen('Other')).toBe('keep');
  fireEvent.change(box, { target: { value: 'ガ' } });
  expect(chosen('カ')).toBe('keep');
});
