// @vitest-environment jsdom
//
// Albums: what the owner is told before anything is asked, accepted or replaced.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import type {
  AlbumDetail, AlbumRow, AlbumState, MetadataDetail, MetadataSummary, Release, ReleaseField,
} from '../../src/api';
import { MetadataPage } from '../../src/pages/MetadataPage';
import { PlaybackProvider } from '../../src/playback/PlaybackProvider';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, renderWithProviders, type RouteHandler,
} from '../support/app';

installDomPolyfills();

const summary: MetadataSummary = {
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
    matched: 0, ambiguous: 0, unmatched: 0, accepted: 5, none_right: 0, needs_another_look: 0,
    out_of_date: 0, not_looked_up: 0,
  },
  lookup: null,
};

const counts = (found: Partial<Record<AlbumState, number>>) => ({
  to_find: 0, clear: 0, review: 0, unresolved: 0, copy_offers: 0, chosen: 0, left_blank: 0,
  has_album: 0, needs_another_look: 0, out_of_date: 0, ...found,
});

type Offer = Release['offer'][ReleaseField];

function release(id: string, offered: Partial<Record<ReleaseField, Offer>> = {}): Release {
  const blank = (value: string): Offer => ({ value, compared: 'blank' });
  return {
    release_id: id, title: `Album ${id}`, credit: 'Solo', date: '2010-05-01', country: null,
    format: 'CD', status: 'Official', primary_type: 'Album', secondary_types: [], disc: 1, track: 3,
    url: `https://musicbrainz.org/release/${id}`,
    offer: {
      album: blank(`Album ${id}`), album_artist: blank('Solo'), year: blank('2010'),
      track_number: blank('3'), disc_number: blank('1'), ...offered,
    },
  };
}

const row: AlbumRow = {
  file_id: 'f1', relative_path: 'in/song.mp3', artist: 'Solo', title: 'Song', album: null,
  state: 'clear', reason_text: null, suggestion: release('A'), proposal_id: null,
};

function detail(album: Partial<AlbumDetail>, year: string | null = null): MetadataDetail {
  return {
    file: {
      file_id: 'f1', revision_id: 'r1', relative_path: 'in/song.mp3', playable: true,
      artist: 'Solo', title: 'Song', album: null, duration_seconds: 200, container: 'mp3',
      audio_codec: 'mp3', codec: 'mp3', lossless: false, bitrate_bps: 320000, bitrate_mode: 'cbr',
      bit_depth: null, sample_rate_hz: 44100, state: 'accepted', reason: null,
      looked_up_at: null, best: null,
    },
    state: 'accepted', status: null, reason: null, looked_up_at: null, revision_id: 'r1',
    answers: { match: null, rejected: [], fields: {} },
    current: {
      artist: 'Solo', title: 'Song', album: null, album_artist: null, year, track_number: null,
      disc_number: null, genre: null, bpm: null, musical_key: null, comment: null,
      duration_seconds: 200,
    },
    asked: null,
    candidates: [],
    problems: [],
    sound: null,
    cover: null,
    album: {
      state: 'review', reason_text: null, suggestion: null, alternatives: [], release_count: 0,
      proposal_id: null, answer: null, ...album,
    },
  };
}

function mount(
  found: Partial<Record<AlbumState, number>>,
  routes: Record<string, RouteHandler> = {},
  props: Parameters<typeof MetadataPage>[0] = {},
) {
  const net = mockFetch(
    appRoutes({
      [`${API}/metadata/summary`]: () => json(summary),
      [`${API}/metadata/files`]: () =>
        json({ total: 0, page: 1, page_size: 50, pages: 0, files: [] }),
      [`${API}/metadata/albums/summary`]: () => json({ counts: counts(found), lookup: null }),
      [`${API}/metadata/albums`]: () => json({ total: 1, page: 1, pages: 1, files: [row] }),
      [`${API}/metadata/lookups/preview`]: () =>
        json({ files: 12, skipped: 0, questions: 4, seconds: 130, no_request: 8 }),
      [`${API}/metadata/lookups`]: () => json({ job_id: 'j1', state: 'queued', files: 12 }, 202),
      ...routes,
    }),
  );
  renderWithProviders(
    <PlaybackProvider>
      <MetadataPage {...props} />
    </PlaybackProvider>,
  );
  const posted = (path: string) =>
    net.requests
      .filter((r) => r.method === 'POST' && r.url === `${API}${path}`)
      .map((r) => JSON.parse(r.body ?? 'null') as unknown);
  return { ...net, posted };
}

const albumsTab = async () => fireEvent.click(await screen.findByRole('tab', { name: 'Albums' }));

it('says to accept matches first when there is nothing to find an album from', async () => {
  mount({});
  await albumsTab();

  expect(await screen.findByText(/^Accept matches first/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: /^Find albums/ })).toBeNull();
});

it('says how many need a request before finding albums', async () => {
  const net = mount({ to_find: 12 });
  await albumsTab();
  fireEvent.click(await screen.findByRole('button', { name: 'Find albums for 12 tracks' }));

  const dialog = await screen.findByRole('dialog');
  expect(
    await within(dialog).findByText(
      /12 tracks\. 8 need no request\. 4 need at least one: at least .+, and longer while MusicBrainz is busy\./,
    ),
  ).toBeTruthy();
  expect(net.posted('/metadata/lookups')).toHaveLength(0);
  fireEvent.click(within(dialog).getByRole('button', { name: 'Start' }));

  await waitFor(() =>
    expect(net.posted('/metadata/lookups')).toEqual([
      { scope: 'state', state: 'to_find', question: 'album' },
    ]),
  );
});

