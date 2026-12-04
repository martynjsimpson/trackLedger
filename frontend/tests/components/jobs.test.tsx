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
  expect(history?.textContent).toContain('rev-456');
  expect(history?.textContent).toContain('Decoder failed');
  expect(history?.textContent).not.toContain('library_scan');
  fireEvent.click(within(history as HTMLTableElement).getByRole('button', { name: 'Started' }));
  const next = screen.getAllByRole('button', { name: 'Next' }).at(-1);
  await waitFor(()=>expect((next as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(next as HTMLButtonElement);
  await screen.findByText('Page 2 of 2');
  expect(net.requests.some(({ url }) => url.includes('pane=history&page=2&sort=started_at'))).toBe(
    true,
  );
});
