// @vitest-environment jsdom
//
// The jobs page after two shared extractions:
//   WORK-032  the sortable header (regression: the jobs table must behave
//             exactly as it did when it owned a private copy), and
//   WORK-035  the filter reset (three panes, each with its own, one of them
//             history-only "Finished since").
//
// tests/components/jobs.test.tsx is left as it was; this file adds to it.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { JobsPage } from '../../src/pages/JobsPage';
import { API, installDomPolyfills, json, mockFetch, renderWithProviders } from '../support/app';

installDomPolyfills();

type Pane = 'running' | 'history' | 'queued';
const HEADINGS: Record<Pane, string> = { running: 'Running Jobs', history: 'Job History', queued: 'Queued Jobs' };

function mountJobs() {
  const net = mockFetch({
    [`${API}/job-activity`]: ({ url }) => {
      const pane = new URL(url, 'http://x').searchParams.get('pane');
      return json({
        total: 30,
        jobs: [
          {
            job_id: `job-${String(pane)}`, kind: `${String(pane)}_task`, state: pane === 'history' ? 'succeeded' : 'running',
            controllable: false, coverage: null, mode: 'full', started_at: '2026-12-04T09:00:00Z',
            finished_at: pane === 'history' ? '2026-12-04T09:02:00Z' : null,
            progress_stage: 'Scanning', progress_current: 1, progress_total: 2, subject: null, error: null,
          },
        ],
      });
    },
  });
  const { client } = renderWithProviders(<JobsPage />);
  /** Every request made for one pane, as parsed parameters, oldest first. */
  const requests = (pane: Pane) =>
    net.requests
      .filter((r) => r.url.startsWith(`${API}/job-activity`))
      .map((r) => new URL(r.url, 'http://x').searchParams)
      .filter((p) => p.get('pane') === pane);
  // What the pane is showing NOW: the query it is observing. This is not the
  // last request made, because returning to an earlier state (a reset, a
  // reversed sort) lands on a cached query and asks the server nothing.
  const last = (pane: Pane) => {
    const active = client
      .getQueryCache()
      .findAll({ queryKey: ['job-activity'] })
      .filter((q) => q.getObserversCount() > 0)
      .map((q) => new URLSearchParams(String(q.queryKey[1])))
      .find((p) => p.get('pane') === pane);
    if (!active) throw new Error(`no active query for ${pane}`);
    return active;
  };
  return { net, requests, last };
}

/** A pane is the section under its heading; each has its own filters and reset. */
function pane(name: Pane): HTMLElement {
  const heading = screen.getByRole('heading', { name: HEADINGS[name] });
  return heading.parentElement as HTMLElement;
}
async function ready(name: Pane) {
  await waitFor(() => expect(within(pane(name)).queryByText(`${name}_task`)).not.toBeNull());
}
async function openQueue() {
  const details = screen.getByText('Queue controls').closest('details') as HTMLDetailsElement;
  details.open = true;
  fireEvent(details, new Event('toggle'));
  await screen.findByRole('heading', { name: HEADINGS.queued });
  await ready('queued');
}
const resetOf = (name: Pane) => within(pane(name)).getByRole<HTMLButtonElement>('button', { name: 'Reset filters' });
const headerOf = (name: Pane, label: string) => within(pane(name)).getByRole('columnheader', { name: label });
const buttonOf = (name: Pane, label: string) => within(pane(name)).getByRole('button', { name: label });
const selectOf = (name: Pane, label: string) => within(pane(name)).getByRole<HTMLSelectElement>('combobox', { name: label });
const taskOf = (name: Pane) => within(pane(name)).getByRole<HTMLInputElement>('textbox', { name: 'Task' });
const sinceOf = (name: Pane) => within(pane(name)).getByLabelText<HTMLInputElement>('Finished since');
const activePage = (name: Pane) =>
  within(pane(name)).getAllByRole('button').find((b) => b.getAttribute('data-active') === 'true')?.textContent;

