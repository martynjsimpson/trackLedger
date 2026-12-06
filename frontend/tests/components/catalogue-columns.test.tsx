// @vitest-environment jsdom
//
// WORK-023 in a DOM: the picker, the persisted configuration surviving a
// reload, and the properties that matter most. Hiding a column must never
// narrow a query, and reconfiguring columns must never disturb a selection.
import { MantineProvider } from '@mantine/core';
import { act, fireEvent, renderHook, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CataloguePage } from '../../src/pages/CataloguePage';
import { DEFAULT_CATALOGUE_COLUMNS, CATALOGUE_COLUMNS_PREFERENCE, useCatalogueColumns } from '../../src/preferences';
import { installDomPolyfills } from '../support/app';
import {
  choose, columnHeaders, mockCatalogue, playableFile, renderPage, settled, type CatalogueNet,
} from '../support/catalogue';
import { withMediaFake } from '../support/media';

installDomPolyfills();
withMediaFake();

const KEY = CATALOGUE_COLUMNS_PREFERENCE.key;
const DEFAULT_HEADERS = ['Artist', 'Title', 'Album', 'Format', 'Time', 'Rate', 'Size', 'State', 'Playback'];
beforeEach(() => {
  localStorage.clear();
  // Mantine's focus trap warns when it cannot find a focusable element, because
  // jsdom reports every element as not visible. It says nothing about the
  // picker; silence that one message and let every other warning through.
  const warn = console.warn.bind(console);
  vi.spyOn(console, 'warn').mockImplementation((...args: unknown[]) => {
    if (!String(args[0]).includes('use-focus-trap')) warn(...args);
  });
});

const seed = (value: unknown, v = 1) => localStorage.setItem(KEY, JSON.stringify({ v, value }));
const storedColumns = () => (JSON.parse(localStorage.getItem(KEY) ?? 'null') as { value: string[] } | null)?.value;

let net: CatalogueNet;
async function mount(files = [playableFile('f1'), playableFile('f2')]) {
  net = mockCatalogue(files);
  const view = renderPage(<CataloguePage />);
  await screen.findByText('Title f1');
  return view;
}
async function openPicker() {
  fireEvent.click(screen.getByRole('button', { name: 'Columns' }));
  return screen.findByRole('list', { name: 'Shown columns', hidden: true });
}
const shownLabels = () =>
  within(screen.getByRole('list', { name: 'Shown columns', hidden: true })).getAllByRole('listitem', { hidden: true }).map((li) => li.querySelector('p')?.textContent);

