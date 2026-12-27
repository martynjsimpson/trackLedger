/**
 * Shared harness for tests that mount the real application (jsdom only).
 *
 * It supplies what jsdom lacks and Mantine needs, a routed `fetch` fake that
 * also answers the player's `Range: bytes=0-0` probe, and a provider stack
 * matching main.tsx (the same `theme` module, ADR-0028, so a theme override
 * is exercised here exactly as it ships). Pages are real; only what a test names is replaced.
 */
import { MantineProvider } from '@mantine/core';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render } from '@testing-library/react';
import type { ReactElement } from 'react';
import { afterEach, beforeAll, vi } from 'vitest';

import type { PlaybackItem } from '../../src/playback/playbackState';
import { theme } from '../../src/theme';

/** Browser APIs Mantine reads and jsdom does not implement. */
export function installDomPolyfills(): void {
  beforeAll(() => {
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      writable: true,
      value: (query: string) => ({
        matches: false, media: query, onchange: null,
        addEventListener: () => undefined, removeEventListener: () => undefined,
        addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
      }),
    });
    class ResizeObserverStub {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    vi.stubGlobal('ResizeObserver', ResizeObserverStub);
    window.HTMLElement.prototype.scrollIntoView = () => undefined;
  });
  afterEach(() => cleanup());
}

export interface RecordedRequest {
  url: string;
  method: string;
  range: string | null;
  /** The request body as sent, for tests that assert what a POST carried. */
  body: string | null;
}

export type RouteHandler = (request: RecordedRequest) => Response | Promise<Response>;

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
}

export function refusal(status: number, reason: string): Response {
  return json({ code: 'refused', message: reason, details: { reason } }, status);
}

/**
 * Routes by path prefix, longest first, with the query ignored. Anything
 * unrouted answers 404 and is recorded, so a test cannot pass on a request it
 * never meant to make unnoticed: assert on `requests` where it matters.
 */
export function mockFetch(routes: Record<string, RouteHandler>) {
  const requests: RecordedRequest[] = [];
  const ordered = Object.entries(routes).sort((a, b) => b[0].length - a[0].length);
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    const headers = new Headers(init?.headers);
    const request: RecordedRequest = {
      url, method: (init?.method ?? 'GET').toUpperCase(), range: headers.get('range'),
      body: typeof init?.body === 'string' ? init.body : null,
    };
    requests.push(request);
    const path = url.split('?')[0] ?? url;
    const match = ordered.find(([prefix]) => path.startsWith(prefix));
    return Promise.resolve(match ? match[1](request) : json({ message: 'unrouted' }, 404));
  });
  return { requests, spy, probes: () => requests.filter((r) => r.range === 'bytes=0-0') };
}

export function queryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchOnWindowFocus: false }, mutations: { retry: false } } });
}

export function renderWithProviders(ui: ReactElement, client: QueryClient = queryClient()) {
  const result = render(
    <MantineProvider theme={theme} forceColorScheme="dark">
      <QueryClientProvider client={client}>{ui}</QueryClientProvider>
    </MantineProvider>,
  );
  return { client, ...result };
}

export function playbackItem(fileId: string, overrides: Partial<PlaybackItem> = {}): PlaybackItem {
  return {
    fileId, path: `/music/${fileId}.flac`, title: `Title ${fileId}`, artist: 'An Artist', album: null,
    container: 'flac', audioCodec: 'flac', codec: 'flac', lossless: true, bitrateBps: null,
    bitrateMode: null, bitDepth: 16, sampleRateHz: 44100, durationSeconds: 200, ...overrides,
  };
}

export const SESSION = { authenticated: true, username: 'owner' };
export const API = '/api/v1';

export function catalogueFile(id: string, overrides: Record<string, unknown> = {}) {
  return {
    id, path: `/music/${id}.flac`, state: 'present', artist: 'An Artist', title: `Title ${id}`, album: 'An Album',
    genre: null, year: null, track_number: null, bpm: null, musical_key: null, has_tags: true, size_bytes: 1000,
    duration_seconds: 200, bitrate_bps: null, bitrate_mode: null, bitrate_source: null, sample_rate_hz: 44100,
    channels: 2, kind: 'audio_supported', container: 'flac', audio_codec: 'flac', codec: 'flac', lossless: true,
    bit_depth: 16, parse_status: 'ok', parse_error: null, sha256: null, ...overrides,
  };
}

export function fileDetail(id: string) {
  return {
    ...catalogueFile(id), normalised_path: `/music/${id}.flac`, first_seen_at: '2026-01-01T00:00:00Z',
    raw_frames: [], tag_versions: [], artwork: [], revisions: [],
  };
}

export function groupRow(key: string) {
  return {
    group_key: key, relation: 'bytes', relation_version: '1', comparison_domain: 'bytes',
    meaning: { label: `Identical ${key}` }, member_count: 2, total_bytes: 2000, first_seen_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z', recommendation: null, decided_members: 0, stale_decisions: 0, needs_review: true,
  };
}

export function fileProjection(id: string) {
  return {
    file_id: id, path: `/music/${id}.flac`,
    state: {
      observed: 'present', approved: 'present', all_proposed: 'present',
      approved_action_id: null, proposed_action_id: null,
    },
    fields: [], not_applied: [], waiting: [],
  };
}

/** The routes every mounted-app test needs; a test overrides what it cares about. */
export function appRoutes(overrides: Record<string, RouteHandler> = {}): Record<string, RouteHandler> {
  return {
    [`${API}/auth/session`]: () => json(SESSION),
    [`${API}/auth/logout`]: () => json({ authenticated: false }),
    [`${API}/catalogue/files`]: (r) => {
      if (r.url.split('?')[0]?.endsWith('/audio')) return new Response(new Uint8Array(1), { status: 206 });
      if (r.url.endsWith('/projection')) return json(fileProjection('f1'));
      if (r.url.split('?')[0] !== `${API}/catalogue/files`) return json(fileDetail('f1'));
      const page = Number(new URL(r.url, 'http://x').searchParams.get('page') ?? '1');
      return json({ total: 150, page, page_size: 50, pages: 3, files: [catalogueFile('f1'), catalogueFile('f2')] });
    },
    [`${API}/duplicates/groups`]: () =>
      json({ total: 2, page: 1, page_size: 50, pages: 1, groups: [groupRow('bytes:one'), groupRow('bytes:two')] }),
    [`${API}/duplicates/group`]: () => json({ message: 'not needed' }, 404),
    [`${API}/jobs`]: () => json({ jobs: [] }),
    [`${API}/catalogue/scans`]: () => json({ scans: [] }),
    ...overrides,
  };
}