describe('jobs table sorting is unchanged by the shared header (WORK-032 regression)', () => {
  it('asks for the same sorts as before: running by Started and history by Finished, newest first', async () => {
    const { last } = mountJobs();
    await ready('running');
    await ready('history');
    expect(last('running').toString()).toBe('pane=running&page=1&sort=started_at&descending=true');
    expect(last('history').toString()).toBe('pane=history&page=1&sort=finished_at&descending=true');
  });

  it('marks Started descending in the running pane and Finished descending in history, and nothing else', async () => {
    mountJobs();
    await ready('running');
    await ready('history');
    expect(headerOf('running', 'Started').getAttribute('aria-sort')).toBe('descending');
    expect(headerOf('history', 'Finished').getAttribute('aria-sort')).toBe('descending');
    // Started exists in history too but is not the active column there.
    expect(headerOf('history', 'Started').hasAttribute('aria-sort')).toBe(false);
    for (const label of ['Task', 'Mode', 'Status', 'Coverage', 'Elapsed']) {
      expect(headerOf('running', label).hasAttribute('aria-sort')).toBe(false);
    }
    expect(within(pane('running')).queryByRole('columnheader', { name: 'Finished' })).toBeNull();
  });

  it('reverses the active column on a click and the request carries sort and descending', async () => {
    const { last } = mountJobs();
    await ready('history');
    fireEvent.click(buttonOf('history', 'Finished'));
    await waitFor(() => expect(last('history').get('descending')).toBe('false'));
    expect(last('history').get('sort')).toBe('finished_at');
    await waitFor(() => expect(headerOf('history', 'Finished').getAttribute('aria-sort')).toBe('ascending'));

    fireEvent.click(buttonOf('history', 'Finished'));
    await waitFor(() => expect(headerOf('history', 'Finished').getAttribute('aria-sort')).toBe('descending'));
    expect(last('history').get('descending')).toBe('true');
  });

  it('starts a newly chosen column descending, moves aria-sort to it, and leaves the other pane alone', async () => {
    const { last } = mountJobs();
    await ready('history');
    await ready('running');
    fireEvent.click(buttonOf('history', 'Status'));
    await waitFor(() => expect(last('history').get('sort')).toBe('state'));
    expect(last('history').get('descending')).toBe('true');
    expect(headerOf('history', 'Status').getAttribute('aria-sort')).toBe('descending');
    expect(headerOf('history', 'Finished').hasAttribute('aria-sort')).toBe(false);
    expect(last('running').get('sort')).toBe('started_at');
  });

  it('resets the pane to page 1 on a sort', async () => {
    const { last } = mountJobs();
    await ready('history');
    fireEvent.click(within(pane('history')).getByRole('button', { name: 'next' }));
    await waitFor(() => expect(last('history').get('page')).toBe('2'));
    fireEvent.click(buttonOf('history', 'Duration'));
    await waitFor(() => expect(last('history').get('sort')).toBe('duration'));
    expect(last('history').get('page')).toBe('1');
  });

  it('offers no sort on the Result and Progress columns', async () => {
    mountJobs();
    await ready('history');
    await ready('running');
    expect(within(pane('history')).queryByRole('button', { name: 'Result' })).toBeNull();
    expect(headerOf('history', 'Result').hasAttribute('aria-sort')).toBe(false);
    expect(within(pane('running')).queryByRole('button', { name: 'Progress' })).toBeNull();
  });
});

