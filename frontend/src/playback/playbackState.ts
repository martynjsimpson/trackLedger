import type { CatalogueFile } from '../api';

/**
 * One physical file, with what the bar needs to say which copy it is.
 * Keyed by catalogue file ID: two copies of one recording are two items.
 */
export interface PlaybackItem {
  fileId: string;
  revision?: string;
  path: string;
  title: string | null;
  artist: string | null;
  album: string | null;
  container: string | null;
  audioCodec: string | null;
  /** The detailed descriptor as read, e.g. "aac-lc". */
  codec: string | null;
  lossless: boolean | null;
  bitrateBps: number | null;
  bitrateMode: string | null;
  bitDepth: number | null;
  sampleRateHz: number | null;
  /** The catalogue's duration; shown until the element reports its own. */
  durationSeconds: number | null;
}

export interface PlaybackState {
  /** The loaded item, or null when nothing is loaded (the bar is absent). */
  current: PlaybackItem | null;
  history?: readonly PlaybackItem[];
  skips?: readonly string[];
  queue: readonly PlaybackItem[];
}

export const INITIAL_PLAYBACK: PlaybackState = { current: null, queue: [] };

export type PlaybackAction =
  | { type: 'append'; item: PlaybackItem }
  | { type: 'take' | 'remove'; index: number }
  | { type: 'move'; index: number; delta: number }
  | { type: 'previous' | 'clear' | 'acknowledge' }
  | { type: 'skip'; message: string }
  /** Make this file current. Does not touch the queue. */
  | { type: 'play'; item: PlaybackItem }
  /** Stop and clear the current item. The queue is preserved. */
  | { type: 'dismiss' }
  /** Clear everything, queue included. Every route out of a session. */
  | { type: 'reset' };

export function playbackReducer(state: PlaybackState, action: PlaybackAction): PlaybackState {
  switch (action.type) {
    case 'append':
      return { ...state, queue: [...state.queue, action.item] };
    case 'clear':
      return { ...state, queue: [] };
    case 'acknowledge':
      return { ...state, skips: [] };
    case 'skip': {
      const [next, ...queue] = state.queue;
      return {
        ...state,
        current: next ?? state.current,
        queue,
        skips: [...(state.skips ?? []).slice(-49), action.message],
      };
    }
    case 'previous': {
      const history = [...(state.history ?? [])];
      const current = history.pop();
      return current
        ? { ...state, history, current, queue: state.current ? [state.current, ...state.queue] : state.queue }
        : state;
    }
    case 'remove':
    case 'take':
    case 'move': {
      const queue = [...state.queue];
      if (!queue[action.index]) return state;
      const item = queue.splice(action.index, 1)[0];
      if (!item) return state;
      if (action.type === 'move') queue.splice(Math.max(0, action.index + action.delta), 0, item);
      return action.type === 'take'
        ? playbackReducer({ ...state, queue }, { type: 'play', item })
        : { ...state, queue };
    }
    case 'play':
      return state.current
        ? { ...state, current: action.item, history: [...(state.history ?? []).slice(-49), state.current] }
        : { ...state, current: action.item };
    case 'dismiss':
      return state.current === null ? state : { ...state, current: null };
    case 'reset':
      return INITIAL_PLAYBACK;
  }
}

export function toPlaybackItem(
  file: Pick<
    CatalogueFile,
    | 'revision_id'
    | 'id'
    | 'path'
    | 'title'
    | 'artist'
    | 'album'
    | 'container'
    | 'audio_codec'
    | 'codec'
    | 'lossless'
    | 'bitrate_bps'
    | 'bitrate_mode'
    | 'bit_depth'
    | 'sample_rate_hz'
    | 'duration_seconds'
  >,
): PlaybackItem {
  return {
    fileId: file.id,
    revision: file.revision_id ?? undefined,
    path: file.path,
    title: file.title,
    artist: file.artist,
    album: file.album,
    container: file.container,
    audioCodec: file.audio_codec,
    codec: file.codec,
    lossless: file.lossless,
    bitrateBps: file.bitrate_bps,
    bitrateMode: file.bitrate_mode,
    bitDepth: file.bit_depth,
    sampleRateHz: file.sample_rate_hz,
    durationSeconds: file.duration_seconds,
  };
}
