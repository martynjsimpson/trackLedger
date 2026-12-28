/**
 * Helpers for tests that mount a real page inside the real playback provider.
 * jsdom only. Pages are real; the network is the routed fetch fake.
 */
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { ReactElement } from 'react';
import { expect } from 'vitest';
import { PlaybackProvider } from '../../src/playback/PlaybackProvider';
import {
  API, catalogueFile, fileProjection, json, mockFetch, renderWithProviders, type RecordedRequest, type RouteHandler,
} from './app';

/** A catalogue file the player can play (the shared fixture omits `playable`). */
export function playableFile(id: string, overrides: Record<string, unknown> = {}) {
  return catalogueFile(id, { playable: true, revision_id: `${id}-rev`, ...overrides });
}

export function renderPage(ui: ReactElement) {
  return renderWithProviders(<PlaybackProvider>{ui}</PlaybackProvider>);
}

export interface CatalogueNet {
  requests: RecordedRequest[];
  /** Every GET of the file list, as parsed query parameters, oldest first. */
  listings: () => URLSearchParams[];
  last: () => URLSearchParams;
  selections: () => RecordedRequest[];
}

/**
 * Routes the catalogue endpoints. `files` is what each listing returns; `pages`
 * is how many pages the server claims, so pagination can be exercised.
 */
export function mockCatalogue(
  files: ReturnType<typeof playableFile>[],
  { pages = 3, extra = {} }: { pages?: number; extra?: Record<string, RouteHandler> } = {},
): CatalogueNet {
  const net = mockFetch({
    [`${API}/catalogue/files`]: (r) => {
      if (r.url.endsWith('/projection')) return json(fileProjection('f1'));
      const page = Number(new URL(r.url, 'http://x').searchParams.get('page') ?? '1');
      return json({ total: pages * 50, page, page_size: 50, pages, files });
    },
    [`${API}/catalogue/selection`]: () => json({ count: 123, truncated: false, file_ids: ['a', 'b'] }),
    [`${API}/catalogue/browse`]: () => json({ total: 0, page: 1, page_size: 50, pages: 1, groups: [] }),
    ...extra,
  });
  const listings = () =>
    net.requests
      .filter((r) => r.url.split('?')[0] === `${API}/catalogue/files`)
      .map((r) => new URL(r.url, 'http://x').searchParams);
  return {
    requests: net.requests,
    listings,
    last: () => {
      const all = listings();
      const last = all[all.length - 1];
      if (!last) throw new Error('no catalogue listing was requested');
      return last;
    },
    selections: () => net.requests.filter((r) => r.url.endsWith('/catalogue/selection')),
  };
}

/**
 * Runs `action`, then waits until the catalogue has asked for the new rows and
 * shown them. A changed sort, filter or page is a new query and the page
 * swaps its table for a loader until the answer arrives, so reading the table
 * straight after an action races the swap and can read the stale one.
 * Do not use for an action that lands on an already cached query.
 */
export async function settled(net: CatalogueNet, action: () => unknown) {
  const before = net.listings().length;
  await action();
  await waitFor(() => expect(net.listings().length).toBeGreaterThan(before));
  await waitFor(() => {
    expect(screen.queryByLabelText('Loading')).toBeNull();
    expect(screen.queryByRole('table')).not.toBeNull();
  });
}

/** Opens a Mantine Select by its label and picks an option by its visible name. */
export async function choose(label: string, option: string) {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  // The dropdown is mid-transition (display: none) for a moment under jsdom,
  // so its options are queried hidden-inclusive, scoped to this select's list.
  const list = await screen.findByRole('listbox', { name: label, hidden: true });
  fireEvent.click(within(list).getByRole('option', { name: option, hidden: true }));
}

/** Waits until the latest listing satisfies a check on its query string. */
export async function listingWhere(net: CatalogueNet, check: (p: URLSearchParams) => boolean) {
  await waitFor(() => expect(check(net.last())).toBe(true));
}

export const columnHeaders = () =>
  screen.getAllByRole('columnheader').map((h) => (h.textContent ?? '').replace(/[↑↓]/g, '').trim());

export { within };
