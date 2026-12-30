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
  album: null,
  cover: null,
  problems: [],
  sound: null,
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
      [`${API}/metadata/review/summary`]: () =>
        json({
          behind: false,
          counts: {
            strong: state.counts.matched, check_artist: 0, ambiguous: state.counts.ambiguous,
            unmatched: 0, needs_another_look: 0, changes_to_approve: 0, settled: 0, none_right: 0,
            not_looked_up: state.counts.not_looked_up,
          },
        }),
      [`${API}/metadata/review/files`]: () =>
        json({
          total: 1, page: 1, page_size: 50, pages: 1, acceptable: state.counts.matched ? 1 : 0,
          files: [{ ...listed, group: 'ambiguous', strength: null, accepted_by: null }],
        }),
      [`${API}/metadata/rules`]: () => json({ rules: [], revoked: [] }),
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
  fireEvent.click(await screen.findByText(/View these files/));

  expect(await screen.findByRole('heading', { name: 'Ambiguous' })).toBeTruthy();
  await waitFor(() => expect(net.requests.some((r) => r.url.includes('group=ambiguous'))).toBe(true));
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

it('makes a count that opens a list a button, and nothing else', async () => {
  mount(<MetadataPage />, summary(true, { ambiguous: 4 }));
  await screen.findByRole('heading', { name: 'Metadata' });

  const card = await screen.findByRole('button', { name: /Ambiguous.*4/ });
  expect(card.tagName).toBe('BUTTON');
  expect(screen.queryByRole('button', { name: /Unmatched/ })).toBeNull();
});

type Offer = MetadataDetail['candidates'][number]['offer']['artist'];

async function acceptWith(artist: Offer, title: Offer, present: Partial<MetadataDetail['current']>) {
  const shown: MetadataDetail = {
    ...detail,
    current: { ...detail.current, ...present },
    candidates: detail.candidates.map((candidate) => ({ ...candidate, offer: { artist, title } })),
  };
  const net = mount(<MetadataPage initialFile="f1" />, summary(true), {
    [`${API}/metadata/files/f1`]: () => json(shown),
    [`${API}/metadata/files/f1/answers`]: () => json(shown),
  });
  const candidate = await screen.findByRole('group', { name: 'Song' });
  fireEvent.click(within(candidate).getByRole('button', { name: 'Accept' }));
  const submit = async () => {
    fireEvent.click(within(candidate).getByRole('button', { name: 'Accept' }));
    await waitFor(() => expect(net.sent('POST', '/metadata/files/f1/answers')).toHaveLength(1));
    return JSON.parse(net.sent('POST', '/metadata/files/f1/answers')[0]?.body ?? '{}') as object;
  };
  return { candidate, submit };
}

const checked = (scope: HTMLElement, name: string) =>
  within(scope).getByRole<HTMLInputElement>('radio', { name }).checked;

it('fills a blank and keeps a different value unless told to replace it', async () => {
  const { candidate, submit } = await acceptWith(
    { value: 'New Artist', compared: 'blank', approved: null },
    { value: 'Song (Live)', compared: 'different', approved: null },
    { artist: null },
  );
  expect([checked(candidate, 'Fill in'), checked(candidate, 'Keep mine')]).toEqual([true, true]);

  fireEvent.click(within(candidate).getByRole('radio', { name: 'Replace' }));

  expect(await submit()).toEqual({
    answer: 'accept', recording_id: 'm1', revision_id: 'r1',
    fields: { artist: 'fill', title: 'replace' },
  });
});

it('proposes no change when one value is the same and an approved change fills the other', async () => {
  const { candidate, submit } = await acceptWith(
    { value: 'New Artist', compared: 'blank', approved: 'Lent' },
    { value: 'Song', compared: 'same', approved: null },
    { artist: null },
  );
  expect(checked(candidate, 'Keep the change you approved')).toBe(true);
  expect(within(candidate).getByText('Already the same')).toBeTruthy();
  expect(within(candidate).getByText(/proposes no change/)).toBeTruthy();

  expect(await submit()).toMatchObject({ fields: {} });
});

it('takes an answer back', async () => {
  const answered: MetadataDetail = {
    ...detail,
    state: 'none_right',
    answers: {
      match: {
        id: 'a1', recording_id: null, title: null, artist: null, fields: [],
        decided_at: '2026-12-27T09:00:00Z', needs_look: false,
      },
      rejected: [],
      fields: {},
    },
  };
  const net = mount(<MetadataPage initialFile="f1" />, summary(true), {
    [`${API}/metadata/files/f1`]: () => json(answered),
    [`${API}/metadata/files/f1/answers/a1/undo`]: () => json(detail),
  });

  const card = await screen.findByRole('status');
  expect(within(card).getByText('You said none of these is right.')).toBeTruthy();
  fireEvent.click(within(card).getByRole('button', { name: 'Undo' }));

  await waitFor(() => expect(net.sent('POST', '/metadata/files/f1/answers/a1/undo')).toHaveLength(1));
});

