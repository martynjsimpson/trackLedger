// @vitest-environment jsdom
//
// Metadata lookups: what the owner is told before anything is sent, what was
// found, and that nothing offers to apply it (ADR-0055, ADR-0057).
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { ReactElement } from 'react';
import { expect, it, vi } from 'vitest';

import type { MetadataDetail, MetadataFile, MetadataSummary } from '../../src/api';
import { FileDetailDrawer } from '../../src/components/FileDetailDrawer';
import { CataloguePage } from '../../src/pages/CataloguePage';
import { MetadataPage } from '../../src/pages/MetadataPage';
import { PlaybackProvider } from '../../src/playback/PlaybackProvider';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, renderWithProviders, type RouteHandler,
} from '../support/app';

installDomPolyfills();

function summary(
  enabled: boolean,
  counts: Partial<MetadataSummary['counts']> = {},
  lookup: MetadataSummary['lookup'] = null,
): MetadataSummary {
  return {
    provider: { key: 'musicbrainz', name: 'MusicBrainz', enabled, changed_at: null },
    counts: {
      matched: 0, ambiguous: 0, unmatched: 0, accepted: 0, none_right: 0, needs_another_look: 0,
      out_of_date: 0, not_looked_up: 0, ...counts,
    },
    lookup,
  };
}

const listed: MetadataFile = {
  file_id: 'f1', revision_id: 'r1', relative_path: 'in/song.mp3', playable: true, artist: 'Old Artist',
  title: 'Song', album: null, duration_seconds: 200, container: 'mp3', audio_codec: 'mp3', codec: 'mp3',
  lossless: false, bitrate_bps: 320000, bitrate_mode: 'cbr', bit_depth: null, sample_rate_hz: 44100,
  state: 'ambiguous', reason: 'several_matches', looked_up_at: '2026-12-27T09:00:00Z',
  best: { title: 'Song', artist: 'New Artist', version: null },
};

const detail: MetadataDetail = {
  file: listed,
  state: 'ambiguous',
  status: 'ambiguous',
  reason: 'several_matches',
  looked_up_at: '2026-12-27T09:00:00Z',
  revision_id: 'r1',
  answers: { match: null, rejected: [], fields: {} },
  current: {
    artist: 'Old Artist', title: 'Song', album: null, album_artist: null, year: null,
    track_number: null, disc_number: null, genre: null, bpm: null, musical_key: null,
    comment: null, duration_seconds: 200,
  },
  asked: { artist: 'New Artist', title: 'Song', duration_seconds: 200 },
  candidates: [
    {
      recording_id: 'm1', title: 'Song', version: 'live', artist: 'New Artist', length_ms: 207000,
      isrcs: ['GB28K1100036'], releases: [], source: 'search', fetched_at: '2026-12-27T09:00:00Z',
      comparison: { artist: 'agrees', title: 'partly', version: 'differs', duration: 'unknown' },
      url: 'https://musicbrainz.org/recording/m1', rejected: false,
      offer: {
        artist: { value: 'New Artist', compared: 'different', approved: null },
        title: { value: 'Song', compared: 'same', approved: null },
      },
    },
  ],
};

function mount(ui: ReactElement, state: MetadataSummary, routes: Record<string, RouteHandler> = {}) {
  const net = mockFetch(
    appRoutes({
      [`${API}/metadata/summary`]: () => json(state),
      [`${API}/metadata/files`]: () =>
        json({ total: 1, page: 1, page_size: 50, pages: 1, files: [listed] }),
      [`${API}/metadata/files/f1`]: () => json(detail),
      [`${API}/metadata/lookups/preview`]: () =>
        json({ files: 7, skipped: 2, questions: 110, seconds: 121 }),
      [`${API}/metadata/lookups`]: () => json({ job_id: 'j2', state: 'queued', files: 7 }, 202),
      ...routes,
    }),
  );
  renderWithProviders(<PlaybackProvider>{ui}</PlaybackProvider>);
  const sent = (method: string, path: string) =>
    net.requests.filter((r) => r.method === method && r.url === `${API}${path}`);
  return { ...net, sent };
}

it('says what is sent before turning lookups on, then turns them on', async () => {
  const state = summary(false);
  const net = mount(<MetadataPage />, state, {
    [`${API}/metadata/providers/musicbrainz`]: () => {
      state.provider.enabled = true;
      return json(state.provider);
    },
  });

  expect(await screen.findByText(/Sent to musicbrainz\.org/)).toBeTruthy();
  expect(screen.getByText(/Never sent/)).toBeTruthy();
  expect(net.requests.every((r) => r.method === 'GET')).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Turn on MusicBrainz' }));

  expect(await screen.findByRole('button', { name: 'Turn off MusicBrainz' })).toBeTruthy();
  expect(net.sent('PUT', '/metadata/providers/musicbrainz')[0]?.body).toBe('{"enabled":true}');
});

