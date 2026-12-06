// @vitest-environment jsdom
//
// WORK-032 on the catalogue: clicking a column header sorts on the server,
// and the headers, the "Sort by" dropdown and the direction button all go
// through one rule. Everything is asserted on what the user can see (roles,
// names, aria-sort, displayed values) and on the request the server receives.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { CataloguePage } from '../../src/pages/CataloguePage';
import { installDomPolyfills } from '../support/app';
import { choose, listingWhere, mockCatalogue, playableFile, renderPage, settled, type CatalogueNet } from '../support/catalogue';
import { withMediaFake } from '../support/media';

installDomPolyfills();
withMediaFake();
beforeEach(() => localStorage.clear());

// A new sort is a new query, and the page shows a loader until it answers, so
// the table is gone for a moment after every sort. Wait for it before reading.
const header = (name: string) => screen.getByRole('columnheader', { name });
const sortButton = (name: string) => screen.getByRole('button', { name });
const sortOf = (name: string) => header(name).getAttribute('aria-sort');
let net: CatalogueNet;
const clickHeader = (name: string) => settled(net, () => fireEvent.click(sortButton(name)));
const toPage = (label: string) => settled(net, () => fireEvent.click(screen.getByRole('button', { name: label })));
const rowTitles = () =>
  within(screen.getAllByRole('rowgroup')[1] as HTMLElement)
    .getAllByRole('row')
    .map((row) => row.textContent ?? '');

async function mount(files = [playableFile('f1'), playableFile('f2')]) {
  net = mockCatalogue(files);
  renderPage(<CataloguePage />);
  await screen.findByText('Title f1');
  return net;
}

describe('catalogue header sorting (WORK-032)', () => {
  it('starts on path, which has no header, so no header carries aria-sort', async () => {
    await mount();
    expect(net.last().get('sort')).toBe('path');
    expect(net.last().get('direction')).toBe('asc');
    for (const th of screen.getAllByRole('columnheader')) expect(th.hasAttribute('aria-sort')).toBe(false);
  });

  it('sorts descending on the first click and reverses on the repeat click, in the server query', async () => {
    await mount();
    await clickHeader('Artist');
    await listingWhere(net, (p) => p.get('sort') === 'artist' && p.get('direction') === 'desc');
    expect(sortOf('Artist')).toBe('descending');

    await clickHeader('Artist');
    await listingWhere(net, (p) => p.get('sort') === 'artist' && p.get('direction') === 'asc');
    expect(sortOf('Artist')).toBe('ascending');
  });

  it('keeps the accessible name of a header the same in every sort state (the glyph is hidden)', async () => {
    await mount();
    await clickHeader('Artist');
    expect(header('Artist').querySelector('[aria-hidden="true"]')?.textContent).toMatch(/[↓↑]/);
    await clickHeader('Artist');
    expect(header('Artist').querySelector('[aria-hidden="true"]')?.textContent).toMatch(/[↓↑]/);
  });

  it('puts aria-sort on only the active header and starts a newly chosen column descending', async () => {
    await mount();
    await clickHeader('Artist');
    await clickHeader('Artist'); // now ascending
    await clickHeader('Title');
    await listingWhere(net, (p) => p.get('sort') === 'title' && p.get('direction') === 'desc');
    expect(sortOf('Title')).toBe('descending');
    expect(header('Artist').hasAttribute('aria-sort')).toBe(false);
  });

  it.each([
    ['Time', 'duration'],
    ['Rate', 'bitrate'],
    ['Size', 'size'],
    ['Album', 'album'],
  ])('sorts the %s header by the server key %s, not the field name', async (label, key) => {
    await mount();
    await clickHeader(label);
    await listingWhere(net, (p) => p.get('sort') === key && p.get('direction') === 'desc');
    expect(sortOf(label)).toBe('descending');
  });

  it('resets to page 1 when a header is clicked from a later page', async () => {
    await mount();
    await toPage('2');
    await listingWhere(net, (p) => p.get('page') === '2');
    await clickHeader('Artist');
    await listingWhere(net, (p) => p.get('sort') === 'artist');
    expect(net.last().get('page')).toBe('1');
  });

  it.each(['Format', 'State', 'Playback'])(
    'offers no sort on %s: a header with no button and no aria-sort',
    async (label) => {
      await mount();
      expect(screen.queryByRole('button', { name: label })).toBeNull();
      expect(header(label).hasAttribute('aria-sort')).toBe(false);
      const before = net.listings().length;
      fireEvent.click(header(label));
      expect(net.listings().length).toBe(before);
    },
  );
});

describe('the dropdown, the direction button and the headers agree (WORK-032)', () => {
  it('a header click updates the dropdown and the direction button', async () => {
    await mount();
    await clickHeader('Artist');
    expect(screen.getByRole('combobox', { name: 'Sort by' })).toHaveProperty('value', 'Artist');
    // The accessible name is the action, the inverse of the state shown.
    const direction = screen.getByRole('button', { name: 'Sort ascending' });
    expect(direction.textContent).toBe('Descending');

    await clickHeader('Artist');
    const flipped = screen.getByRole('button', { name: 'Sort descending' });
    expect(flipped.textContent).toBe('Ascending');
  });

  it('choosing from the dropdown marks the header, starts descending and resets to page 1', async () => {
    await mount();
    await toPage('3');
    await listingWhere(net, (p) => p.get('page') === '3');

    await settled(net, () => choose('Sort by', 'Album'));
    expect(net.last().get('direction')).toBe('desc');
    expect(net.last().get('page')).toBe('1');
    expect(sortOf('Album')).toBe('descending');
    expect(screen.getByRole('button', { name: 'Sort ascending' }).textContent).toBe('Descending');
  });

  it('the dropdown offers a sort for a column the user has not got a header for', async () => {
    await mount();
    await settled(net, () => choose('Sort by', 'First seen'));
    expect(net.last().get('sort')).toBe('added');
    for (const th of screen.getAllByRole('columnheader')) expect(th.hasAttribute('aria-sort')).toBe(false);
  });

  it('the direction button flips the active header and resets to page 1', async () => {
    await mount();
    await clickHeader('Artist');
    await toPage('2');
    await listingWhere(net, (p) => p.get('page') === '2');

    await settled(net, () => fireEvent.click(screen.getByRole('button', { name: 'Sort ascending' })));
    expect(net.last().get('page')).toBe('1');
    expect(net.last().get('sort')).toBe('artist');
    expect(sortOf('Artist')).toBe('ascending');
    expect(screen.getByRole('button', { name: 'Sort descending' }).textContent).toBe('Ascending');
  });
});

describe('sorting is the server\'s job (WORK-032)', () => {
  it('leaves rows in the order the server returned, whatever the sort', async () => {
    net = mockCatalogue([
      playableFile('f1', { artist: 'Zed' }),
      playableFile('f2', { artist: 'Abe' }),
    ]);
    renderPage(<CataloguePage />);
    await screen.findByText('Title f1');
    const before = rowTitles();
    await clickHeader('Artist'); // would put Abe first if the client sorted
    await listingWhere(net, (p) => p.get('sort') === 'artist');
    await clickHeader('Artist');
    await listingWhere(net, (p) => p.get('direction') === 'asc');
    await waitFor(() => expect(sortOf('Artist')).toBe('ascending'));
    expect(rowTitles()).toEqual(before);
    expect(before[0]).toContain('Zed');
  });
});
