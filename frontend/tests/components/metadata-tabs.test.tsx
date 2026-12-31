// @vitest-environment jsdom
//
// Opening a Metadata tab, and a list on it, straight from a clean-up step. The
// provider is off and nothing has been looked up, which hides most tabs otherwise.
import { screen, waitFor } from '@testing-library/react';
import { expect, it } from 'vitest';

import { MetadataPage } from '../../src/pages/MetadataPage';
import { PlaybackProvider } from '../../src/playback/PlaybackProvider';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, renderWithProviders,
} from '../support/app';

installDomPolyfills();

const off = { enabled: false, changed_at: null, refused: null };
const summary = {
  provider: { key: 'musicbrainz', name: 'MusicBrainz', enabled: false, changed_at: null },
  sound: { ...off, key: 'acoustid', name: 'AcoustID', configured: false, missing: [] },
  covers: { ...off, key: 'coverartarchive', name: 'Cover Art Archive' },
  counts: {
    matched: 0, ambiguous: 0, unmatched: 0, accepted: 0, none_right: 0, needs_another_look: 0,
    out_of_date: 0, not_looked_up: 9,
  },
  lookup: null,
};
const none = { sign: 0, none: 0, unknown: 0, failed: 0, unavailable: 0, not_checked: 0, total: 0 };
const empty = { total: 0, page: 1, page_size: 50, pages: 0, files: [], artists: [] };
const routes = {
  [`${API}/metadata/summary`]: () => json(summary),
  [`${API}/metadata/review/files`]: () => json({ ...empty, acceptable: 0 }),
  [`${API}/metadata/albums/summary`]: () => json({ counts: { to_find: 1, clear: 2 } }),
  [`${API}/metadata/albums`]: () => json(empty),
  [`${API}/metadata/covers/summary`]: () => json({ counts: { to_find: 1, ready: 2 }, no_release: 0 }),
  [`${API}/metadata/covers`]: () => json(empty),
  [`${API}/metadata/artists/summary`]: () =>
    json({ counts: { several_spellings: 1, new_spelling: 2, chosen: 0, all: 3 }, simulated_at: null, behind: false }),
  [`${API}/metadata/artists`]: () => json(empty),
  [`${API}/audio/summary`]: () =>
    json({
      quality: {
        available: true, detail: null, to_check: 0, seconds: null, clipping: none, transcode: none,
      },
      programs: { tempo: { available: true }, key: { available: true } },
      counts: { not_measured: 3, check: 2 }, to_measure: 3, seconds: null, job: null,
      tagged: { tracks: 0, compared: 0, tempo: {}, key: {} },
    }),
  [`${API}/audio/tracks`]: () => json(empty),
  [`${API}/metadata/problems/summary`]: () =>
    json({
      kinds: Object.fromEntries(
        ['placeholder', 'malformed', 'conflicting', 'spelled', 'credit'].map((k) => [k, { now: 1, once_approved: 0 }]),
      ),
      simulated_at: '2026-12-27T09:00:00Z', behind: false,
    }),
  [`${API}/metadata/problems`]: () => json({ ...empty, tracks: [] }),
};

it.each([
  ['Matches', { tab: 'matches', state: 'matched' }, '/metadata/review/files', ['state', 'matched']],
  ['Matches', { tab: 'matches', sound: 'to_ask' }, '/metadata/review/files', ['sound', 'to_ask']],
  ['Albums', { tab: 'albums', state: 'clear' }, '/metadata/albums', ['state', 'clear']],
  ['Covers', { tab: 'covers', state: 'ready' }, '/metadata/covers', ['state', 'ready']],
  ['Artists', { tab: 'artists', state: 'new_spelling' }, '/metadata/artists', ['state', 'new_spelling']],
  ['Audio', { tab: 'audio', state: 'check' }, '/audio/tracks', ['state', 'check']],
  ['Problems', { tab: 'problems', kind: 'credit' }, '/metadata/problems', ['kind', 'credit']],
] as const)('opens %s directly on the list asked for (%o)', async (name, initial, path, [param, value]) => {
  const net = mockFetch(appRoutes(routes));
  renderWithProviders(
    <PlaybackProvider>
      <MetadataPage initial={initial} />
    </PlaybackProvider>,
  );

  const tab = await screen.findByRole('tab', { name });
  expect(tab.getAttribute('aria-selected')).toBe('true');
  const listed = () =>
    net.requests.map((r) => new URL(r.url, 'http://x')).filter((url) => url.pathname === `${API}${path}`);
  await waitFor(() => expect(listed().map((url) => url.searchParams.get(param))).toContain(value));
});
