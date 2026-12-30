// @vitest-environment jsdom
//
// The Overview's metric states and the scan-start failure path. MetricCard exists
// to keep "measured zero" apart from "not looked at yet" (CAT-08): rendering
// `count ?? 0` would lose it silently, so each state is asserted by what the owner
// would read.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { Metric } from '../../src/api';
import { MetricCard } from '../../src/components/MetricCard';
import { OverviewPage } from '../../src/pages/OverviewPage';
import { API, installDomPolyfills, json, mockFetch, renderWithProviders } from '../support/app';

installDomPolyfills();

const metric = (over: Partial<Metric>): Metric => ({
  key: 'missing_artist',
  label: 'Missing artist',
  state: 'ok',
  count: 3,
  detail: null,
  filter: 'missing_artist',
  ...over,
});

describe('MetricCard states', () => {
  it('shows a measured number', () => {
    renderWithProviders(<MetricCard metric={metric({ count: 1234 })} />);
    expect(screen.getByText('1,234')).toBeTruthy();
  });

  it('shows a measured zero as 0, not as "not analysed"', () => {
    renderWithProviders(<MetricCard metric={metric({ count: 0 })} />);
    expect(screen.getByText('0')).toBeTruthy();
    expect(screen.queryByText('Not analysed')).toBeNull();
  });

  it('says "Not analysed" and shows no number when nothing has been looked at', () => {
    renderWithProviders(<MetricCard metric={metric({ state: 'not_analysed', count: null })} />);
    expect(screen.getByText('Not analysed')).toBeTruthy();
    expect(screen.queryByText('0')).toBeNull();
  });

  it('says "Scanning…" while a scan is in progress', () => {
    renderWithProviders(<MetricCard metric={metric({ state: 'in_progress', count: null })} />);
    expect(screen.getByText('Scanning…')).toBeTruthy();
  });

  it('says "Not in this release" for a metric that does not exist yet', () => {
    renderWithProviders(<MetricCard metric={metric({ state: 'unavailable', count: null })} />);
    expect(screen.getByText('Not in this release')).toBeTruthy();
  });

  it('opens its files only when there is something to open', () => {
    const open = vi.fn();
    const { unmount } = renderWithProviders(<MetricCard metric={metric({ count: 3 })} onOpen={open} />);
    fireEvent.click(screen.getByText('Missing artist'));
    expect(open).toHaveBeenCalledWith('missing_artist');
    unmount();

    open.mockClear();
    renderWithProviders(<MetricCard metric={metric({ count: 0 })} onOpen={open} />);
    fireEvent.click(screen.getByText('Missing artist'));
    expect(screen.queryByText('View these files →')).toBeNull();
    expect(open).not.toHaveBeenCalled();
  });

  it('is not clickable when its state is not ok, whatever count it carries', () => {
    const open = vi.fn();
    renderWithProviders(
      <MetricCard metric={metric({ state: 'not_analysed', count: 9 })} onOpen={open} />,
    );
    fireEvent.click(screen.getByText('Missing artist'));
    expect(open).not.toHaveBeenCalled();
  });
});