it('accepts in bulk exactly the number the latest preview gave', async () => {
  let made = 0;
  const net = mount(<MetadataPage />, summary(true, { matched: 9 }), {
    [`${API}/metadata/accept-previews`]: () => {
      made += 1;
      return json({
        id: `p${made}`, matched: 9, eligible: made === 1 ? 8 : 7, left_out: 0,
        rule_suggestion: null,
        respelled: { artist: 3, title: 0 }, exceptions: [], expires_at: '2030-01-01T00:00:00Z',
      }, 201);
    },
    [`${API}/metadata/accept-previews/`]: () => json({ total: 0, page: 1, pages: 0, items: [] }),
    [`${API}/metadata/accept-previews/p2/confirm`]: () =>
      json({ applied: 6, skipped: 1, skips: [], confirmed_at: '2026-12-28T00:00:00Z' }),
  });
  fireEvent.click(await screen.findByRole('button', { name: /^Strong matches/ }));
  fireEvent.click(await screen.findByRole('button', { name: /^Accept this/ }));
  const dialog = await screen.findByRole('dialog');
  expect(await within(dialog).findByRole('button', { name: 'Accept 8 matches' })).toBeTruthy();
  fireEvent.click(within(dialog).getByRole('checkbox', { name: /spelling of the artist.*\(3\)/ }));
  fireEvent.click(await within(dialog).findByRole('button', { name: 'Accept 7 matches' }));

  expect(await within(dialog).findByText('Accepted 6 matches. Skipped 1.')).toBeTruthy();
  expect(net.sent('POST', '/metadata/accept-previews/p2/confirm')[0]?.body).toBe(
    '{"expected_count":7}',
  );
});

it.each([
  ['feat_in_title', 1],
  ['keep', 0],
])('says guests will be moved only while tidying is on: %s', async (mode, shown) => {
  const duet: MetadataDetail = {
    ...detail,
    candidates: detail.candidates.map((candidate) => ({
      ...candidate,
      artist_credit: [{ name: 'New Artist', joinphrase: ' feat. ' }, { name: 'B', joinphrase: '' }],
    })),
  };
  const net = mount(<MetadataPage initialFile="f1" />, summary(true, { ambiguous: 1 }), {
    [`${API}/metadata/files/f1`]: () => json(duet),
    [`${API}/metadata/credit-format`]: () => json({ mode, version: 1, approvals_resting: 0 }),
  });

  fireEvent.click(await screen.findByRole('button', { name: 'Accept' }));
  await waitFor(() => expect(net.requests.some((r) => r.url.endsWith('/credit-format'))).toBe(true));

  await waitFor(() =>
    expect(screen.queryAllByText('Guests are moved to the title when you simulate.'))
      .toHaveLength(shown));
});

const SOUND_ON = { configured: true, enabled: true };

function withSound(enabled: boolean, sound: Partial<MetadataSummary['sound']>) {
  const state = summary(enabled, { not_looked_up: 9 });
  Object.assign(state.sound, sound);
  return state;
}

const soundCard = () => screen.findByRole('group', { name: 'Identify tracks by how they sound' });

it.each([
  [
    'not set up', true,
    { missing: ['TRACKLEDGER_ACOUSTID_APP_KEY', 'TRACKLEDGER_ACOUSTID_USER_KEY'] },
    [/not set up.*TRACKLEDGER_ACOUSTID_APP_KEY and TRACKLEDGER_ACOUSTID_USER_KEY\./], null,
  ],
  [
    'off', true, { configured: true },
    [/Sent to acoustid\.org/, /Never sent/, 'Lookups are tied to your AcoustID account.'],
    'Turn on AcoustID',
  ],
  [
    'on while MusicBrainz is off', false, SOUND_ON,
    ['Used only while MusicBrainz is on.'], 'Turn off AcoustID',
  ],
  [
    'refused', true,
    { ...SOUND_ON, refused: { at: '2026-12-28T09:00:00Z', because: 'user_key' as const } },
    [/AcoustID refused the user key on .*MusicBrainz lookups still work\./], 'Turn off AcoustID',
  ],
])('shows the sound card when %s', async (_, musicBrainz, sound, texts, button) => {
  mount(<MetadataPage />, withSound(musicBrainz, sound));

  const card = await soundCard();
  for (const text of texts) expect(card.textContent).toMatch(text);
  expect(within(card).queryAllByRole('button').map((b) => b.textContent))
    .toEqual(button ? [button] : []);
});

