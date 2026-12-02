import { describe, expect, it } from 'vitest';

import {
  IDLE_MEDIA,
  STATUS_LABEL,
  isPlayRequested,
  reduceMedia,
  type MediaDisplay,
  type MediaEventType,
  type MediaInput,
} from '../../src/playback/mediaState';

// Pure rules, tested without a DOM (ADR-0026 part 3). The events here are
// listed in the order a browser emits them; see tests/support/media.ts.

const playingEl = { paused: false, ended: false };
const pausedEl = { paused: true, ended: false };

function ev(type: MediaEventType, el = playingEl, errorCode?: number): MediaInput {
  return { type, ...el, errorCode };
}

function run(inputs: MediaInput[], from: MediaDisplay = IDLE_MEDIA): MediaDisplay {
  return inputs.reduce(reduceMedia, from);
}

const loading = run([{ type: 'source-changed' }]);

describe('reduceMedia', () => {
  it('a new source is loading, whatever came before', () => {
    expect(loading).toEqual({ status: 'loading', failure: null });
    const errored = run([{ type: 'source-changed' }, ev('error', pausedEl, 4)]);
    expect(run([{ type: 'source-changed' }], errored).status).toBe('loading');
  });

  it('follows a browser-ordered start: loading, then playing only on the playing event', () => {
    // play() on unbuffered media: play, waiting, ... loadeddata, canplay, playing
    let s = loading;
    s = reduceMedia(s, ev('waiting'));
    expect(s.status).toBe('buffering');
    s = reduceMedia(s, ev('loadeddata'));
    s = reduceMedia(s, ev('canplay'));
    // Data arrived but playback is wanted: nothing is claimed until `playing`.
    expect(s.status).toBe('buffering');
    expect(reduceMedia(s, ev('playing')).status).toBe('playing');
  });

  it('data arriving for a paused element settles to paused, because no playing event will follow', () => {
    expect(reduceMedia(loading, ev('canplay', pausedEl)).status).toBe('paused');
  });

  it('waiting is buffering and playing recovers it', () => {
    const playing = reduceMedia(loading, ev('playing'));
    const stalled = reduceMedia(playing, ev('waiting'));
    expect(stalled.status).toBe('buffering');
    expect(reduceMedia(stalled, ev('canplay'))).toEqual(stalled);
    expect(reduceMedia(stalled, ev('playing')).status).toBe('playing');
  });

  it('stalled while paused is not buffering', () => {
    const paused = reduceMedia(reduceMedia(loading, ev('playing')), ev('pause', pausedEl));
    expect(reduceMedia(paused, ev('stalled', pausedEl))).toBe(paused);
    expect(reduceMedia(reduceMedia(loading, ev('playing')), ev('stalled')).status).toBe('buffering');
  });

  it('pause then ended ends; a pause arriving after ended does not overwrite it', () => {
    const playing = reduceMedia(loading, ev('playing'));
    const viaBrowserOrder = run([ev('pause', { paused: true, ended: true }), ev('ended', { paused: true, ended: true })], playing);
    expect(viaBrowserOrder.status).toBe('ended');
    expect(reduceMedia(viaBrowserOrder, ev('pause', { paused: true, ended: true })).status).toBe('ended');
  });

  it('an error is terminal until a new source arrives', () => {
    const failed = reduceMedia(loading, ev('error', pausedEl, 4));
    expect(failed).toEqual({ status: 'error', failure: { kind: 'pending', code: 4 } });
    for (const type of ['pause', 'playing', 'waiting', 'canplay', 'ended', 'loadstart'] as const) {
      expect(reduceMedia(failed, ev(type, pausedEl)), type).toBe(failed);
    }
    expect(reduceMedia(failed, { type: 'play-rejected' })).toBe(failed);
    expect(reduceMedia(failed, { type: 'source-changed' }).status).toBe('loading');
  });

  it('events after a dismissal are ignored, so a dismissed player cannot come back', () => {
    const playing = reduceMedia(loading, ev('playing'));
    const cleared = reduceMedia(playing, { type: 'cleared' });
    expect(cleared).toEqual(IDLE_MEDIA);
    for (const type of ['playing', 'waiting', 'pause', 'ended', 'error', 'loadstart'] as const) {
      expect(reduceMedia(cleared, ev(type)), type).toBe(cleared);
    }
    expect(reduceMedia(cleared, { type: 'play-rejected' })).toBe(cleared);
  });

  it('a refused play() settles to paused rather than staying loading', () => {
    expect(reduceMedia(loading, { type: 'play-rejected' }).status).toBe('paused');
  });

  it('a classified failure refines an error and is otherwise ignored', () => {
    const failed = reduceMedia(loading, ev('error', pausedEl, 4));
    const refined = reduceMedia(failed, { type: 'failure-classified', failure: { kind: 'unsupported_codec' } });
    expect(refined).toEqual({ status: 'error', failure: { kind: 'unsupported_codec' } });
    const playing = reduceMedia(loading, ev('playing'));
    expect(reduceMedia(playing, { type: 'failure-classified', failure: { kind: 'unsupported_codec' } })).toBe(playing);
  });

  it('reaches every non-idle status, each with its own label', () => {
    const reached = new Set<string>([
      loading.status,
      reduceMedia(loading, ev('waiting')).status,
      reduceMedia(loading, ev('playing')).status,
      reduceMedia(loading, ev('canplay', pausedEl)).status,
      reduceMedia(reduceMedia(loading, ev('playing')), ev('ended', { paused: true, ended: true })).status,
      reduceMedia(loading, ev('error', pausedEl, 3)).status,
    ]);
    expect([...reached].sort()).toEqual(Object.keys(STATUS_LABEL).sort());
    expect(new Set(Object.values(STATUS_LABEL)).size).toBe(Object.keys(STATUS_LABEL).length);
  });
});

describe('isPlayRequested', () => {
  it('is true while audio is, or is about to be, audible', () => {
    expect(['loading', 'buffering', 'playing'].every((s) => isPlayRequested(s as never))).toBe(true);
    expect(['idle', 'paused', 'ended', 'error'].some((s) => isPlayRequested(s as never))).toBe(false);
  });
});