it('accepts clear albums only after showing the count and what is left out', async () => {
  const net = mount(
    { clear: 9 },
    {
      [`${API}/metadata/accept-previews`]: () =>
        json({
          id: 'p1', matched: 9, eligible: 8, respelled: { artist: 0, title: 0 },
          exceptions: [{ code: 'field_locked', message: 'A field that would change is locked.', count: 1 }],
          expires_at: '2030-01-01T00:00:00Z',
        }, 201),
      [`${API}/metadata/accept-previews/p1/items`]: () =>
        json({
          total: 8, page: 1, pages: 1,
          items: [{ ...row, album: 'Unknown Album', release: release('A') }],
        }),
      [`${API}/metadata/accept-previews/p1/confirm`]: () =>
        json({ applied: 7, skipped: 1, skips: [], confirmed_at: '2026-12-29T00:00:00Z' }),
    },
  );
  await albumsTab();
  fireEvent.click(await screen.findByRole('button', { name: /^Clear.*9/ }));
  fireEvent.click(await screen.findByRole('button', { name: /^Accept this album/ }));

  const dialog = await screen.findByRole('dialog');
  expect(await within(dialog).findByText('8 albums will be accepted')).toBeTruthy();
  expect(within(dialog).getByText(/No other value is replaced/)).toBeTruthy();
  expect(within(dialog).getByText(/A field that would change is locked/)).toBeTruthy();
  expect(await within(dialog).findByText('in/song.mp3')).toBeTruthy();
  expect(net.posted('/metadata/accept-previews/p1/confirm')).toHaveLength(0);
  fireEvent.click(within(dialog).getByRole('button', { name: 'Accept 8 albums' }));

  expect(await within(dialog).findByText('Accepted 7 albums. Skipped 1.')).toBeTruthy();
  expect(net.posted('/metadata/accept-previews')).toEqual([{ kind: 'album' }]);
  expect(net.posted('/metadata/accept-previews/p1/confirm')).toEqual([{ expected_count: 8 }]);
});

it('shows what a release would replace and what it cannot fill, before choosing it', async () => {
  const replacing = release('A', { year: { value: '2010', compared: 'different' } });
  const untracked = {
    ...release('B', { track_number: { value: null, compared: null } }),
    track: null,
  };
  const shown = detail({ suggestion: replacing, alternatives: [untracked] }, '2012');
  const net = mount(
    {},
    {
      [`${API}/metadata/files/f1`]: () => json(shown),
      [`${API}/metadata/files/f1/answers`]: () => json(shown),
    },
    { initialFile: 'f1' },
  );

  const first = await screen.findByRole('group', { name: 'Album A' });
  fireEvent.click(within(first).getByRole('button', { name: 'Use this release' }));
  expect(within(first).getByText('(yours: 2012)', { exact: false })).toBeTruthy();
  expect(within(first).getByText(/they change together/)).toBeTruthy();
  expect(within(first).queryByText(/track number is not known/)).toBeNull();

  const second = screen.getByRole('group', { name: 'Album B' });
  fireEvent.click(within(second).getByRole('button', { name: 'Use this release' }));
  expect(within(second).getByText(/track number is not known/)).toBeTruthy();
  expect(within(second).queryByText(/they change together/)).toBeNull();
  expect(net.posted('/metadata/files/f1/answers')).toHaveLength(0);
  fireEvent.click(within(second).getByRole('button', { name: 'Use this release' }));

  await waitFor(() =>
    expect(net.posted('/metadata/files/f1/answers')).toEqual([
      { answer: 'album', release_id: 'B', revision_id: 'r1' },
    ]),
  );
});

it('offers another album for a track that has one only when asked', async () => {
  const net = mount(
    {},
    { [`${API}/metadata/files/f1`]: () => json(detail({ state: 'has_album' })) },
    { initialFile: 'f1' },
  );

  // Your values has a group called Album too; this is the one with the heading.
  const title = await screen.findByRole('heading', { name: 'Album' });
  const section = title.closest('[role="group"]') as HTMLElement;
  expect(within(section).queryByRole('button', { name: 'Leave the album blank' })).toBeNull();
  fireEvent.click(await within(section).findByRole('button', { name: 'Find another album' }));
  const start = await screen.findByRole<HTMLButtonElement>('button', { name: 'Start' });
  await waitFor(() => expect(start.disabled).toBe(false));
  fireEvent.click(start);

  await waitFor(() =>
    expect(net.posted('/metadata/lookups')).toEqual([
      { scope: 'file', file_id: 'f1', question: 'album' },
    ]),
  );
});

it('opens the proposal that already offers an album', async () => {
  const open = vi.fn();
  mount(
    { copy_offers: 1 },
    {
      [`${API}/metadata/albums`]: () =>
        json({
          total: 1, page: 1, pages: 1,
          files: [{ ...row, state: 'copy_offers', suggestion: null, proposal_id: 'a9' }],
        }),
    },
    { onOpenProposals: open },
  );
  await albumsTab();
  fireEvent.click(await screen.findByRole('button', { name: /copy offers.*1/i }));
  fireEvent.click(await screen.findByRole('button', { name: 'See the proposal' }));

  expect(open).toHaveBeenCalledWith('a9');
});
