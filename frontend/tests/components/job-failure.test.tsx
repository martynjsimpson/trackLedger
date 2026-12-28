// @vitest-environment jsdom
//
// A failed job has to be readable and copyable by someone on plain http, where
// the browser offers no clipboard object.
import { fireEvent, screen, within } from '@testing-library/react';
import { afterEach, beforeAll, expect, it, vi } from 'vitest';

import { JobsPage } from '../../src/pages/JobsPage';
import { API, installDomPolyfills, json, mockFetch, renderWithProviders } from '../support/app';

installDomPolyfills();

// Mantine's autosizing text area listens for fonts loading, which jsdom does not model.
beforeAll(() => {
  Object.defineProperty(document, 'fonts', {
    configurable: true,
    value: { addEventListener: () => undefined, removeEventListener: () => undefined },
  });
});

afterEach(() => {
  Reflect.deleteProperty(navigator, 'clipboard');
  Reflect.deleteProperty(document, 'execCommand');
});

const REPORT = 'TrackLedger job failed\nTask: Library scan\nError: Input/output error';

const job = (id: string, state: string, failure: object | null) => ({
  job_id: id, kind: id, state, failure, controllable: false, coverage: null, mode: 'full',
  started_at: '2026-12-27T09:00:00Z', finished_at: '2026-12-27T09:01:00Z', result: null,
  error: null, subject: null, errors: null,
});

async function history() {
  mockFetch({
    [`${API}/job-activity`]: ({ url }) => {
      const jobs = url.includes('pane=history')
        ? [
            job('part_way', 'failed', {
              working_on: 'the whole library (full run)', reached: '120 files read',
              error: 'Input/output error', text: REPORT,
            }),
            job('at_once', 'failed', {
              working_on: 'Albums/Stomp.mp3', reached: null, error: 'Decoder failed', text: REPORT,
            }),
            job('stopped', 'cancelled', null),
          ]
        : [];
      return json({ total: jobs.length, jobs });
    },
  });
  renderWithProviders(<JobsPage />);
  const row = async (kind: string) =>
    (await screen.findByText(kind)).closest('tr') as HTMLTableRowElement;
  return { partWay: await row('part_way'), atOnce: await row('at_once'), stopped: await row('stopped') };
}

it('says what a failed job was working on and how far it got, and nothing for a cancelled one', async () => {
  const { partWay, atOnce, stopped } = await history();

  expect(partWay.textContent).toContain('Working on: the whole library (full run)');
  expect(partWay.textContent).toContain('Got to: 120 files read');
  expect(atOnce.textContent).toContain('Working on: Albums/Stomp.mp3');
  expect(atOnce.textContent).toContain('Failed before reporting any progress');
  expect(within(stopped).queryByRole('button', { name: 'Show details to copy' })).toBeNull();
});

it.each([
  { how: 'through the clipboard', clipboard: true, fallback: false, says: 'Copied.' },
  { how: 'by selection without a clipboard', clipboard: false, fallback: true, says: 'Copied.' },
  {
    how: 'not at all, and says so', clipboard: false, fallback: false,
    says: 'Not copied. Select the text below and copy it yourself.',
  },
])('copies the report $how', async ({ clipboard, fallback, says }) => {
  const writeText = vi.fn(() => Promise.resolve());
  if (clipboard) {
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
  }
  let selected = '';
  Object.defineProperty(document, 'execCommand', {
    configurable: true,
    value: () => {
      const field = document.activeElement as HTMLTextAreaElement;
      selected = field.value.slice(field.selectionStart, field.selectionEnd);
      return fallback;
    },
  });
  const { partWay } = await history();

  fireEvent.click(within(partWay).getByRole('button', { name: 'Show details to copy' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Copy' }));

  expect((await screen.findByRole('status')).textContent).toBe(says);
  if (clipboard) expect(writeText).toHaveBeenCalledWith(REPORT);
  else expect(selected).toBe(REPORT);
});