it('opens the list behind each count and says answers change no file', async () => {
  const net = mount(<MetadataPage />, summary(true, { ambiguous: 4 }));
  expect(await screen.findByText(/Nothing here changes a file/)).toBeTruthy();

  // Only a count above nothing can be opened, so there is one such card.
  fireEvent.click(screen.getByText(/View these files/));

  expect(await screen.findByRole('heading', { name: 'Ambiguous' })).toBeTruthy();
  await waitFor(() => expect(net.requests.some((r) => r.url.includes('state=ambiguous'))).toBe(true));
  expect(await screen.findByText('More than one recording fits equally well')).toBeTruthy();
});

it('says how many and how long before starting a lookup', async () => {
  const net = mount(<MetadataPage />, summary(true, { not_looked_up: 9 }));
  fireEvent.click(await screen.findByRole('button', { name: 'Look up 9 tracks' }));

  const dialog = await screen.findByRole('dialog');
  expect(await within(dialog).findByText(/7 tracks, about 2 minutes/)).toBeTruthy();
  expect(within(dialog).getByText(/2 skipped/)).toBeTruthy();
  expect(net.sent('POST', '/metadata/lookups')).toHaveLength(0);
  fireEvent.click(within(dialog).getByRole('button', { name: 'Start' }));

  await waitFor(() => expect(net.sent('POST', '/metadata/lookups')).toHaveLength(1));
  expect(net.sent('POST', '/metadata/lookups')[0]?.body).toBe(
    '{"scope":"state","state":"not_looked_up"}',
  );
});

it('shows a running lookup, stops it, and offers no second one', async () => {
  const running = { job_id: 'j1', state: 'running', done: 3, total: 12, stage: null };
  const net = mount(<MetadataPage />, summary(true, { not_looked_up: 9 }, running), {
    [`${API}/jobs/j1/cancel`]: () => json({ job_id: 'j1', state: 'cancel_requested' }),
  });

  expect(await screen.findByText('3 of 12 tracks')).toBeTruthy();
  const start = await screen.findByRole('button', { name: 'Look up 9 tracks' });
  expect(start.hasAttribute('disabled')).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Stop' }));

  await waitFor(() => expect(net.sent('POST', '/jobs/j1/cancel')).toHaveLength(1));
});

it('sets current values beside a candidate, each fact judged', async () => {
  mount(<MetadataPage initialFile="f1" />, summary(true, { ambiguous: 1 }));

  const candidate = await screen.findByRole('group', { name: 'Song' });
  expect([...candidate.querySelectorAll('.mantine-Badge-label')].map((b) => b.textContent)).toEqual([
    '✓ Agrees', '~ Partly agrees', '✕ Differs', '? Not known',
  ]);
  const link = within(candidate).getByRole('link', { name: 'View on MusicBrainz' });
  expect(link.getAttribute('href')).toBe('https://musicbrainz.org/recording/m1');
  const drawer = screen.getByRole('dialog');
  expect(within(drawer).getAllByText('Old Artist').length).toBeGreaterThan(0);
  expect(within(drawer).getByText(/Looked up as New Artist - Song/)).toBeTruthy();
  expect(within(drawer).getByRole('button', { name: /^Play / })).toBeTruthy();
});

it('summarises the match in the catalogue file panel and opens it', async () => {
  const onOpen = vi.fn();
  mount(
    <FileDetailDrawer fileId="f1" onClose={() => undefined} onOpenMetadata={onOpen} />,
    summary(true),
  );

  expect(await screen.findByText('More than one recording fits equally well')).toBeTruthy();
  expect(screen.getByText('Best candidate: New Artist - Song (live)')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Open in Metadata' }));
  expect(onOpen).toHaveBeenCalledWith('f1');
});

it('says only "Not looked up" in the file panel while lookups are off', async () => {
  const never: MetadataDetail = {
    ...detail, state: 'not_looked_up', status: null, reason: null, looked_up_at: null,
    asked: null, candidates: [],
  };
  mount(<FileDetailDrawer fileId="f1" onClose={() => undefined} />, summary(false), {
    [`${API}/metadata/files/f1`]: () => json(never),
  });

  const section = (await screen.findByText('Not looked up')).parentElement;
  expect(section?.textContent).not.toMatch(/Open in Metadata|Best candidate/);
});

it('looks up the catalogue filter being shown', async () => {
  const net = mount(<CataloguePage initialState="present" />, summary(true));

  fireEvent.click(await screen.findByRole('button', { name: 'Look up these tracks' }));

  await waitFor(() => expect(net.sent('POST', '/metadata/lookups/preview')).toHaveLength(1));
  expect(JSON.parse(net.sent('POST', '/metadata/lookups/preview')[0]?.body ?? '{}')).toEqual({
    scope: 'filter',
    filter: { search: '', issue: '', format: '', codec: '', state: 'present' },
  });
});
