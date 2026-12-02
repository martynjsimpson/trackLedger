// @vitest-environment jsdom
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { App } from '../../src/App';
import {
  API,
  appRoutes,
  installDomPolyfills,
  json,
  mockFetch,
  refusal,
  renderWithProviders,
} from '../support/app';
import { MEDIA_ERR_DECODE, MEDIA_ERR_SRC_NOT_SUPPORTED, withMediaFake } from '../support/media';

vi.mock('../../src/pages/OverviewPage', () => import('../support/harnessOverview'));

installDomPolyfills();
const canPlayType = vi.fn(() => 'maybe' as const);
const fake = withMediaFake({ canPlayType });

type Routes = Parameters<typeof appRoutes>[0];

async function mount(routes: Routes = {}) {
  const net = mockFetch(appRoutes(routes));
  renderWithProviders(<App />);
  await screen.findByRole('button', { name: 'Start flac-a' });
  return { ...net, ...fake.audio() };
}

const bar = () => screen.getByRole('region', { name: 'Player' });
const status = () => bar().querySelector('[data-status]');
const statusOf = () => status()?.getAttribute('data-status');

describe('the six media states (WORK-002 criterion 6)', () => {
  it('each renders distinctly, driven by real media events in browser order', async () => {
    const { control, element } = await mount();
    const seen = new Map<string, { text: string; glyph: string }>();
    const note = (expected: string) => {
      expect(statusOf()).toBe(expected);
      const node = status() as Element;
      seen.set(expected, {
        text: node.textContent?.replace(/\s/g, '') ?? '',
        glyph:
          node.querySelector('[aria-hidden="true"]')?.textContent ??
          node.querySelector('svg, [class*="Loader"]')?.tagName ??
          '',
      });
    };

    // Click play: the element gets a source and play() is called. With no data
    // yet a browser emits `play` then `waiting`, so the bar reads Buffering.
    fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
    await screen.findByRole('region', { name: 'Player' });
    note('buffering');
    expect(within(bar()).getByText('Buffering')).toBeTruthy();

    // Data arrives; `playing` follows `canplay`.
    act(() => {
      control.loadStart();
      control.loadMetadata(200);
      control.canPlay();
    });
    note('playing');
    expect(screen.getByRole('button', { name: 'Pause' })).toBeTruthy();

    // A stall, then recovery.
    act(() => {
      control.stall();
    });
    note('buffering');
    act(() => {
      control.resume();
    });
    note('playing');

    // The owner pauses: the element's own `pause` event drives the state.
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }));
    await waitFor(() => expect(statusOf()).toBe('paused'));
    note('paused');
    expect(screen.getByRole('button', { name: 'Play' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Play' }));
    await waitFor(() => expect(statusOf()).toBe('playing'));

    // The end: timeupdate, pause, ended.
    act(() => {
      control.end();
    });
    note('ended');
    expect(screen.getByRole('button', { name: 'Play again' })).toBeTruthy();
    expect(element.paused).toBe(true);

    // A different file that fails.
    fireEvent.click(screen.getByRole('button', { name: 'Start aac' }));
    act(() => {
      control.fail(MEDIA_ERR_SRC_NOT_SUPPORTED);
    });
    await screen.findByRole('alert');
    note('error');

    // Text and glyph are distinct for every state: never colour alone.
    expect([...seen.keys()].sort()).toEqual(['buffering', 'ended', 'error', 'paused', 'playing']);
    expect(new Set([...seen.values()].map((v) => v.text)).size).toBe(5);
    const glyphs = ['playing', 'paused', 'ended', 'error'].map((k) => seen.get(k)?.glyph);
    expect(new Set(glyphs).size).toBe(4);
  });

  it('does not advance the displayed position without the element, however long the timers run', async () => {
    // Mounted first: Testing Library's waitFor hangs under fake timers.
    const { control } = await mount();
    vi.useFakeTimers({ toFake: ['setInterval', 'setTimeout', 'requestAnimationFrame'] });
    try {
      fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
      act(() => {
        control.loadMetadata(200);
        control.canPlay();
        control.tick(10);
      });
      expect(screen.getByLabelText('Elapsed').textContent).toBe('0:10');
      await act(async () => {
        await vi.advanceTimersByTimeAsync(30_000);
      });
      expect(screen.getByLabelText('Elapsed').textContent).toBe('0:10');
      act(() => {
        control.tick(41);
      });
      expect(screen.getByLabelText('Elapsed').textContent).toBe('0:41');
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('failures (WORK-002 criterion 9)', () => {
  it('names the codec for an undecodable file, after asking the server why with a one-byte range', async () => {
    const { control, probes } = await mount();
    fireEvent.click(screen.getByRole('button', { name: 'Start aac' }));
    act(() => {
      control.fail(MEDIA_ERR_SRC_NOT_SUPPORTED);
    });
    const alert = await screen.findByRole('alert');
    await waitFor(() => expect(alert.textContent).toContain('AAC (aac-lc)'));
    expect(alert.textContent).toContain('does not transcode');
    expect(probes()).toHaveLength(1);
    expect(probes()[0]?.url).toBe(`${API}/catalogue/files/aac/audio`);
    expect(screen.getByRole('button', { name: 'Play' })).toHaveProperty('disabled', true);
  });

  it('reports a decode failure, also naming the codec', async () => {
    const { control } = await mount();
    fireEvent.click(screen.getByRole('button', { name: 'Start aac' }));
    act(() => {
      control.fail(MEDIA_ERR_DECODE);
    });
    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toMatch(/AAC \(aac-lc\).*could not be decoded/),
    );
  });

  it('never consults canPlayType or the extension: a .flac and a .m4a fail the same honest way', async () => {
    const { control } = await mount();
    fireEvent.click(screen.getByRole('button', { name: 'Start flac-b' }));
    act(() => {
      control.fail(MEDIA_ERR_SRC_NOT_SUPPORTED);
    });
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('FLAC'));
    expect(canPlayType).not.toHaveBeenCalled();
    // Playback of a file the element accepts was attempted with no pre-check:
    // the only evidence used is the element's own error.
  });

  it('explains a server refusal instead of blaming the codec', async () => {
    const { control } = await mount({
      [`${API}/catalogue/files/quarantined/audio`]: () => refusal(403, 'file_quarantined'),
    });
    fireEvent.click(screen.getByRole('button', { name: 'Start quarantined' }));
    act(() => {
      control.fail(MEDIA_ERR_SRC_NOT_SUPPORTED);
    });
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('quarantined'));
    expect(screen.getByRole('alert').textContent).not.toContain('decode');
  });

  it('settles to paused, not stuck loading, when the browser refuses play()', async () => {
    const { control } = await mount();
    const play = vi
      .spyOn(HTMLMediaElement.prototype, 'play')
      .mockRejectedValue(new DOMException('blocked', 'NotAllowedError'));
    fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
    await waitFor(() => expect(statusOf()).toBe('paused'));
    expect(play).toHaveBeenCalled();
    expect(control.element.paused).toBe(true);
  });
});

describe('the bar (WORK-002 criteria 3 to 5 and 7)', () => {
  it('says which physical copy is playing, with honest fallbacks', async () => {
    const { control } = await mount({
      [`${API}/catalogue/files`]: (r) =>
        r.url.endsWith('/audio')
          ? new Response(new Uint8Array(1), { status: 206 })
          : json({
              artwork: [],
              revisions: [],
              raw_frames: [],
              tag_versions: [],
              first_seen_at: '2026-01-01T00:00:00Z',
              normalised_path: '',
            }),
    });
    fireEvent.click(screen.getByRole('button', { name: 'Start aac' }));
    act(() => {
      control.loadMetadata(200);
      control.canPlay();
      control.tick(37);
    });
    const region = bar();
    expect(within(region).getByText('untitled.m4a')).toBeTruthy();
    expect(within(region).getByText('Unknown artist')).toBeTruthy();
    expect(within(region).getByText('MP4 / AAC')).toBeTruthy();
    expect(within(region).getByText('256 kbps')).toBeTruthy();
    expect(within(region).getByRole('img', { name: 'No artwork' })).toBeTruthy();
    expect(screen.getByLabelText('Elapsed').textContent).toBe('0:37');
    expect(screen.getByLabelText('Duration').textContent).toBe('3:20');
    for (const name of ['Previous track', 'Next track']) {
      expect(within(region).getByRole('button', { name })).toHaveProperty('disabled', true);
    }
    for (const name of ['Seek', 'Volume'])
      expect(within(region).getAllByRole('slider', { name }).length).toBe(1);
    expect(within(region).getByRole('button', { name: 'Mute' })).toBeTruthy();
  });

  it('shows lossless as an explicit indicator', async () => {
    await mount();
    fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
    expect(await screen.findByText('Lossless · 16-bit · 44.1 kHz')).toBeTruthy();
    expect(screen.getByText('Title flac-a')).toBeTruthy();
  });

  it('pausing keeps the bar and the position', async () => {
    const { control, element } = await mount();
    fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
    act(() => {
      control.loadMetadata(200);
      control.canPlay();
      control.tick(37);
    });
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }));
    await waitFor(() => expect(statusOf()).toBe('paused'));
    expect(bar()).toBeTruthy();
    expect(element.currentTime).toBe(37);
    expect(screen.getByLabelText('Elapsed').textContent).toBe('0:37');
  });

  it('dismiss stops audio, drops the source and hides the bar, keeping the same element', async () => {
    const { control, element } = await mount();
    fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
    act(() => {
      control.loadMetadata(200);
      control.canPlay();
    });
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss player' }));
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Player' })).toBeNull());
    expect(element.hasAttribute('src')).toBe(false);
    expect(element.paused).toBe(true);
    expect(document.querySelector('audio')).toBe(element);

    // Late events from the removed source must not bring the bar back.
    act(() => {
      control.canPlay();
      control.tick(5);
    });
    expect(screen.queryByRole('region', { name: 'Player' })).toBeNull();
  });
});