describe('starting a scan', () => {
  const library = {
    id: 'lib', name: 'Main', root_path: '/music', quarantine_path: '_quarantine', exclusions: [],
  };

  it('tells the owner when the scan could not be started, and why', async () => {
    mockFetch({
      [`${API}/catalogue/overview`]: () => json({ library, last_scan: null, metrics: [] }),
      [`${API}/jobs`]: () => json({ total: 0, jobs: [] }),
      [`${API}/catalogue/scans`]: () =>
        json({ code: 'conflict', message: 'A scan is already running.' }, 409),
    });
    renderWithProviders(<OverviewPage onOpenFilter={() => undefined} />);

    fireEvent.click(await screen.findByRole('button', { name: 'Scan for changes' }));

    expect(await screen.findByText('Could not start the scan')).toBeTruthy();
    await waitFor(() => expect(screen.getByText('A scan is already running.')).toBeTruthy());
  });

  it('opens the catalogue from a sign to check, where one was found', async () => {
    const counts = {
      sign: 2, none: 0, unknown: 0, failed: 0, unavailable: 0, not_checked: 0, total: 2,
    };
    mockFetch({
      [`${API}/catalogue/overview`]: () => json({ library, last_scan: null, metrics: [] }),
      [`${API}/jobs`]: () => json({ total: 0, jobs: [] }),
      [`${API}/audio/summary`]: () =>
        json({ job: null, quality: { available: true, clipping: counts, transcode: counts } }),
    });
    const open = vi.fn();
    renderWithProviders(<OverviewPage onOpenFilter={() => undefined} onOpen={open} />);

    const card = within(await screen.findByRole('group', { name: 'May be clipped' }));
    fireEvent.click(card.getByRole('button', { name: /View these files/ }));
    expect(open).toHaveBeenCalledWith({ page: 'catalogue', filters: { quality: 'clipping:sign' } });
  });

  it('offers no scan when no library exists, and says what to check', async () => {
    mockFetch({
      [`${API}/catalogue/overview`]: () => json({ library: null, last_scan: null, metrics: [] }),
      [`${API}/jobs`]: () => json({ total: 0, jobs: [] }),
    });
    renderWithProviders(<OverviewPage onOpenFilter={() => undefined} />);

    expect(await screen.findByText('No library configured')).toBeTruthy();
    const button = screen.getByRole('button', { name: 'Scan for changes' });
    expect((button as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('the last scan when it did not go cleanly', () => {
  const library = {
    id: 'lib', name: 'Main', root_path: '/music', quarantine_path: '_quarantine', exclusions: [],
  };
  const scan = {
    id: 's1', mode: 'full', status: 'completed', coverage_complete: false, files_seen: 100,
    files_added: 90, files_updated: 0, files_unchanged: 0, files_unsupported: 4, files_promoted: 0,
    files_failed: 6, files_missing: 0, errors: 8, error: null,
    started_at: '2026-12-01T10:00:00Z', finished_at: '2026-12-01T10:05:00Z',
    inaccessible_paths: Array.from({ length: 8 }, (_, n) => ({
      path: `Unreadable/${n}`, error: 'Permission denied',
    })),
  };

  it('says coverage was incomplete, that nothing was marked missing, and how many files failed', async () => {
    mockFetch({
      [`${API}/catalogue/overview`]: () => json({ library, last_scan: scan, metrics: [] }),
      [`${API}/jobs`]: () => json({ total: 0, jobs: [] }),
    });
    renderWithProviders(<OverviewPage onOpenFilter={() => undefined} />);

    const alert = (await screen.findByText('Coverage was incomplete')).closest('[role="alert"]');
    expect(alert?.textContent).toContain('no file has been marked missing');
    expect(screen.getByText('Failed').nextSibling?.textContent).toBe('6');
    expect(screen.getByText('Missing').nextSibling?.textContent).toBe('0');
  });

  async function alertFor(unreadable: number) {
    const inaccessible_paths = Array.from({ length: unreadable }, (_, n) => ({
      path: `Unreadable/${n}`, error: 'Permission denied',
    }));
    mockFetch({
      [`${API}/catalogue/overview`]: () =>
        json({ library, last_scan: { ...scan, inaccessible_paths }, metrics: [] }),
      [`${API}/jobs`]: () => json({ total: 0, jobs: [] }),
    });
    renderWithProviders(<OverviewPage onOpenFilter={() => undefined} />);
    return (await screen.findByText('Coverage was incomplete')).closest('[role="alert"]');
  }

  it.each([
    [6, 'Showing 5 of 6 unreadable directories; 1 more is not shown here.'],
    [12, 'Showing 5 of 12 unreadable directories; 7 more are not shown here.'],
  ])('names five of %i unreadable directories and says how many it left out', async (count, line) => {
    const alert = await alertFor(count);
    expect(screen.getAllByText('Permission denied')).toHaveLength(5);
    expect(screen.getByText('Unreadable/0')).toBeTruthy();
    expect(screen.queryByText('Unreadable/5')).toBeNull();
    expect(alert?.textContent).toContain(line);
  });

  it('names all of exactly five unreadable directories and claims nothing was left out', async () => {
    const alert = await alertFor(5);
    expect(screen.getAllByText('Permission denied')).toHaveLength(5);
    expect(screen.getByText('Unreadable/4')).toBeTruthy();
    expect(alert?.textContent).not.toMatch(/not shown here/);
  });

  it('shows why an interrupted scan stopped, claims nothing it did not record, and offers another', async () => {
    const interrupted = {
      ...scan, status: 'failed', error: 'Interrupted: the worker stopped.', inaccessible_paths: [],
      files_seen: 0, files_added: 0, files_unsupported: 0, files_failed: 0, errors: 0,
    };
    mockFetch({
      [`${API}/catalogue/overview`]: () => json({ library, last_scan: interrupted, metrics: [] }),
      [`${API}/jobs`]: () => json({ total: 0, jobs: [] }),
    });
    renderWithProviders(<OverviewPage onOpenFilter={() => undefined} />);

    expect(await screen.findByText('Interrupted: the worker stopped.')).toBeTruthy();
    expect(screen.queryByText('Coverage was incomplete')).toBeNull();
    for (const label of ['Seen', 'Added', 'Missing']) expect(screen.queryByText(label)).toBeNull();
    for (const name of ['Scan for changes', 'Full verification scan']) {
      expect(screen.getByRole<HTMLButtonElement>('button', { name }).disabled).toBe(false);
    }
  });

  it('shows a clean scan with no alert', async () => {
    mockFetch({
      [`${API}/catalogue/overview`]: () =>
        json({ library, last_scan: { ...scan, coverage_complete: true, files_failed: 0 }, metrics: [] }),
      [`${API}/jobs`]: () => json({ total: 0, jobs: [] }),
    });
    renderWithProviders(<OverviewPage onOpenFilter={() => undefined} />);
    await screen.findByText('Last scan');
    expect(screen.queryByText('Coverage was incomplete')).toBeNull();
  });
});
