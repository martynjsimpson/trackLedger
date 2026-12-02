// @vitest-environment jsdom
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { App } from '../../src/App';
import {
  API, SESSION, appRoutes, fileDetail, installDomPolyfills, json, mockFetch, refusal, renderWithProviders,
} from '../support/app';
import { queueLog } from '../support/harnessOverview';
import { MEDIA_ERR_SRC_NOT_SUPPORTED, withMediaFake } from '../support/media';

vi.mock('../../src/pages/OverviewPage', () => import('../support/harnessOverview'));
// The queue has no operations until WORK-004, so the only way to have one to
// lose is to seed it. Everything else in the provider is the real thing.
vi.mock('../../src/playback/PlaybackProvider', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../src/playback/PlaybackProvider')>();
  const { playbackItem: make } = await import('../support/app');
  const { QueueProbe } = await import('../support/harnessOverview');
  return {
    ...actual,
    PlaybackProvider: ({ children }: { children: React.ReactNode }) => (
      <actual.PlaybackProvider initialState={{ current: null, queue: [make('q1'), make('q2')] }}>
        <QueueProbe />
        {children}
      </actual.PlaybackProvider>
    ),
  };
});

installDomPolyfills();
const fake = withMediaFake();

/** A session the test can end, and a gate that holds the answer so the moment
 * between "reset" and "unmounted" can be observed. */
function world(extra: Parameters<typeof appRoutes>[0] = {}) {
  const state = { authed: true, gate: null as Promise<void> | null, sessionCalls: 0 };
  const net = mockFetch(
    appRoutes({
      [`${API}/auth/session`]: async () => {
        state.sessionCalls += 1;
        if (state.gate) await state.gate;
        return json(state.authed ? SESSION : { authenticated: false });
      },
      [`${API}/auth/logout`]: () => {
        state.authed = false;
        return json({ authenticated: false });
      },
      ...extra,
    }),
  );
  return { state, ...net };
}

function hold(state: { gate: Promise<void> | null }): () => void {
  let release = () => undefined as void;
  state.gate = new Promise<void>((resolve) => (release = resolve));
  return () => {
    state.gate = null;
    release();
  };
}

async function mountPlaying(extra?: Parameters<typeof appRoutes>[0]) {
  const w = world(extra);
  const view = renderWithProviders(<App />);
  await screen.findByRole('button', { name: 'Start flac-a' });
  expect(screen.getByLabelText('Queue length').textContent).toBe('2');
  const { element, control } = fake.audio();
  fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
  act(() => {
    control.loadMetadata(200);
    control.canPlay();
    control.tick(37);
  });
  expect(element.paused).toBe(false);
  return { ...w, ...view, element, control };
}

function expectStopped(element: HTMLAudioElement) {
  expect(element.paused).toBe(true);
  expect(element.hasAttribute('src')).toBe(false);
}

/** The catalogue list, as opposed to one file's detail (which the bar's artwork reads). */
const isList = (url: string) => url.split('?')[0] === `${API}/catalogue/files`;

const loggedOut = () => screen.findByText('Self-hosted music library reconciliation');

beforeEach(() => {
  queueLog.length = 0;
});

