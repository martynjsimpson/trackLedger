// @vitest-environment jsdom
//
// WORK-038: the handles to jobs in flight, read back from the browser. The ID
// goes into a request path, and releases before 0.5.6 stored it under other keys.
import { screen, waitFor } from '@testing-library/react';
import type { ReactElement } from 'react';
import { beforeEach, describe, expect, it } from 'vitest';

import { RecordingRulePanel } from '../../src/components/RecordingRulePanel';
import { DuplicatesPage } from '../../src/pages/DuplicatesPage';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, renderWithProviders,
} from '../support/app';

installDomPolyfills();
beforeEach(() => localStorage.clear());

const ID = '3f2b8c1e-9a4d-4e7b-8c2a-1d5f6a7b8c9d';

function mount(ui: ReactElement) {
  const net = mockFetch(appRoutes({
    [`${API}/duplicates/recording-rules`]: () => json({
      audio: true, tags: true, similarity: 0.98, coverage: 0.98, duration: 2, leading: 3, trailing: 3,
    }),
  }));
  renderWithProviders(ui);
  return net;
}

describe.each([
  {
    name: 'recording review', old: 'recordingReviewJob', key: 'trackledger:job:recording-review',
    ui: <RecordingRulePanel />, path: `${API}/jobs/`,
    ready: () => screen.findByText('Preview rules'),
  },
  {
    name: 'keeper batch', old: 'keeperBatch', key: 'trackledger:job:keeper-batch',
    ui: <DuplicatesPage />, path: `${API}/duplicates/keeper-batches/`,
    ready: () => screen.findByText('Identical bytes:one'),
  },
])('the $name handle', ({ old, key, ui, path, ready }) => {
  it.each(['old', 'new'])('is honoured from the %s key and kept only in the new one', async (from) => {
    localStorage.setItem(from === 'old' ? old : key, ID);

    const net = mount(ui);

    await waitFor(() => expect(net.requests.some((r) => r.url.startsWith(path + ID))).toBe(true));
    expect(localStorage.getItem(key)).toBe(ID);
    expect(localStorage.getItem(old)).toBeNull();
  });

  it.each(['old', 'new'])('is dropped when the %s key holds no ID', async (from) => {
    localStorage.setItem(from === 'old' ? old : key, '../../auth/logout');

    const net = mount(ui);

    await ready();
    expect(net.requests.filter((r) => r.url.startsWith(path))).toHaveLength(0);
    expect(screen.queryByText(/Verification |Keeper batch ·/)).toBeNull();
    expect([localStorage.getItem(old), localStorage.getItem(key)]).toEqual([null, null]);
  });
});