it('isolates physical rows, advances on end and visibly skips failed copies until exhausted', async () => {
  const { control, element } = await mount();
  const plays = screen.getAllByRole('button', { name: 'Play Copy' });
  expect(plays).toHaveLength(2);
  const add = screen.getAllByRole('button', { name: 'Add Copy to queue' });
  fireEvent.click(add[1] as HTMLElement);
  fireEvent.click(add[0] as HTMLElement);
  expect(screen.queryByRole('region', { name: 'Player' })).toBeNull();
  fireEvent.click(plays[0] as HTMLElement);
  expect(screen.getAllByRole('button', { name: 'Pause Copy' })).toHaveLength(1);
  act(() => {
    control.loadMetadata(100);
    control.canPlay();
    control.end();
  });
  expect(element.src).toContain('/two/audio');
  act(() => control.fail(MEDIA_ERR_DECODE));
  await waitFor(() => expect(element.src).toContain('/one/audio'));
  act(() => control.fail(MEDIA_ERR_DECODE));
  await screen.findByText(/2 skipped/);
  expect(statusOf()).toBe('error');
});

it.each(['pending', 'unavailable', 'ready'])('seeks the media duration with %s peaks', async (status) => {
  const peaks = vi.fn(() =>
    json({
      status,
      file_id: 'flac-a',
      retry_after_ms: 60000,
      bucket_count: 1,
      full_scale: 32767,
      truncated: false,
      duration_ms: 90000,
      encoding: 'int16le-minmax-interleaved',
      channel_reduction: 'peak-across-channels',
      amplitude_scaling: 'none',
      sample_format: 's16le',
      peaks: 'AID/fw==',
    }),
  );
  const { control, element } = await mount({ [`${API}/catalogue/files/flac-a/peaks`]: peaks });
  fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
  act(() => {
    control.loadMetadata(200);
    control.canPlay();
  });
  await waitFor(() => expect(peaks).toHaveBeenCalledOnce());
  const seek = screen.getByRole('slider', { name: 'Seek' });
  if (status === 'ready') await waitFor(() => expect(seek.querySelector('path')).toBeTruthy());
  else expect(seek.querySelector('svg')).toBeNull();
  seek.getBoundingClientRect = () => new DOMRect(10, 0, 100, 32);
  seek.setPointerCapture = vi.fn();
  seek.hasPointerCapture = () => true;
  fireEvent.pointerDown(seek, { button: 0, clientX: 35, pointerId: 1 });
  expect(element.currentTime).toBe(50);
  fireEvent.pointerMove(seek, { clientX: 85, pointerId: 1 });
  expect(element.currentTime).toBe(150);
  fireEvent.keyDown(seek, { key: 'ArrowRight' });
  expect(element.currentTime).toBe(155);
});