describe('the default configuration (WORK-023)', () => {
  it('shows today\'s nine columns in today\'s order when nothing is stored', async () => {
    await mount();
    expect(columnHeaders()).toEqual(DEFAULT_HEADERS);
  });

  it.each([
    ['corrupt JSON', '{bad'],
    ['the wrong version', JSON.stringify({ v: 9, value: ['title'] })],
    ['an empty list', JSON.stringify({ v: 1, value: [] })],
  ])('falls back to the default, quietly, for %s', async (_name, raw) => {
    localStorage.setItem(KEY, raw);
    await mount();
    expect(columnHeaders()).toEqual(DEFAULT_HEADERS);
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('the picker (WORK-023)', () => {
  it('is closed until "Columns" is pressed, then lists what is shown and what can be added, by group', async () => {
    await mount();
    expect(screen.queryByRole('list', { name: 'Shown columns', hidden: true })).toBeNull();
    await openPicker();
    expect(shownLabels()).toEqual(DEFAULT_HEADERS);
    const available = await screen.findAllByRole('list', { name: /^Available: /, hidden: true });
    expect(available.map((l) => l.getAttribute('aria-label'))).toEqual([
      'Available: Metadata', 'Available: Format', 'Available: Audio, measured from the file', 'Available: Identity',
    ]);
    expect(screen.getByRole('button', { name: 'Add Genre', hidden: true })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Add Artist', hidden: true })).toBeNull(); // already shown
  });

  it('adds a column, which appears as a header and as the last shown column', async () => {
    await mount();
    await openPicker();
    fireEvent.click(screen.getByRole('button', { name: 'Add Year', hidden: true }));
    await waitFor(() => expect(columnHeaders().at(-1)).toBe('Year'));
    expect(shownLabels().at(-1)).toBe('Year');
    expect(screen.queryByRole('button', { name: 'Add Year', hidden: true })).toBeNull();
  });

  it('removes a column, and offers it again for adding', async () => {
    await mount();
    await openPicker();
    fireEvent.click(screen.getByRole('button', { name: 'Remove Album', hidden: true }));
    await waitFor(() => expect(columnHeaders()).not.toContain('Album'));
    expect(screen.getByRole('button', { name: 'Add Album', hidden: true })).toBeTruthy();
    expect(screen.queryByRole('columnheader', { name: 'Album' })).toBeNull();
  });

  it('moves a column up and down, and disables a move off either end', async () => {
    await mount();
    await openPicker();
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Move Artist up', hidden: true }).disabled).toBe(true);
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Move Playback down', hidden: true }).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Move Title up', hidden: true }));
    await waitFor(() => expect(columnHeaders().slice(0, 3)).toEqual(['Title', 'Artist', 'Album']));
    fireEvent.click(screen.getByRole('button', { name: 'Move Title down', hidden: true }));
    await waitFor(() => expect(columnHeaders().slice(0, 3)).toEqual(['Artist', 'Title', 'Album']));
  });

  it('will not remove the last column the row is identified by, however many others are removed', async () => {
    await mount();
    await openPicker();
    for (const label of DEFAULT_HEADERS.filter((h) => h !== 'Title')) {
      fireEvent.click(screen.getByRole('button', { name: `Remove ${label}`, hidden: true }));
    }
    await waitFor(() => expect(columnHeaders()).toEqual(['Title']));
    const remove = screen.getByRole<HTMLButtonElement>('button', { name: 'Remove Title', hidden: true });
    expect(remove.disabled).toBe(true);
    fireEvent.click(remove);
    expect(columnHeaders()).toEqual(['Title']);
    expect(shownLabels()).toEqual(['Title']);
  });

  it('restores the defaults, and is disabled while they are already in force', async () => {
    await mount();
    await openPicker();
    const restore = () => screen.getByRole<HTMLButtonElement>('button', { name: 'Restore default columns', hidden: true });
    expect(restore().disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Remove Album', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'Add Year', hidden: true }));
    expect(restore().disabled).toBe(false);
    fireEvent.click(restore());
    await waitFor(() => expect(columnHeaders()).toEqual(DEFAULT_HEADERS));
    expect(restore().disabled).toBe(true);
  });
});

describe('the configuration persists across a reload (WORK-023)', () => {
  it('survives unmounting and mounting the page again, in the table and in storage', async () => {
    const first = await mount();
    await openPicker();
    fireEvent.click(screen.getByRole('button', { name: 'Remove Album', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'Add Year', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'Move Year up', hidden: true }));
    await waitFor(() => expect(columnHeaders()).toContain('Year'));
    const chosen = columnHeaders();
    expect(storedColumns()).toEqual(['artist', 'title', 'container', 'duration_seconds', 'bitrate_bps', 'size_bytes', 'state', 'year', 'playback']);

    first.unmount();
    expect(document.querySelector('table')).toBeNull();
    await mount();

    expect(columnHeaders()).toEqual(chosen);
    expect(columnHeaders()).not.toContain('Album');
    expect(columnHeaders().indexOf('Year')).toBe(columnHeaders().indexOf('Playback') - 1);
  });

  it('shows a stored list on the very first render, with no flash of the default columns', async () => {
    seed(['title', 'sha256']);
    net = mockCatalogue([playableFile('f1', { sha256: 'b'.repeat(64) })]);
    renderPage(<CataloguePage />);
    await screen.findByText('Title f1');
    expect(columnHeaders()).toEqual(['Title', 'SHA-256']);
  });

  it('the hook: a value written with add() is still there after an unmount and a remount', () => {
    const wrapper = ({ children }: { children: ReactNode }) => <MantineProvider>{children}</MantineProvider>;
    const first = renderHook(() => useCatalogueColumns(), { wrapper });
    expect(first.result.current.isDefault).toBe(true);
    act(() => first.result.current.add('genre'));
    expect([...first.result.current.columns]).toEqual([...DEFAULT_CATALOGUE_COLUMNS, 'genre']);
    expect(first.result.current.isDefault).toBe(false);
    first.unmount();

    const second = renderHook(() => useCatalogueColumns(), { wrapper });
    expect([...second.result.current.columns]).toEqual([...DEFAULT_CATALOGUE_COLUMNS, 'genre']);
    second.unmount();
  });

  it('the hook: a cross-tab storage event that clears the key returns to the default', () => {
    const wrapper = ({ children }: { children: ReactNode }) => <MantineProvider>{children}</MantineProvider>;
    const hook = renderHook(() => useCatalogueColumns(), { wrapper });
    act(() => hook.result.current.add('genre'));
    expect(hook.result.current.columns).toContain('genre');

    // Another tab removed the key: newValue is null, which must reach the
    // deserialiser as "nothing stored" and land on the default, not throw.
    act(() => {
      localStorage.removeItem(KEY);
      window.dispatchEvent(new StorageEvent('storage', { key: KEY, newValue: null, storageArea: localStorage }));
    });
    expect(hook.result.current.columns).toBe(DEFAULT_CATALOGUE_COLUMNS);

    // And another tab choosing something else is picked up.
    act(() => {
      const next = JSON.stringify({ v: 1, value: ['title', 'year'] });
      localStorage.setItem(KEY, next);
      window.dispatchEvent(new StorageEvent('storage', { key: KEY, newValue: next, storageArea: localStorage }));
    });
    expect([...hook.result.current.columns]).toEqual(['title', 'year']);

    // A corrupt value from elsewhere is the default, not a crash.
    act(() => {
      window.dispatchEvent(new StorageEvent('storage', { key: KEY, newValue: '{bad', storageArea: localStorage }));
    });
    expect(hook.result.current.columns).toBe(DEFAULT_CATALOGUE_COLUMNS);
    hook.unmount();
  });
});

describe('hiding a column never narrows a query (WORK-023)', () => {
  it('can still sort by a column the user has removed, by the dropdown, and the request carries it', async () => {
    await mount();
    await openPicker();
    fireEvent.click(screen.getByRole('button', { name: 'Remove Artist', hidden: true }));
    await waitFor(() => expect(columnHeaders()).not.toContain('Artist'));

    await settled(net, () => choose('Sort by', 'Artist'));
    expect(net.last().get('sort')).toBe('artist');
    expect(net.last().get('direction')).toBe('desc');
    // No header to mark, and the dropdown and direction button still say so.
    expect(screen.getByRole('combobox', { name: 'Sort by' })).toHaveProperty('value', 'Artist');
    expect(screen.getByRole('button', { name: 'Sort ascending' }).textContent).toBe('Descending');
  });

  it('keeps an active sort when its column is then hidden, and the query is unchanged', async () => {
    await mount();
    await settled(net, () => fireEvent.click(screen.getByRole('button', { name: 'Artist' })));
    const issued = net.listings().length;
    await openPicker();
    fireEvent.click(screen.getByRole('button', { name: 'Remove Artist', hidden: true }));
    await waitFor(() => expect(columnHeaders()).not.toContain('Artist'));
    expect(screen.getByRole('combobox', { name: 'Sort by' })).toHaveProperty('value', 'Artist');
    expect(net.last().get('sort')).toBe('artist');
    expect(net.last().get('direction')).toBe('desc');
    // Presentation only: no request was made because of it.
    expect(net.listings().length).toBe(issued);
  });

  it('sorts by the server keys for Time and Rate even once both are removed and the sort is chosen from the dropdown', async () => {
    await mount();
    await openPicker();
    fireEvent.click(screen.getByRole('button', { name: 'Remove Time', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove Rate', hidden: true }));
    await waitFor(() => expect(columnHeaders()).not.toContain('Time'));
    await settled(net, () => choose('Sort by', 'Duration'));
    expect(net.last().get('sort')).toBe('duration');
    await settled(net, () => choose('Sort by', 'Bitrate'));
    expect(net.last().get('sort')).toBe('bitrate');
  });

  it('can still filter on the Format of a file whose Format column is hidden', async () => {
    await mount();
    await openPicker();
    fireEvent.click(screen.getByRole('button', { name: 'Remove Format', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove State', hidden: true }));
    await waitFor(() => expect(columnHeaders()).not.toContain('Format'));
    await settled(net, () => choose('Format', 'FLAC'));
    expect(net.last().get('format')).toBe('flac');
    expect(screen.getByRole('button', { name: 'Reset filters' })).toHaveProperty('disabled', false);
  });

  it('asks the server for the same rows whatever is shown: adding, removing and moving make no request', async () => {
    await mount();
    const issued = net.listings().length;
    await openPicker();
    fireEvent.click(screen.getByRole('button', { name: 'Add Genre', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove Size', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'Move Title up', hidden: true }));
    await waitFor(() => expect(columnHeaders()).toContain('Genre'));
    expect(net.listings().length).toBe(issued);
    expect(net.requests.every((r) => !/column/i.test(r.url))).toBe(true);
  });
});

describe('a cross-page selection survives a column reconfiguration (WORK-023)', () => {
  it('keeps its count, its scope and its frozen list through add, remove, move and restore', async () => {
    await mount();
    await settled(net, () => choose('Filter', 'Missing artist'));
    fireEvent.click(screen.getByRole('button', { name: 'Select all matching' }));
    const note = await screen.findByText(/123 files selected across all pages/);
    expect(net.selections()).toHaveLength(1);
    const body = JSON.parse(net.selections()[0]?.body ?? '{}') as Record<string, unknown>;
    expect(body).toMatchObject({ issue: 'missing_artist' });
    // The scope is the filter, and nothing about presentation travels with it.
    expect(JSON.stringify(body)).not.toMatch(/column|playback|title/i);

    await openPicker();
    fireEvent.click(screen.getByRole('button', { name: 'Remove Album', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'Add Year', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'Move Year up', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'Restore default columns', hidden: true }));
    await waitFor(() => expect(columnHeaders()).toEqual(DEFAULT_HEADERS));

    expect(screen.getByText(/123 files selected across all pages/)).toBe(note);
    expect(screen.getByRole('combobox', { name: 'Filter' })).toHaveProperty('value', 'Missing artist');
    expect(net.selections()).toHaveLength(1); // nothing re-froze it
  });
});

describe('a column whose value is not there says so, distinctly (WORK-023, CAT-04)', () => {
  it('renders not analysed, malformed, unavailable and a real value as four different cells', async () => {
    seed(['title', 'sample_rate_hz', 'genre']);
    net = mockCatalogue([
      playableFile('never', { title: 'Never scanned', parse_status: null, sample_rate_hz: null, genre: null }),
      playableFile('broken', { title: 'Broken file', parse_status: 'malformed', sample_rate_hz: null, genre: null }),
      playableFile('gap', { title: 'Gap file', parse_status: 'ok', sample_rate_hz: null, genre: null }),
      playableFile('fine', { title: 'Fine file', parse_status: 'ok', sample_rate_hz: 48000, genre: 'Dub' }),
    ]);
    renderPage(<CataloguePage />);
    await screen.findByText('Never scanned');
    const cells = (title: string) => {
      const row = screen.getByText(title).closest('tr') as HTMLTableRowElement;
      return [row.cells[1]?.textContent, row.cells[2]?.textContent];
    };
    expect(cells('Never scanned')).toEqual(['not analysed', 'not analysed']);
    expect(cells('Broken file')).toEqual(['malformed', 'malformed']);
    expect(cells('Gap file')).toEqual(['unavailable', '—']);
    expect(cells('Fine file')).toEqual(['48000 Hz', 'Dub']);
  });
});
