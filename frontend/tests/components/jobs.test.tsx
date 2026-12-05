// @vitest-environment jsdom
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { expect, it } from 'vitest';
import { JobsPage } from '../../src/pages/JobsPage';
import { API, installDomPolyfills, json, mockFetch, renderWithProviders } from '../support/app';

installDomPolyfills();

it('requests running and finished jobs independently and shows waveform identity on failure', async () => {
  const net = mockFetch({
    [API + '/job-activity']: ({ url }) => {
      const params = new URL(url, 'http://localhost').searchParams;
      const running = params.get('pane') === 'running';
      return json({
        total: running ? 1 : 30,
        jobs: [
          {
            job_id: running ? 'scan' : 'wave',
            kind: running ? 'library_scan' : 'peak_envelope',
            state: running ? 'running' : 'failed',
            controllable: true,
            coverage: null,
            mode: running ? 'full' : null,
            started_at: '2026-12-04T09:00:00Z',
            finished_at: running ? null : '2026-12-04T09:02:00Z',
            progress_stage: 'Scanning',
            progress_current: 4,
            progress_total: 10,
            subject: running
              ? null
              : {
                  file_id: 'file-123',
                  revision_id: 'rev-456',
                  path: 'Albums/Stomp.mp3',
                  current_path: false,
                },
            error: running ? null : 'Decoder failed',
          },
        ],
      });
    },
  });
  renderWithProviders(<JobsPage />);
  const running = (await screen.findByText('library_scan')).closest('table');
  const history = (await screen.findByText('Stomp.mp3')).closest('table');
  expect(running?.textContent).toContain('4 / 10');
  expect(history?.textContent).toContain('2m 0s');
  expect(history?.textContent).toContain('rev-456');
  expect(history?.textContent).toContain('Decoder failed');
  expect(history?.textContent).not.toContain('library_scan');
  fireEvent.click(within(history as HTMLTableElement).getByRole('button', { name: 'Started' }));
  const next = await screen.findByRole('button', { name: 'next' });
  await waitFor(() => expect((next as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(next);
  await waitFor(() =>
    expect(net.requests.some(({ url }) => url.includes('pane=history&page=2&sort=started_at'))).toBe(true),
  );
});

it.each([
  ['09:00:09', '0m 9s'],
  ['09:59:59', '59m 59s'],
  ['10:00:00', '1h 0m'],
  ['11:07:59', '2h 7m'],
])('formats a job ending at %s as %s', async (end, expected) => {
  mockFetch({
    [API + '/job-activity']: ({ url }) =>
      json(
        url.includes('pane=history')
          ? {
              total: 1,
              jobs: [
                {
                  job_id: 'done',
                  kind: 'scan',
                  state: 'succeeded',
                  started_at: '2026-12-04T09:00:00Z',
                  finished_at: `2026-12-04T${end}Z`,
                },
              ],
            }
          : { total: 0, jobs: [] },
      ),
  });
  renderWithProviders(<JobsPage />);
  expect(await screen.findByText(expected)).toBeTruthy();
});
