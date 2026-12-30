// @vitest-environment jsdom
//
// Covers: the signs of poor audio keep their four states apart, and each Overview figure
// opens the list it counts.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import type { Quality, QualityReading, SignCounts } from '../../src/api';
import { signLines } from '../../src/components/qualityText';
import { SignsToCheck } from '../../src/components/SignsToCheck';
import { CataloguePage } from '../../src/pages/CataloguePage';
import { API, installDomPolyfills, json, mockFetch, renderWithProviders } from '../support/app';

installDomPolyfills();

const reading = (more: Partial<QualityReading>): QualityReading => ({
  state: 'not_checked', value: null, detail: {}, reason: null, reason_text: null,
  algorithm: null, version: null, measured_at: null, ...more,
});

it('says each state differently, and nothing about a lossy source for a lossy file', () => {
  const said = (state: QualityReading['state'], more: Partial<QualityReading> = {}) => {
    const one = reading({ state, ...more });
    const quality: Quality = { bandwidth: one, clipping: one, transcode: null };
    return signLines(quality, 'full').map((line) => line.words);
  };

  expect(said('not_checked')).toEqual(['Not checked yet.']);
  expect(said('unavailable')).toEqual(['Not available: FFmpeg is not installed.']);
  expect(said('failed', { reason_text: 'The audio could not be read.' })).toEqual([
    'Failed: The audio could not be read.',
  ]);

  const lossy: Quality = {
    bandwidth: reading({ state: 'reading', value: '16800' }),
    clipping: reading({ state: 'none' }),
    transcode: null,
  };
  expect(signLines(lossy, 'full').map((line) => line.words)).toEqual([
    'Sound up to about 16.8 kHz.',
    'No sign of clipping.',
  ]);
});

const counts = (more: Partial<SignCounts>): SignCounts => ({
  sign: 0, none: 0, unknown: 0, failed: 0, unavailable: 0, not_checked: 0, total: 0, ...more,
});

it('opens the files a figure counts, and gives no figure before anything is checked', async () => {
  mockFetch({
    [`${API}/audio/summary`]: () =>
      json({
        job: null,
        quality: {
          available: true,
          detail: null,
          transcode: counts({ not_checked: 4, total: 4 }),
          clipping: counts({ sign: 2, unknown: 1, not_checked: 3, total: 6 }),
        },
      }),
  });
  const open = vi.fn();
  renderWithProviders(<SignsToCheck onOpen={open} />);

  const lossy = within(await screen.findByRole('group', { name: 'May be made from a lossy file' }));
  expect(lossy.getByText('Not checked yet')).toBeTruthy();
  expect(lossy.queryByText(/0/)).toBeNull();

  const clipped = within(screen.getByRole('group', { name: 'May be clipped' }));
  expect(clipped.getByText('Checked 3 of 6 files')).toBeTruthy();
  fireEvent.click(clipped.getByRole('button', { name: /View these files/ }));
  fireEvent.click(clipped.getByRole('button', { name: 'Could not tell: 1' }));
  expect(open.mock.calls).toEqual([['clipping:sign'], ['clipping:unknown']]);
});

it('lists the files of an audio sign it was opened with, until the filters are reset', async () => {
  const net = mockFetch({
    [`${API}/catalogue/files`]: () =>
      json({ total: 0, page: 1, page_size: 50, pages: 0, files: [] }),
  });
  renderWithProviders(<CataloguePage initialQuality="clipping:sign" />);
  const listed = () => net.requests.filter((r) => r.url.includes('/catalogue/files')).at(-1)?.url;

  expect(await screen.findByText('0 files matching “May be clipped”')).toBeTruthy();
  expect(listed()).toContain('quality=clipping%3Asign');
  fireEvent.click(screen.getByRole('button', { name: 'Reset filters' }));
  await waitFor(() => expect(listed()).not.toContain('quality='));
});