describe('every route out of an authenticated session clears playback including the queue (criterion 8)', () => {
  it('signing out', async () => {
    const { state, element } = await mountPlaying();
    const release = hold(state);
    fireEvent.click(screen.getByText('Sign out'));
    // Playback stops the moment the owner asks, before the server has answered.
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Player' })).toBeNull());
    expectStopped(element);
    await waitFor(() => expect(queueLog.at(-1)).toBe(0));
    expect(queueLog).toContain(2);
    release();
    await loggedOut();
    expect(element.isConnected).toBe(false);
    expect(document.querySelector('audio')).toBeNull();
  });

  it('any API call answered 401', async () => {
    const { state, element } = await mountPlaying({
      [`${API}/catalogue/files`]: (r) => (isList(r.url) ? json({ message: 'expired' }, 401) : json(fileDetail('flac-a'))),
    });
    const release = hold(state);
    state.authed = false;
    fireEvent.click(screen.getByText('Catalogue', { selector: '[class*="NavLink-label"]' }));
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Player' })).toBeNull());
    expectStopped(element);
    await waitFor(() => expect(queueLog.at(-1)).toBe(0));
    expect(queueLog).toContain(2);
    release();
    await loggedOut();
    expect(document.querySelector('audio')).toBeNull();
  });

  it('a mutation answered 401', async () => {
    const { state, element } = await mountPlaying({
      [`${API}/auth/logout`]: () => json({ message: 'expired' }, 401),
    });
    const release = hold(state);
    state.authed = false;
    fireEvent.click(screen.getByText('Sign out'));
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Player' })).toBeNull());
    expectStopped(element);
    await waitFor(() => expect(queueLog.at(-1)).toBe(0));
    release();
    await loggedOut();
  });

  it('the media request itself being refused with 401', async () => {
    const { state, element, control, requests } = await mountPlaying({
      [`${API}/catalogue/files/flac-a/audio`]: () => json({ message: 'expired' }, 401),
    });
    const release = hold(state);
    state.authed = false;
    const before = state.sessionCalls;
    act(() => {
      control.fail(MEDIA_ERR_SRC_NOT_SUPPORTED);
    });
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Player' })).toBeNull());
    expectStopped(element);
    await waitFor(() => expect(queueLog.at(-1)).toBe(0));
    expect(queueLog).toContain(2);
    expect(requests.some((r) => r.range === 'bytes=0-0')).toBe(true);
    // The probe invalidated the session query rather than guessing.
    await waitFor(() => expect(state.sessionCalls).toBeGreaterThan(before));
    release();
    await loggedOut();
  });

  it('the session query resolving unauthenticated unmounts the provider and stops the audio', async () => {
    const { state, element, client } = await mountPlaying();
    state.authed = false;
    await act(async () => {
      await client.invalidateQueries({ queryKey: ['session'] });
    });
    await loggedOut();
    expect(element.isConnected).toBe(false);
    expectStopped(element);
    expect(document.querySelector('audio')).toBeNull();
  });
});

describe('a refusal that is not a dead session leaves the session alone', () => {
  // WORK-001 maps quarantined, excluded, path-escaped and symlink-refused
  // files to 403. Treating 403 as a dead session would sign the owner out the
  // moment they pressed play on a quarantined file. Do not "improve" the 401
  // check to catch 403 as well.
  it('403 on the media request names the refusal and does not sign out or clear the queue', async () => {
    const { state, control, element } = await mountPlaying({
      [`${API}/catalogue/files/flac-a/audio`]: () => refusal(403, 'file_quarantined'),
    });
    const before = state.sessionCalls;
    act(() => {
      control.fail(MEDIA_ERR_SRC_NOT_SUPPORTED);
    });
    fireEvent.click(await screen.findByRole("button", {name:"Queue (1)"}));
    await screen.findByText(/quarantined/); fireEvent.keyDown(document.body, {key:"Escape"});
    expect(screen.getByRole('region', { name: 'Player' })).toBeTruthy();
    expect(screen.getByLabelText('Queue length').textContent).toBe('1');
    expect(element.hasAttribute('src')).toBe(true);
    expect(state.sessionCalls).toBe(before);
    expect(queueLog).not.toContain(0);
    expect(screen.queryByText('Self-hosted music library reconciliation')).toBeNull();
  });

  it('403 on an API call does not end the session either', async () => {
    const { state, requests } = await mountPlaying({
      [`${API}/catalogue/files`]: (r) => (isList(r.url) ? refusal(403, 'path_excluded') : json(fileDetail('flac-a'))),
    });
    const before = state.sessionCalls;
    const requestsTo = (fragment: string) => requests.filter((r) => r.url.includes(fragment)).length;
    fireEvent.click(screen.getByText('Catalogue', { selector: '[class*="NavLink-label"]' }));
    await screen.findByRole('heading', { name: 'Catalogue' });
    // The page's own query failed with 403 and showed its error.
    await waitFor(() => expect(requestsTo('catalogue/files?')).toBeGreaterThan(0));
    expect(screen.getByRole('region', { name: 'Player' })).toBeTruthy();
    expect(state.sessionCalls).toBe(before);
    expect(queueLog).not.toContain(0);
  });

  it('seeds the queue, so the assertions above are not vacuous', async () => {
    await mountPlaying();
    expect(queueLog.every((n) => n === 2)).toBe(true);
  });
});