it('turns identifying by sound on with its own switch', async () => {
  const state = withSound(true, { configured: true });
  const net = mount(<MetadataPage />, state, {
    [`${API}/metadata/providers/acoustid`]: () => {
      state.sound.enabled = true;
      return json(state.sound);
    },
  });

  fireEvent.click(await screen.findByRole('button', { name: 'Turn on AcoustID' }));

  expect(await screen.findByRole('button', { name: 'Turn off AcoustID' })).toBeTruthy();
  expect(net.sent('PUT', '/metadata/providers/acoustid')[0]?.body).toBe('{"enabled":true}');
  expect(net.sent('PUT', '/metadata/providers/musicbrainz')).toHaveLength(0);
});

it.each([
  [null, null],
  [{ unanalysed: 0 }, null],
  [{ unanalysed: 1 }, '1 track has not been analysed, so it cannot'],
  [{ unanalysed: 3 }, '3 tracks have not been analysed, so they cannot'],
])('says before a lookup what sound will add: %j', async (sound, unanalysed) => {
  mount(<MetadataPage />, withSound(true, SOUND_ON), {
    [`${API}/metadata/lookups/preview`]: () =>
      json({ files: 7, skipped: 0, questions: 14, seconds: 20, sound }),
  });
  fireEvent.click(await screen.findByRole('button', { name: 'Look up 9 tracks' }));

  const dialog = await screen.findByRole('dialog');
  await within(dialog).findByText(/7 tracks, about/);
  expect(dialog.textContent?.includes('identified by sound, which takes longer')).toBe(!!sound);
  if (unanalysed) expect(dialog.textContent).toContain(unanalysed);
  else expect(dialog.textContent).not.toContain('analysed');
});

function openTrack(shown: MetadataDetail, sound: Partial<MetadataSummary['sound']> = SOUND_ON) {
  return mount(<MetadataPage initialFile="f1" />, withSound(true, sound), {
    [`${API}/metadata/files/f1`]: () => json(shown),
    [`${API}/metadata/files/f1/searches`]: () => json(shown, 202),
  });
}

it.each([
  ['nothing', 'AcoustID does not know this recording.'],
  ['refused', 'Not identified by sound: AcoustID refused the key.'],
] as const)('says how identifying by sound went: %s', async (sound, words) => {
  openTrack({ ...detail, sound });

  expect(await screen.findByText(words)).toBeTruthy();
  expect(screen.queryAllByText(/AcoustID does not know/)).toHaveLength(sound === 'nothing' ? 1 : 0);
});

it.each([
  ['search', 'Found by search on', 1],
  ['sound', 'Found by how it sounds on', 0],
] as const)('says when sound agrees with a %s candidate', async (source, found, also) => {
  openTrack({
    ...detail,
    sound: 'heard',
    candidates: detail.candidates.map((candidate) => ({ ...candidate, source, heard: true })),
  });

  const candidate = await screen.findByRole('group', { name: 'Song' });
  expect(candidate.textContent).toContain(found);
  expect(within(candidate).queryAllByText('Its sound matches too')).toHaveLength(also);
});

it.each([
  ['sound', true, /Found by how it sounds, on \d/, 0],
  ['words', true, /Found by your search on \d/, 1],
  ['words', false, /Found by your search on \d/, 0],
] as const)('says how a %s search found its result, heard: %s', async (kind, heard, found, also) => {
  openTrack({
    ...detail,
    candidates: [],
    search: {
      id: 's1', kind, artist: 'New Artist', title: 'Song', recording_id: null, status: 'done',
      reason_text: null, joined: false,
      candidates: detail.candidates.map((candidate) => ({ ...candidate, source: 'manual', heard })),
    },
  });

  const candidate = await screen.findByRole('group', { name: 'Song' });
  expect(candidate.textContent).toMatch(found);
  expect(within(candidate).queryAllByText('Its sound matches too')).toHaveLength(also);
});

it('identifies one track by sound when asked', async () => {
  const net = openTrack(detail);

  fireEvent.click(await screen.findByRole('button', { name: 'Identify by sound' }));

  await waitFor(() =>
    expect(net.sent('POST', '/metadata/files/f1/searches').map((r) => r.body))
      .toEqual(['{"sound":true}']));
});

const failedSoundSearch: MetadataDetail = {
  ...detail,
  search: {
    id: 's1', kind: 'sound', artist: null, title: null, recording_id: null, status: 'failed',
    reason_text: 'AcoustID could not be reached or was too busy.',
    joined: false,
    candidates: [],
  },
};

it('tries a search by sound that did not finish again by sound', async () => {
  const net = openTrack(failedSoundSearch);

  fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));

  await waitFor(() =>
    expect(net.sent('POST', '/metadata/files/f1/searches').map((r) => r.body))
      .toEqual(['{"sound":true}']));
});

it.each([
  ['off', { configured: true, enabled: false }],
  ['not set up', { configured: false, enabled: true }],
])('offers nothing by sound while it is %s', async (_, sound) => {
  openTrack(failedSoundSearch, sound);

  await screen.findByRole('button', { name: 'Search MusicBrainz' });
  expect(screen.queryByRole('button', { name: /^(Identify by sound|Try again)$/ })).toBeNull();
});
