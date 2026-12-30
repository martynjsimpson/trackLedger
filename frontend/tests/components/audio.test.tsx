// @vitest-environment jsdom
//
// Covers: the notation shown beside a key, what the Audio tab lists and starts, and what a
// reading offers to type into the tag.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import type { AudioSummary, MetadataDetail, Reading } from '../../src/api';
import { Audio } from '../../src/components/Audio';
import { AudioReadings } from '../../src/components/AudioReadings';
import { notationOf } from '../../src/components/keyText';
import {
  API, installDomPolyfills, json, mockFetch, refusal, renderWithProviders,
} from '../support/app';

installDomPolyfills();

it('names all 24 keys in Camelot and Open Key', () => {
  // Round the circle of fifths, so each number is one step on from the last.
  const major = ['C', 'G', 'D', 'A', 'E', 'B', 'F#', 'Db', 'Ab', 'Eb', 'Bb', 'F'];
  const minor = ['Am', 'Em', 'Bm', 'F#m', 'C#m', 'G#m', 'Ebm', 'Bbm', 'Fm', 'Cm', 'Gm', 'Dm'];
  const round = (from: number, letter: string) =>
    major.map((_, step) => `${((from + step - 1) % 12) + 1}${letter}`);

  expect(major.map((key) => notationOf(key, 'camelot'))).toEqual(round(8, 'B'));
  expect(minor.map((key) => notationOf(key, 'camelot'))).toEqual(round(8, 'A'));
  expect(major.map((key) => notationOf(key, 'open_key'))).toEqual(round(1, 'd'));
  expect(minor.map((key) => notationOf(key, 'open_key'))).toEqual(round(1, 'm'));
});

const none = { sign: 0, none: 0, unknown: 0, failed: 0, unavailable: 0, not_checked: 0, total: 0 };

const summary: AudioSummary = {
  quality: {
    available: true, detail: null, to_check: 0, seconds: null, clipping: none, transcode: none,
  },
  programs: { tempo: { available: true, detail: null }, key: { available: true, detail: null } },
  counts: { not_measured: 3, clear: 0, check: 2, unknown: 0, failed: 0, unavailable: 0 },
  to_measure: 3,
  seconds: null,
  job: null,
  tagged: {
    tracks: 0, compared: 0,
    tempo: { same: 0, half_or_double: 0, different: 0, unknown: 0 },
    key: { same: 0, related: 0, different: 0, unknown: 0 },
  },
};

it('lists what a card counts, and says why measuring could not start', async () => {
  const net = mockFetch({
    [`${API}/audio/summary`]: () => json(summary),
    [`${API}/audio/tracks`]: () => json({ total: 2, page: 1, pages: 1, files: [] }),
    [`${API}/audio/measurements`]: () => refusal(409, 'Tracks are already being measured.'),
  });
  renderWithProviders(<Audio onOpen={() => undefined} />);

  fireEvent.click(await screen.findByRole('button', { name: /To check/ }));
  await waitFor(() =>
    expect(net.requests.some((r) => r.url.includes('/audio/tracks?state=check'))).toBe(true),
  );
  fireEvent.click(screen.getByRole('button', { name: 'Measure 3 tracks' }));

  expect(await screen.findByText('Tracks are already being measured.')).toBeTruthy();
  const posted = net.requests.find((r) => r.method === 'POST');
  expect(JSON.parse(posted?.body ?? 'null')).toEqual({ what: 'missing', retry_failed: false });
});

it.each([
  [null, 'Waiting to start.'],
  ['Waiting for other work', 'Waiting for other work to finish.'],
])('says a queued job gave way only when its stage says so (%s)', async (stage, words) => {
  const job = { job_id: 'j1', state: 'queued', what: 'missing', current: 0, total: 0, stage } as const;
  mockFetch({
    [`${API}/audio/summary`]: () => json({ ...summary, job }),
    [`${API}/audio/tracks`]: () => json({ total: 0, page: 1, pages: 0, files: [] }),
  });
  renderWithProviders(<Audio onOpen={() => undefined} />);

  // Both sections show the one job.
  expect(await screen.findAllByText(words)).toHaveLength(2);
});