it('Previous partway through a track returns to the preceding copy and Next restores the interrupted copy', async () => {
  const { element, control } = await mount();
  const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
  press('Start flac-a');
  press('Start flac-b');
  act(() => {
    control.loadMetadata(100);
    control.canPlay();
    control.tick(37);
  });
  press('Previous track');
  expect(element.src).toContain('/flac-a/audio');
  expect(screen.getByLabelText('Elapsed').textContent).toBe('0:00');
  expect(screen.getByRole('button', { name: 'Queue (1)' })).toBeTruthy();
  press('Next track');
  expect(element.src).toContain('/flac-b/audio');
  expect(screen.getByRole('button', { name: 'Queue (0)' })).toBeTruthy();
  press('Mute');
  expect(element.muted).toBe(true);
  press('Unmute');
  expect(element.muted).toBe(false);
  fireEvent.keyDown(screen.getByRole('slider', { name: 'Volume' }), { key: 'ArrowLeft' });
  expect(element.volume).toBeLessThan(1);
});

it('polls only the current file and distinguishes a status check from a generation request', async () => {
  const path = `${API}/catalogue/files/flac-a/peaks`;
  const { requests } = await mount({
    [path]: (r) =>
      r.url.includes('poll=true')
        ? json({ status: 'unavailable', reason: 'cancelled', retryable: true })
        : json({ status: 'pending', retry_after_ms: 1000 }),
  });
  fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
  fireEvent.click(screen.getAllByRole('button', { name: 'Add Copy to queue' })[0] as HTMLElement);
  await waitFor(
    () => {
      expect(requests.filter((r) => r.url.includes('/peaks')).map((r) => r.url)).toEqual([
        path,
        path + '?poll=true',
      ]);
    },
    { timeout: 3000 },
  );
  expect(screen.getByRole('slider', { name: 'Seek' }).querySelector('svg')).toBeNull();
});
