// @vitest-environment jsdom
//
// WORK-034: a catalogue row reads as its content before its actions, so the
// Playback column is last; in the two detail drawers the controls sit beside
// the text they belong to rather than on a line of their own.
//
// jsdom performs no layout, so this proves STRUCTURE (which cell, which parent
// container) and BEHAVIOUR (what activating a control does and does not do).
// It cannot prove the row height is unchanged or that nothing wraps at 390px:
// those rest on browser measurements taken separately.
//
// Controls are located by role and accessible name, and by the LAST cell of
// the row. Never by td:first-child or index 0, which is where they used to be
// and where an assertion written from habit would still (wrongly) look.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { CataloguePage } from '../../src/pages/CataloguePage';
import { DuplicatesPage } from '../../src/pages/DuplicatesPage';
import { API, fileDetail, fileProjection, groupRow, installDomPolyfills, json, mockFetch } from '../support/app';
import { mockCatalogue, playableFile, renderPage } from '../support/catalogue';
import { withMediaFake } from '../support/media';

installDomPolyfills();
const fake = withMediaFake();
beforeEach(() => localStorage.clear());

const bodyRows = () =>
  within(screen.getAllByRole('rowgroup')[1] as HTMLElement).getAllByRole<HTMLTableRowElement>('row');
const lastCell = (row: HTMLTableRowElement) => row.cells[row.cells.length - 1] as HTMLTableCellElement;
const buttonsIn = (el: HTMLElement) => within(el).queryAllByRole('button');

function mountCatalogue(files: ReturnType<typeof playableFile>[]) {
  const net = mockCatalogue(files, {
    pages: 1,
    extra: {
      [`${API}/catalogue/files/`]: (r) => r.url.endsWith('/projection')
        ? json(fileProjection('f1'))
        : json({ ...fileDetail('f1'), playable: true, revision_id: 'f1-rev' }),
    },
  });
  renderPage(<CataloguePage />);
  return net;
}

describe('the Playback column is last (WORK-034)', () => {
  it('is the ninth and last header, after the eight columns it used to precede', async () => {
    mountCatalogue([playableFile('f1')]);
    await screen.findByText('Title f1');
    const names = screen.getAllByRole('columnheader').map((h) => (h.textContent ?? '').replace(/[↑↓]/g, '').trim());
    expect(names).toEqual(['Artist', 'Title', 'Album', 'Format', 'Time', 'Rate', 'Size', 'State', 'Playback']);
  });

  it('puts Play and Add to queue in the last cell of the row, and none in the first', async () => {
    mountCatalogue([playableFile('f1')]);
    await screen.findByText('Title f1');
    const row = bodyRows()[0] as HTMLTableRowElement;
    expect(row.cells).toHaveLength(9);
    expect(buttonsIn(row.cells[0] as HTMLElement)).toHaveLength(0);
    expect(buttonsIn(lastCell(row)).map((b) => b.getAttribute('aria-label'))).toEqual(['Play Title f1', 'Add Title f1 to queue']);
    // The row's content now comes first.
    expect(row.cells[0]?.textContent).toBe('An Artist');
    expect(row.cells[1]?.textContent).toBe('Title f1');
  });

  it('names the controls by title, falling back to the filename when there is no title', async () => {
    mountCatalogue([playableFile('f1'), playableFile('f2', { title: null, path: '/music/Albums/untitled.flac' })]);
    await screen.findByText('Title f1');
    const rows = bodyRows();
    expect(buttonsIn(lastCell(rows[0] as HTMLTableRowElement)).map((b) => b.getAttribute('aria-label')))
      .toEqual(['Play Title f1', 'Add Title f1 to queue']);
    expect(buttonsIn(lastCell(rows[1] as HTMLTableRowElement)).map((b) => b.getAttribute('aria-label')))
      .toEqual(['Play untitled.flac', 'Add untitled.flac to queue']);
  });

  it('gives a row that cannot be played no buttons and an empty last cell', async () => {
    mountCatalogue([playableFile('f1'), playableFile('gone', { playable: false })]);
    await screen.findByText('Title f1');
    const unplayable = bodyRows()[1] as HTMLTableRowElement;
    expect(unplayable.cells).toHaveLength(9);
    expect(buttonsIn(lastCell(unplayable))).toHaveLength(0);
    expect(lastCell(unplayable).textContent).toBe('');
    expect(lastCell(unplayable).childElementCount).toBe(0);
    // And the playable row beside it is unaffected.
    expect(buttonsIn(lastCell(bodyRows()[0] as HTMLTableRowElement))).toHaveLength(2);
  });
});

describe('activating a control does nothing else (WORK-034)', () => {
  it('does not open the detail drawer, by click, Enter or Space, though the rest of the row does', async () => {
    mountCatalogue([playableFile('f1')]);
    await screen.findByText('Title f1');
    const row = bodyRows()[0] as HTMLTableRowElement;
    const play = within(lastCell(row)).getByRole('button', { name: 'Play Title f1' });
    const add = within(lastCell(row)).getByRole('button', { name: 'Add Title f1 to queue' });

    fireEvent.click(add);
    fireEvent.keyDown(add, { key: 'Enter' });
    fireEvent.keyDown(add, { key: ' ' });
    fireEvent.keyDown(play, { key: 'Enter' });
    fireEvent.keyDown(play, { key: ' ' });
    fireEvent.click(play);
    expect(screen.queryByRole('dialog')).toBeNull();

    // Control experiment: a click anywhere else on the same row DOES open the
    // drawer, so the absence above is the controls' doing and not a row that
    // could never open.
    fireEvent.click(row.cells[1] as HTMLElement);
    expect(await screen.findByRole('dialog')).toBeTruthy();
  });

  it('leaves the whole row unselected and unchanged: no navigation, and a queue add does not start playback', async () => {
    mountCatalogue([playableFile('f1')]);
    await screen.findByText('Title f1');
    const before = location.href;
    const add = screen.getByRole('button', { name: 'Add Title f1 to queue' });
    fireEvent.click(add);
    expect(location.href).toBe(before);
    expect(screen.queryByRole('region', { name: 'Player' })).toBeNull();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0);
  });
});

