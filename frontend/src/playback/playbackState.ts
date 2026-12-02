/**
 * The playback state container: what is current and what is queued.
 *
 * Framework-free (ADR-0026, part 3). The queue slice exists here, empty,
 * because dismiss-preserves-the-queue and sign-out-clears-it are criteria of
 * the docked player itself. The queue's operations (append, advance, skip,
 * history) and UI are WORK-004's and are deliberately absent: a reducer with
 * no action that writes `queue` is the honest state of this item.
 */

import type { CatalogueFile } from '../api';

/**
 * One physical file, with what the bar needs to say which copy it is.
 * Keyed by catalogue file ID: two copies of one recording are two items.
 */
export interface PlaybackItem {
  fileId: string;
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
  /** Upcoming items. Operations on it arrive with WORK-004. */
  queue: readonly PlaybackItem[];
}

export const INITIAL_PLAYBACK: PlaybackState = { current: null, queue: [] };

export type PlaybackAction =
  /** Make this file current. Does not touch the queue. */
  | { type: 'play'; item: PlaybackItem }
  /** Stop and clear the current item. The queue is preserved. */
  | { type: 'dismiss' }
  /** Clear everything, queue included. Every route out of a session. */
  | { type: 'reset' };

export function playbackReducer(state: PlaybackState, action: PlaybackAction): PlaybackState {
  switch (action.type) {
    case 'play':
      return { ...state, current: action.item };
    case 'dismiss':
      return state.current === null ? state : { ...state, current: null };
    case 'reset':
      return INITIAL_PLAYBACK;
  }
}

export function toPlaybackItem(file: CatalogueFile): PlaybackItem {
  return {
    fileId: file.id,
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
