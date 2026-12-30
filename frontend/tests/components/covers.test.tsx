// @vitest-environment jsdom
//
// Covers: what is added from a preview, and what one track's answer says and refreshes.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { expect, it } from 'vitest';

import type { CoverDetail, CoverState, MetadataDetail, MetadataSummary } from '../../src/api';
import { MetadataPage } from '../../src/pages/MetadataPage';
import { PlaybackProvider } from '../../src/playback/PlaybackProvider';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, refusal, renderWithProviders,
  type RouteHandler,
} from '../support/app';

installDomPolyfills();

const provider = (key: string, name: string) => ({ key, name, enabled: true, changed_at: null });

const summary: MetadataSummary = {
  provider: provider('musicbrainz', 'MusicBrainz'),
  sound: {
    ...provider('acoustid', 'AcoustID'), enabled: false, configured: false, missing: [],
    refused: null,
  },
  covers: { ...provider('coverartarchive', 'Cover Art Archive'), refused: null },
  counts: {
    matched: 0, ambiguous: 0, unmatched: 0, accepted: 3, none_right: 0, needs_another_look: 0,
    out_of_date: 0, not_looked_up: 0,
  },
  lookup: null,
};

const counts = (found: Partial<Record<CoverState, number>>) => ({
  to_find: 0, ready: 0, not_found: 0, failed: 0, copy_offers: 0, has_cover: 0, answered: 0,
  needs_another_look: 0, ...found,
});

const release = { id: 'rel', title: 'Album A', credit: 'Solo', url: 'https://musicbrainz.org/r' };
const image = { asset_sha256: 'abc', width: 500, height: 500 };

function detail(cover: Partial<CoverDetail> = {}): MetadataDetail {
  return {
    file: {
      file_id: 'f1', revision_id: 'r1', relative_path: 'in/song.mp3', playable: true,
      artist: 'Solo', title: 'Song', album: 'Album A', duration_seconds: 200, container: 'mp3',
      audio_codec: 'mp3', codec: 'mp3', lossless: false, bitrate_bps: 320000, bitrate_mode: 'cbr',
      bit_depth: null, sample_rate_hz: 44100, state: 'accepted', reason: null,
      looked_up_at: null, best: null,
    },
    state: 'accepted', status: null, reason: null, looked_up_at: null, revision_id: 'r1',
    answers: { match: null, rejected: [], fields: {} },
    current: {
      artist: 'Solo', title: 'Song', album: 'Album A', album_artist: null, year: null,
      track_number: null, disc_number: null, genre: null, bpm: null, musical_key: null,
      comment: null, duration_seconds: 200,
    },
    asked: null, candidates: [], problems: [], sound: null, album: null,
    cover: {
      state: 'ready', front: 'one',
      pictures: [{ asset_sha256: 'old', width: 900, height: 900, front: true }],
      release, sure: 'You chose this release',
      found: { ...image, size_bytes: 2048, fetched_at: '2026-12-30T09:00:00Z' },
      reason_text: null, answer: null, can: { use: true, keep: true, remove: true },
      proposal_id: null, ...cover,
    },
  };
}

function mount(routes: Record<string, RouteHandler>, initialFile: string | null = null) {
  const net = mockFetch(
    appRoutes({
      [`${API}/metadata/summary`]: () => json(summary),
      [`${API}/metadata/files`]: () =>
        json({ total: 0, page: 1, page_size: 50, pages: 0, files: [] }),
      ...routes,
    }),
  );
  renderWithProviders(
    <PlaybackProvider>
      <MetadataPage initialFile={initialFile} />
    </PlaybackProvider>,
  );
  const posted = (path: string) =>
    net.requests
      .filter((r) => r.method === 'POST' && r.url === `${API}${path}`)
      .map((r) => JSON.parse(r.body ?? 'null') as unknown);
  return { ...net, posted };
}