describe('Reset filters on the jobs page (WORK-035)', () => {
  it('is inert in every pane while nothing is filtered, and does not ask the server again', async () => {
    const { net } = mountJobs();
    await ready('running');
    await ready('history');
    await openQueue();
    const before = net.requests.length;
    for (const name of ['running', 'history', 'queued'] as const) {
      expect(resetOf(name).disabled).toBe(true);
      fireEvent.click(resetOf(name));
    }
    expect(net.requests.length).toBe(before);
  });

  it('history: returns Task, Mode, Status, Coverage and Finished since to unfiltered, and the selects DISPLAY it', async () => {
    const { last } = mountJobs();
    await ready('history');
    fireEvent.change(taskOf('history'), { target: { value: 'scan' } });
    fireEvent.change(selectOf('history', 'Mode'), { target: { value: 'full' } });
    fireEvent.change(selectOf('history', 'Status'), { target: { value: 'failed' } });
    fireEvent.change(selectOf('history', 'Coverage'), { target: { value: 'false' } });
    fireEvent.change(sinceOf('history'), { target: { value: '2026-12-01' } });
    await waitFor(() => expect(last('history').get('since')).toBe('2026-12-01'));
    const filtered = last('history');
    expect([filtered.get('task'), filtered.get('mode'), filtered.get('state'), filtered.get('coverage')])
      .toEqual(['scan', 'full', 'failed', 'false']);
    expect(selectOf('history', 'Status').value).toBe('failed');
    expect(resetOf('history').disabled).toBe(false);

    fireEvent.click(resetOf('history'));

    // The controlled selects must show the unfiltered option, not just have
    // stopped sending the parameter: a select left on 'full' while the query
    // is unfiltered is a table that lies about what it is showing.
    expect(taskOf('history').value).toBe('');
    expect(selectOf('history', 'Mode').value).toBe('');
    expect(selectOf('history', 'Status').value).toBe('');
    expect(selectOf('history', 'Coverage').value).toBe('');
    expect(sinceOf('history').value).toBe('');
    expect(within(selectOf('history', 'Mode')).getByRole('option', { name: 'All', selected: true })).toBeTruthy();
    await waitFor(() => expect(last('history').toString()).toBe('pane=history&page=1&sort=finished_at&descending=true'));
    expect(resetOf('history').disabled).toBe(true);
  });

  it('history: the history-only "Finished since" filter alone enables the reset and is cleared by it', async () => {
    mountJobs();
    await ready('history');
    fireEvent.change(sinceOf('history'), { target: { value: '2026-12-01' } });
    expect(resetOf('history').disabled).toBe(false);
    fireEvent.click(resetOf('history'));
    expect(sinceOf('history').value).toBe('');
    expect(resetOf('history').disabled).toBe(true);
  });

  it('running: its Status select has its own options, and a reset shows All again', async () => {
    const { last } = mountJobs();
    await ready('running');
    const status = selectOf('running', 'Status');
    expect(within(status).getAllByRole('option').map((o) => o.textContent)).toEqual(['All', 'Running', 'Cancelling']);
    fireEvent.change(selectOf('running', 'Mode'), { target: { value: 'incremental' } });
    fireEvent.change(status, { target: { value: 'cancel_requested' } });
    await waitFor(() => expect(last('running').get('state')).toBe('cancel_requested'));
    expect(last('running').get('mode')).toBe('incremental');

    fireEvent.click(resetOf('running'));
    expect(selectOf('running', 'Mode').value).toBe('');
    expect(selectOf('running', 'Status').value).toBe('');
    expect(resetOf('running').disabled).toBe(true);
  });

  it('running: has no "Finished since" and the history pane\'s Status options differ', async () => {
    mountJobs();
    await ready('running');
    await ready('history');
    expect(within(pane('running')).queryByLabelText('Finished since')).toBeNull();
    expect(within(selectOf('history', 'Status')).getAllByRole('option').map((o) => o.textContent))
      .toEqual(['All', 'succeeded', 'failed', 'cancelled']);
  });

  it('queued: Task, Mode and Coverage reset, and there is no Status or Finished since to reset', async () => {
    const { last } = mountJobs();
    await ready('running');
    await openQueue();
    expect(within(pane('queued')).queryByRole('combobox', { name: 'Status' })).toBeNull();
    expect(within(pane('queued')).queryByLabelText('Finished since')).toBeNull();

    fireEvent.change(taskOf('queued'), { target: { value: 'analyse' } });
    fireEvent.change(selectOf('queued', 'Coverage'), { target: { value: 'true' } });
    await waitFor(() => expect(last('queued').get('coverage')).toBe('true'));
    expect(resetOf('queued').disabled).toBe(false);

    fireEvent.click(resetOf('queued'));
    expect(taskOf('queued').value).toBe('');
    expect(selectOf('queued', 'Coverage').value).toBe('');
    expect(resetOf('queued').disabled).toBe(true);
  });

  it('resetting one pane leaves the other panes\' filters alone', async () => {
    mountJobs();
    await ready('running');
    await ready('history');
    fireEvent.change(taskOf('running'), { target: { value: 'a' } });
    fireEvent.change(taskOf('history'), { target: { value: 'b' } });
    fireEvent.click(resetOf('running'));
    expect(taskOf('running').value).toBe('');
    expect(taskOf('history').value).toBe('b');
    expect(resetOf('history').disabled).toBe(false);
  });

  it('returns to page 1 from a later page, and keeps the sort the user chose', async () => {
    const { last } = mountJobs();
    await ready('history');
    fireEvent.click(buttonOf('history', 'Duration')); // sort: duration, descending
    await waitFor(() => expect(last('history').get('sort')).toBe('duration'));
    fireEvent.change(taskOf('history'), { target: { value: 'scan' } });
    await waitFor(() => expect(last('history').get('task')).toBe('scan'));
    fireEvent.click(within(pane('history')).getByRole('button', { name: 'next' }));
    await waitFor(() => expect(last('history').get('page')).toBe('2'));
    expect(activePage('history')).toBe('2');

    fireEvent.click(resetOf('history'));

    await waitFor(() => expect(activePage('history')).toBe('1'));
    await waitFor(() => expect(last('history').get('page')).toBe('1'));
    expect(last('history').has('task')).toBe(false);
    // A sort is not a filter.
    expect(last('history').get('sort')).toBe('duration');
    expect(headerOf('history', 'Duration').getAttribute('aria-sort')).toBe('descending');
  });
});