it('checks for signs alone or with tempo and key, and shows no result before any', async () => {
  const net = mockFetch({
    [`${API}/audio/summary`]: () =>
      json({ ...summary, quality: { ...summary.quality, to_check: 5 } }),
    [`${API}/audio/tracks`]: () => json({ total: 0, page: 1, pages: 0, files: [] }),
    [`${API}/audio/measurements`]: () => json({ job_id: 'j1' }, 202),
  });
  renderWithProviders(<Audio onOpen={() => undefined} />);
  const posted = () =>
    net.requests
      .filter((r) => r.method === 'POST')
      .map((r) => (JSON.parse(r.body ?? 'null') as { what: string }).what);

  const check = await screen.findByRole('button', { name: 'Check 5 files' });
  fireEvent.click(check);
  await waitFor(() => expect(posted()).toEqual(['all']));
  fireEvent.click(screen.getByRole('checkbox'));
  await waitFor(() => expect((check as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(check);
  await waitFor(() => expect(posted()).toEqual(['all', 'quality']));
  expect(screen.queryByRole('group', { name: 'May be clipped' })).toBeNull();
});

it('offers failed checks again, and counts none of them as checked', async () => {
  const clipping = { ...none, failed: 2, total: 2 };
  const net = mockFetch({
    [`${API}/audio/summary`]: () =>
      json({ ...summary, quality: { ...summary.quality, clipping } }),
    [`${API}/audio/tracks`]: () => json({ total: 0, page: 1, pages: 0, files: [] }),
    [`${API}/audio/measurements`]: () => json({ job_id: 'j1' }, 202),
  });
  renderWithProviders(<Audio onOpen={() => undefined} />);

  const card = within(await screen.findByRole('group', { name: 'May be clipped' }));
  expect(card.getByText('Checked 0 of 2 files')).toBeTruthy();
  expect(card.getByRole('button', { name: 'Failed: 2' })).toBeTruthy();
  expect(card.queryByText('0')).toBeNull();
  expect(card.queryByText('Not checked yet')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Try 2 failed files again' }));
  await waitFor(() => expect(net.requests.some((r) => r.method === 'POST')).toBe(true));
  const posted = net.requests.find((r) => r.method === 'POST');
  expect(JSON.parse(posted?.body ?? 'null')).toEqual({ what: 'quality', retry_failed: true });
});

it('opens the catalogue on the files a result counts', async () => {
  const clipping = { ...none, sign: 2, total: 2 };
  mockFetch({
    [`${API}/audio/summary`]: () =>
      json({ ...summary, quality: { ...summary.quality, clipping } }),
    [`${API}/audio/tracks`]: () => json({ total: 0, page: 1, pages: 0, files: [] }),
  });
  const open = vi.fn();
  renderWithProviders(<Audio onOpen={() => undefined} onOpenCatalogue={open} />);

  const card = within(await screen.findByRole('group', { name: 'May be clipped' }));
  fireEvent.click(card.getByRole('button', { name: /View these files/ }));
  expect(open).toHaveBeenCalledWith({ quality: 'clipping:sign' });
});

const reading = (more: Partial<Reading>): Reading => ({
  state: 'clear', value: '87.50', level: 'clear', reason: null, reason_text: null, from: 0,
  seconds: 200, algorithm: 'tl-tempo', version: '1', program: null, ...more,
});

function detail(container: string, bpm: string | null): MetadataDetail {
  return {
    file: { container },
    current: { bpm, musical_key: null },
    answers: { fields: {} },
    measured: {
      tempo: reading({ half: '43.75', double: '175' }),
      key: reading({ value: 'F#', related: 'Ebm' }),
    },
  } as unknown as MetadataDetail;
}

function show(data: MetadataDetail) {
  const sent: unknown[] = [];
  renderWithProviders(
    <AudioReadings
      data={data}
      answering={{
        busy: false, error: null, answer: (answer) => sent.push(answer),
        undo: () => undefined, stillRight: () => undefined,
      }}
    />,
  );
  return { sent, section: within(screen.getByRole('group', { name: 'From the audio' })) };
}

it('types the standard key name, whatever notation is shown beside it', () => {
  const { sent, section } = show(detail('flac', null));

  expect(section.getByText('It could also be Ebm (2A).')).toBeTruthy();
  fireEvent.click(section.getByRole('button', { name: 'Use Ebm' }));
  expect(sent).toEqual([{ answer: 'value', field: 'musical_key', value: 'Ebm' }]);
});

it('offers an M4A file only whole tempos, and offers nothing over an existing tag', () => {
  const m4a = show(detail('mp4', null));
  expect(m4a.section.getByRole('button', { name: 'Use 175' })).toBeTruthy();
  expect(m4a.section.queryByRole('button', { name: 'Use 43.75' })).toBeNull();
  expect(m4a.section.getByText('An M4A file can only hold a whole number.')).toBeTruthy();
  document.body.innerHTML = '';

  const tagged = show(detail('flac', '120'));
  expect(tagged.section.queryByRole('button', { name: /Use 175|Use 43/ })).toBeNull();
});
