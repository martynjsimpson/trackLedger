import { describe, expect, it } from 'vitest';

import {
  INITIAL_PLAYBACK,
  playbackReducer,
  toPlaybackItem,
  type PlaybackItem,
  type PlaybackState,
} from '../../src/playback/playbackState';

function item(fileId: string): PlaybackItem {
  return {
    fileId,
    path: `/music/${fileId}.flac`,
    title: null,
    artist: null,
    album: null,
    container: 'flac',
    audioCodec: 'flac',
    codec: 'flac',
    lossless: true,
    bitrateBps: null,
    bitrateMode: null,
    bitDepth: 16,
    sampleRateHz: 44100,
    durationSeconds: 100,
  };
}

const a = item('a');
const b = item('b');
const c = item('c');

describe('playbackReducer', () => {
  it('play makes the file current and leaves the queue alone', () => {
    const state: PlaybackState = { current: a, queue: [b, c] };
    expect(playbackReducer(state, { type: 'play', item: c })).toEqual({
      current: c,
      queue: [b, c],
      history: [a],
    });
  });

  it('dismiss clears the current item and preserves the upcoming queue', () => {
    const state: PlaybackState = { current: a, queue: [b, c] };
    expect(playbackReducer(state, { type: 'dismiss' })).toEqual({ current: null, queue: [b, c] });
  });

  it('dismiss with nothing current returns the same state', () => {
    const state: PlaybackState = { current: null, queue: [b] };
    expect(playbackReducer(state, { type: 'dismiss' })).toBe(state);
  });

  it('reset clears everything including the queue', () => {
    expect(playbackReducer({ current: a, queue: [b, c] }, { type: 'reset' })).toEqual(INITIAL_PLAYBACK);
    expect(playbackReducer({ current: null, queue: [b] }, { type: 'reset' })).toEqual({
      current: null,
      queue: [],
    });
  });

  it('does not mutate the initial state', () => {
    playbackReducer(INITIAL_PLAYBACK, { type: 'play', item: a });
    expect(INITIAL_PLAYBACK).toEqual({ current: null, queue: [] });
  });
});

describe('toPlaybackItem', () => {
  it('is keyed by the catalogue file ID, so two copies of one recording are two items', () => {
    const base = {
      path: '/m/x.mp3',
      title: 'T',
      artist: 'A',
      album: null,
      container: 'mp3',
      audio_codec: 'mp3',
      codec: 'mp3-mpeg1-layer3',
      lossless: false,
      bitrate_bps: 320000,
      bitrate_mode: 'cbr',
      bit_depth: null,
      sample_rate_hz: 44100,
      duration_seconds: 200,
    };
    const one = toPlaybackItem({ ...base, id: 'f1' });
    const two = toPlaybackItem({ ...base, id: 'f2' });
    expect(one.fileId).toBe('f1');
    expect(two.fileId).toBe('f2');
    expect(one).toMatchObject({
      audioCodec: 'mp3',
      bitrateBps: 320000,
      durationSeconds: 200,
      path: '/m/x.mp3',
    });
  });
});

it('retains every append, edits occurrences independently and bounds history', () => {
  let s = INITIAL_PLAYBACK;
  for (const item of [a, a, b]) s = playbackReducer(s, { type: 'append', item });
  expect(s).toEqual({ current: null, queue: [a, a, b] });
  s = playbackReducer(s, { type: 'move', index: 2, delta: -1 });
  s = playbackReducer(s, { type: 'remove', index: 0 });
  expect(s.queue).toEqual([b, a]);
  s = playbackReducer(s, { type: 'take', index: 1 });
  expect(s.current).toBe(a);
  for (let i = 0; i < 55; i++) s = playbackReducer(s, { type: 'play', item: b });
  expect(s.history).toHaveLength(50);
  s = playbackReducer(s, { type: 'previous' });
  expect(s.queue).toEqual([b, b]);
  expect(playbackReducer(s, { type: 'clear' }).queue).toEqual([]);
});