it('lists what a card counts and adds those covers only from a preview', async () => {
  const net = mount({
    [`${API}/metadata/covers/summary`]: () =>
      json({ counts: counts({ to_find: 1, ready: 2 }), no_release: 7 }),
    [`${API}/metadata/covers`]: () => json({ total: 2, page: 1, pages: 1, files: [] }),
    [`${API}/metadata/accept-previews`]: () =>
      json({
        id: 'p1', matched: 2, eligible: 2, left_out: 0, rule_suggestion: null,
        respelled: { artist: 0, title: 0 }, exceptions: [], expires_at: '2026-12-30T10:00:00Z',
      }),
    [`${API}/metadata/accept-previews/p1/items`]: () =>
      json({
        total: 1, page: 1, pages: 1,
        items: [{
          file_id: 'f1', relative_path: 'in/song.mp3', artist: 'Solo', title: 'Song', release,
          cover: image, left_out: false,
        }],
      }),
    [`${API}/metadata/accept-previews/p1/confirm`]: () =>
      json({ applied: 2, skipped: 0, skips: [] }),
  });
  fireEvent.click(await screen.findByRole('tab', { name: 'Covers' }));
  expect(await screen.findByText(/^7 tracks have no cover and no chosen release/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: /Ready to add/ }));

  fireEvent.click(await screen.findByRole('button', { name: 'Add these 2 covers' }));
  expect(net.requests.some((r) => r.url.includes('/metadata/covers?state=ready'))).toBe(true);
  const dialog = await screen.findByRole('dialog');
  fireEvent.click(await within(dialog).findByRole('button', { name: 'Add 2 covers' }));

  await waitFor(() =>
    expect(net.posted('/metadata/accept-previews/p1/confirm')).toEqual([{ expected_count: 2 }]),
  );
  expect(net.posted('/metadata/accept-previews')).toEqual([{ kind: 'cover' }]);
});

it('sends the image it showed, and says why when the server has moved on', async () => {
  const net = mount(
    {
      [`${API}/metadata/files/f1`]: () => json(detail()),
      [`${API}/metadata/files/f1/answers`]: () =>
        refusal(409, 'The chosen release has changed. Look at it again.'),
    },
    'f1',
  );
  const section = await screen.findByRole('group', { name: 'Cover' });
  expect(within(section).getByText('The cover in your file is larger.')).toBeTruthy();
  const reads = () => net.requests.filter((r) => r.url === `${API}/metadata/files/f1`).length;
  const before = reads();
  fireEvent.click(within(section).getByRole('button', { name: 'Replace with this cover' }));

  expect(await within(section).findByText(/The chosen release has changed/)).toBeTruthy();
  expect(net.posted('/metadata/files/f1/answers')).toEqual([
    { answer: 'cover', choice: 'use', release_id: 'rel', asset_sha256: 'abc', revision_id: 'r1' },
  ]);
  await waitFor(() => expect(reads()).toBeGreaterThan(before));
});

it('does not offer the image the file already has', async () => {
  mount(
    {
      [`${API}/metadata/files/f1`]: () =>
        json(
          detail({ pictures: [{ asset_sha256: 'abc', width: 500, height: 500, front: true }] }),
        ),
    },
    'f1',
  );
  const section = await screen.findByRole('group', { name: 'Cover' });

  expect(within(section).getByText('Your file already has this image.')).toBeTruthy();
  expect(within(section).queryByRole('button', { name: /with this cover|Use this cover/ })).toBeNull();
});

it('lets a cover be looked for when the file already has one, so that it can be replaced', async () => {
  mount(
    { [`${API}/metadata/files/f1`]: () => json(detail({ state: 'has_cover', found: null })) },
    'f1',
  );
  const section = await screen.findByRole('group', { name: 'Cover' });

  expect(within(section).getByRole('button', { name: 'Find cover' })).toBeTruthy();
});

it('says that the release changed, and offers no way to keep an answer that rested on it', async () => {
  const answer = { id: 'a1', choice: 'use', current: false, why: 'release_changed' } as const;
  mount({ [`${API}/metadata/files/f1`]: () => json(detail({ answer })) }, 'f1');
  const section = await screen.findByRole('group', { name: 'Cover' });

  expect(within(section).getByText(/The chosen release has changed since you answered/)).toBeTruthy();
  expect(within(section).queryByRole('button', { name: 'Still right' })).toBeNull();
});
