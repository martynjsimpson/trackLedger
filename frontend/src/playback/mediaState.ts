/**
 * Reduction of media events to a display state.
 *
 * Framework-free on purpose (ADR-0026, part 3): this is a rule, not a
 * rendering, and it is tested without a DOM. Nothing here touches an element,
 * a timer or React.
 *
 * Every transition is caused by an event the browser's media element emitted
 * (or by the owner's own action). There is no timer and nothing is inferred
 * from elapsed time: a state that cannot be reached by an event cannot be
 * reached at all.
 */

export type MediaStatus =
  /** No item is loaded. The bar is not shown. */
  | 'idle'
  /** A source was handed to the element and has not yet produced data. */
  | 'loading'
  /** Playing was under way or requested and the element is waiting for data. */
  | 'buffering'
  | 'playing'
  | 'paused'
  | 'ended'
  | 'error';

/** The media events the player listens to. */
export type MediaEventType =
  | 'loadstart'
  | 'loadedmetadata'
  | 'loadeddata'
  | 'canplay'
  | 'canplaythrough'
  | 'waiting'
  | 'stalled'
  | 'playing'
  | 'pause'
  | 'ended'
  | 'error';

/**
 * Why playback failed. `pending` is what an element `error` event yields
 * straight away; the player then asks the server why and replaces it with a
 * classified failure (see `classifyFailure`).
 */
export type PlaybackFailure =
  | { kind: 'pending'; code: number | null }
  /** The browser cannot decode this codec. Names the codec; never inferred
   * from the file extension. */
  | { kind: 'unsupported_codec' }
  /** The bytes arrived but decoding failed part-way. */
  | { kind: 'decode_failed' }
  | { kind: 'network' }
  /** The server refused to serve the file; `reason` is `body.details.reason`. */
  | { kind: 'refused'; status: number; reason: string | null }
  /** The session ended. Sign-out is the app's response, not the player's. */
  | { kind: 'signed_out' }
  | { kind: 'unknown' };

export interface MediaDisplay {
  status: MediaStatus;
  failure: PlaybackFailure | null;
}

export const IDLE_MEDIA: MediaDisplay = { status: 'idle', failure: null };

/** What the reducer reads off the element at the moment an event fired. */
export type MediaInput =
  | { type: MediaEventType; paused: boolean; ended: boolean; errorCode?: number | null }
  /** The player gave the element a new source (before any event arrives). */
  | { type: 'source-changed' }
  /** The current item was dismissed or the session ended. */
  | { type: 'cleared' }
  /** `play()` was refused by the browser (e.g. autoplay policy). */
  | { type: 'play-rejected' }
  /** The server's answer to "why did that fail", replacing a pending failure. */
  | { type: 'failure-classified'; failure: PlaybackFailure };

export function reduceMedia(state: MediaDisplay, input: MediaInput): MediaDisplay {
  switch (input.type) {
    case 'source-changed':
      return { status: 'loading', failure: null };
    case 'cleared':
      return IDLE_MEDIA;
    case 'failure-classified':
      // Only refines an error already reported by the element.
      return state.status === 'error' ? { status: 'error', failure: input.failure } : state;
    default:
      break;
  }

  // Nothing is loaded: a late event from the source that was just removed must
  // not bring a dismissed player back.
  if (state.status === 'idle') return state;

  switch (input.type) {
    case 'error':
      return { status: 'error', failure: { kind: 'pending', code: input.errorCode ?? null } };
    case 'play-rejected':
      return state.status === 'error' ? state : { status: 'paused', failure: null };
    default:
      break;
  }

  // An error is terminal for this source. Only a new source (`source-changed`)
  // leaves it, so a stray `pause` after a failure cannot hide the failure.
  if (state.status === 'error') return state;

  switch (input.type) {
    case 'loadstart':
      return { status: 'loading', failure: null };
    case 'waiting':
    case 'stalled':
      // `waiting` is specified to fire only while playback is wanted, so it
      // means buffering. A `stalled` while paused is not buffering.
      if (input.type === 'stalled' && (input.paused || input.ended)) return state;
      return { status: 'buffering', failure: null };
    case 'playing':
      return { status: 'playing', failure: null };
    case 'pause':
      // The element fires `pause` immediately before `ended`; it must not
      // overwrite an ended state if the two arrive in the other order.
      return state.status === 'ended' ? state : { status: 'paused', failure: null };
    case 'ended':
      return { status: 'ended', failure: null };
    case 'loadedmetadata':
    case 'loadeddata':
    case 'canplay':
    case 'canplaythrough':
      // Data arriving ends loading/buffering. If the element is paused no
      // `playing` event will follow, so this is the paused state; if playback
      // is wanted, `playing` is what settles it and loading continues.
      if (state.status === 'loading' || state.status === 'buffering') {
        return input.paused && !input.ended ? { status: 'paused', failure: null } : state;
      }
      return state;
    default:
      return state;
  }
}

/** Whether audio is, or is about to be, audible: drives the play/pause control. */
export function isPlayRequested(status: MediaStatus): boolean {
  return status === 'playing' || status === 'buffering' || status === 'loading';
}

/** A human label for each state. Never colour alone: each state has text. */
export const STATUS_LABEL: Record<Exclude<MediaStatus, 'idle'>, string> = {
  loading: 'Loading',
  buffering: 'Buffering',
  playing: 'Playing',
  paused: 'Paused',
  ended: 'Ended',
  error: 'Error',
};