describe('two rows for the same recording are independent (WORK-034)', () => {
  it('lights up only the physical copy that was played, as the value of aria-current', async () => {
    // Same recording (title, artist), two different files.
    mountCatalogue([
      playableFile('one', { title: 'Twin', artist: 'Same Artist' }),
      playableFile('two', { title: 'Twin', artist: 'Same Artist' }),
    ]);
    await screen.findAllByText('Twin');
    const plays = () => screen.getAllByRole('button', { name: /^(Play|Pause) Twin$/ });
    // aria-current renders as "true" or "false", so it is on BOTH rows:
    // assert the value, never its presence.
    expect(plays().map((b) => b.getAttribute('aria-current'))).toEqual(['false', 'false']);

    fireEvent.click(plays()[1] as HTMLElement);
    await waitFor(() => expect(plays().map((b) => b.getAttribute('aria-current'))).toEqual(['false', 'true']));
    expect(fake.audio().element.src).toContain('/two/audio');

    fireEvent.click(plays()[0] as HTMLElement);
    await waitFor(() => expect(plays().map((b) => b.getAttribute('aria-current'))).toEqual(['true', 'false']));
    expect(fake.audio().element.src).toContain('/one/audio');
  });
});

describe('the drawers keep the controls beside the text they belong to (WORK-034)', () => {
  it('file detail: the controls and the title share one container, and the path is not in it', async () => {
    mountCatalogue([playableFile('f1')]);
    await screen.findByText('Title f1');
    fireEvent.click(bodyRows()[0]?.cells[1] as HTMLElement);
    const dialog = await screen.findByRole('dialog');
    const play = await within(dialog).findByRole('button', { name: 'Play Title f1' });
    const title = within(dialog).getByRole('heading', { name: 'Title f1' });
    // Structure only: the title and the Play control have the same parent
    // container, i.e. one line, rather than the controls on a line of their own.
    const container = title.parentElement as HTMLElement;
    expect(container.contains(play)).toBe(true);
    expect(play.closest('[class*="Group-root"]')?.parentElement).toBe(container);
    // The path sits below, outside that container.
    expect(container.contains(within(dialog).getByText('/music/f1.flac'))).toBe(false);
  });

  it('group review: each member\'s controls share a container with its path, and playing changes no choice', async () => {
    const member = (id: string, disposition: string | null) => ({
      playable: true, file_id: id, revision_id: `${id}-rev`, path: `Music/${id}/song-${id}.flac`, size_bytes: 1000,
      sha256: id, parse_status: 'ok', valid: true, container: 'flac', audio_codec: 'flac', lossless: true,
      bit_depth: 16, bitrate_bps: null, bitrate_source: null, sample_rate_hz: 44100, channels: 2,
      duration_seconds: 200, tags: { title: `Song ${id}` }, artwork: [], evidence: [], disposition, decision_is_stale: false,
    });
    const net = mockFetch({
      [`${API}/duplicates/summary`]: () => json({
        groups: { total: 1, by_relation: {}, reviewed: 0, awaiting_review: 1 },
        candidate_pairs: { total: 0, by_classification: {} },
        files: { in_equality_groups: 0, with_any_evidence: 0, redundant_copies_in_equality_groups: 0 },
        recommendations: {}, decisions: { dispositions: {}, pair_verdicts: {} },
        meanings: { relations: {}, classifications: {} },
      }),
      [`${API}/analysis/status`]: () => json({
        library_id: 'lib', eligible_files: 0, capabilities: { programs: [], capabilities: {} }, mechanisms: [],
        last_analysis: null, last_scan: null, analysis_is_stale: false, current_operation: null,
      }),
      [`${API}/jobs`]: () => json({ jobs: [] }),
      [`${API}/duplicates/groups`]: () => json({ total: 1, page: 1, page_size: 25, pages: 1, groups: [groupRow('bytes:g')] }),
      [`${API}/duplicates/group`]: () => json({
        group_key: 'bytes:g', relation: 'bytes', meaning: { label: 'Identical files' }, member_count: 2,
        members: [member('a', 'keeper'), member('b', 'unwanted')], recommendation: null, stale_decisions: [],
        inheritance: [], decision_history: [], declined: [],
      }),
    });
    renderPage(<DuplicatesPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Review' }));
    const dialog = await screen.findByRole('dialog');
    const play = await within(dialog).findByRole('button', { name: 'Play Song a' });
    const path = within(play.closest('tr') as HTMLElement).getByText('Music/a/song-a.flac');
    const line = path.parentElement as HTMLElement;
    expect(line.contains(play)).toBe(true);

    const choices = () =>
      within(dialog).getAllByRole('radio').map((r) => `${(r as HTMLInputElement).value}:${String((r as HTMLInputElement).checked)}`);
    const before = choices();
    fireEvent.click(play);
    fireEvent.keyDown(play, { key: 'Enter' });
    fireEvent.click(within(dialog).getAllByRole('button', { name: /^Add .* to queue$/ })[0] as HTMLElement);
    expect(choices()).toEqual(before);
    expect(net.requests.some((r) => r.method === 'POST')).toBe(false);
  });
});
