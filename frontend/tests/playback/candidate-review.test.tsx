// @vitest-environment jsdom
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { App } from '../../src/App';
import {
  API, appRoutes, groupRow, installDomPolyfills, json, mockFetch, renderWithProviders,
} from '../support/app';
import { withMediaFake } from '../support/media';

vi.mock('../../src/pages/OverviewPage', () => import('../support/harnessOverview'));
installDomPolyfills();
withMediaFake();

const side = (id: string, seconds: number) => ({
  file_id: id, revision_id: `r-${id}`, path: `${id}.mp3`, title: id,
  playable: true, duration_seconds: seconds, container: 'mp3', audio_codec: 'mp3',
});
const pair = {
  id: 'pair', classification: 'related_candidate', method: 'fingerprint',
  meaning: { label: 'Similar audio' }, score: 0.9, evidence: {},
  a: side('short', 210), b: side('long', 300),
};
const ready = (id: string, seconds: number) => ({
  status: 'ready', file_id: id, duration_ms: seconds * 1000, truncated: false,
  encoding: 'int16le-minmax-interleaved', sample_format: 's16le',
  channel_reduction: 'peak-across-channels', amplitude_scaling: 'none',
  full_scale: 32767, bucket_count: 1, peaks: 'AID/fw==',
});

async function openDuplicates() {
  renderWithProviders(<App />);
  await screen.findByRole('button', { name: 'Start flac-a' });
  fireEvent.click(screen.getByText('Duplicates', { selector: '[class*="NavLink-label"]' }));
}

it('shows the decision reason separately from the full keeper location', async () => {
  const folder = 'Collection/Repeated long album title';
  const row = { ...groupRow('bytes:one'), recommendation: {
    outcome: 'recommended', reason_code: 'preferred_location',
    path: `${folder}/song.mp3`, summary: 'Full comparison with the runner up',
  } };
  mockFetch(appRoutes({ [`${API}/duplicates/groups`]: () => json({ total: 1, pages: 1, groups: [row] }) }));
  await openDuplicates();
  const reason = await screen.findByText('Equal on audio, metadata and artwork, so location decides:');
  const filename = screen.getByText('song.mp3');
  expect(reason.closest('td')).not.toBe(filename.closest('td'));
  expect(filename.closest('td')?.textContent).toContain(`${folder}/`);
});

it('reads one batch on browse and renders both previews to scale after Play', async () => {
  let generated = false;
  const net = mockFetch(appRoutes({
    [`${API}/duplicates/pairs`]: () => json({ total: 1, pages: 1, pairs: [pair] }),
    [`${API}/catalogue/cached-peaks`]: () => json({
      'r-short': ready('short', 210), ...(generated ? { 'r-long': ready('long', 300) } : {}),
    }),
    [`${API}/catalogue/files/long/peaks`]: () => {
      generated = true;
      return json(ready('long', 300));
    },
  }));
  await openDuplicates();
  fireEvent.click(await screen.findByLabelText('Candidates'));
  expect(await screen.findByText('Play to generate waveform')).toBeTruthy();
  expect(screen.getByLabelText('Waveform for short.mp3').getAttribute('width')).toBe('70%');
  expect(net.requests.filter(r => r.url.includes('/cached-peaks'))).toHaveLength(1);
  expect(net.requests.some(r => r.url.includes('/peaks'))).toBe(false);
  fireEvent.click(screen.getByRole('button', { name: 'Play long' }));
  expect((await screen.findByLabelText('Waveform for long.mp3')).getAttribute('width')).toBe('100%');
});

it('reports a failed cache lookup without trying to generate either preview', async () => {
  const net = mockFetch(appRoutes({
    [`${API}/duplicates/pairs`]: () => json({ total: 1, pages: 1, pairs: [pair] }),
    [`${API}/catalogue/cached-peaks`]: () => json({ message: 'Unavailable' }, 503),
  }));
  await openDuplicates();
  fireEvent.click(await screen.findByLabelText('Candidates'));
  expect(await screen.findAllByText('Waveform unavailable')).toHaveLength(2);
  expect(net.requests.some(r => r.url.includes('/peaks'))).toBe(false);
});

it('confirms the entire frozen keeper batch when the modal displays only 50 examples', async () => {
  localStorage.clear();
  const endpoint = API+'/duplicates/keeper-batches';
  const net=mockFetch(appRoutes({
    [endpoint]:()=>json({batch_id:'batch-1',groups_requested:9927,groups_to_apply:5553,files_affected:11106,
      copies_to_mark_unwanted:5553,preview:Array.from({length:50},(_,i)=>({group_key:'bytes:'+i,members:2,reason:'Preferred location'})),exceptions:[]}),
    [endpoint+'/batch-1']:({method})=>method==='POST'?json({job_id:'job-1'}):json({state:'running',total:5553,saved:100,processed:101,skips:[]}),
  }));
  await openDuplicates();
  fireEvent.click(await screen.findByRole('button',{name:'Accept suggested keepers…'}));
  fireEvent.click(await screen.findByRole('button',{name:'Accept 5,553 suggestion(s)'}));
  expect(await screen.findByText(/101 of 5553 processed/)).toBeTruthy();
  expect(net.requests.filter(r=>r.method==='POST' && r.url===endpoint+'/batch-1')).toHaveLength(1);
  expect(localStorage.getItem('trackledger:job:keeper-batch')).toBe('batch-1');
  localStorage.clear();
});


it('generates only missing playable revisions from both sides of the displayed page', async () => {
  const net = mockFetch(appRoutes({
    [API + '/duplicates/pairs']: () => json({ total: 26, pages: 2, pairs: [
      pair,
      { ...pair, id: 'again', a: pair.b, b: side('cached', 200) },
      { ...pair, id: 'pending', a: side('queued', 210), b: { ...side('missing', 200), playable: false } },
    ] }),
    [API + '/catalogue/cached-peaks']: () => json({
      'r-cached': ready('cached', 200), 'r-queued': { status: 'pending' },
    }),
    [API + '/catalogue/files/short/peaks']: () => json({ status: 'pending' }),
    [API + '/catalogue/files/long/peaks']: () => json({ status: 'pending' }),
  }));
  await openDuplicates();
  fireEvent.click(await screen.findByLabelText('Candidates'));
  await screen.findByLabelText('Waveform for cached.mp3');
  fireEvent.click(screen.getByRole('button', { name: 'Generate waveforms' }));
  await waitFor(() => expect(net.requests.filter(r => r.url.includes('/peaks?')).map(r => r.url))
    .toEqual([API + '/catalogue/files/short/peaks?revision=r-short', API + '/catalogue/files/long/peaks?revision=r-long']));
  expect(net.requests.some(r => r.url.includes('page=2'))).toBe(false);
});
