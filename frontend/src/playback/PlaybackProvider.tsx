import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type ReactNode,
  type SyntheticEvent,
} from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { describeFailure, classifyFailure, resolveDuration } from './describe';
import { IDLE_MEDIA, reduceMedia, type MediaDisplay, type MediaEventType } from './mediaState';
import {
  INITIAL_PLAYBACK,
  playbackReducer,
  type PlaybackAction,
  type PlaybackItem,
  type PlaybackState,
} from './playbackState';

/**
 * The one audio element, and the state around it.
 *
 * Mounted once, above everything the owner navigates between (App.tsx renders
 * it around the authenticated shell). Pages are siblings of it, never its
 * parent, so no navigation can unmount the element: that is what keeps
 * playback going, and it is structural rather than lucky.
 *
 * Session end is structural too. The provider is rendered only while
 * authenticated, so signing out or losing authentication unmounts it; the
 * unmount effect below stops the audio and drops the element's source. An
 * explicit `reset()` is also called on sign-out so playback stops the moment
 * the owner asks, before the server answers.
 */

export interface PlaybackContextValue {
  /** What is current and what is queued. */
  state: PlaybackState;
  /** The display state reduced from the element's real events. */
  media: MediaDisplay;
  command: (action: Exclude<PlaybackAction, { type: 'play' | 'reset' | 'dismiss' }>) => void;
  /** Start `item`. The same file already loaded is resumed or restarted,
   * never reloaded. Does not touch the queue. */
  play: (item: PlaybackItem) => void;
  /** Pause when audio is under way, otherwise play. Position is kept. */
  togglePause: () => void;
  /** Stop, clear the current item, hide the bar. The queue is preserved. */
  dismiss: () => void;
  /** Stop and clear everything, queue included. */
  reset: () => void;
  /** Seek the current item to `seconds`. */
  seek: (seconds: number) => void;
  setVolume: (volume: number) => void;
  setMuted: (muted: boolean) => void;
}

/** Position and volume change several times a second; kept apart so consumers
 * that only need `state` or `media` (the file rows, in WORK-003) do not
 * re-render on every `timeupdate`. */
export interface PlaybackClock {
  currentTime: number;
  /** The element's duration, else the catalogue's, else null. */
  duration: number | null;
  volume: number;
  muted: boolean;
}

const PlaybackContext = createContext<PlaybackContextValue | null>(null);
const ClockContext = createContext<PlaybackClock | null>(null);

export function usePlayback(): PlaybackContextValue {
  const value = useContext(PlaybackContext);
  if (!value) throw new Error('usePlayback must be used inside PlaybackProvider');
  return value;
}

export function usePlaybackClock(): PlaybackClock {
  const value = useContext(ClockContext);
  if (!value) throw new Error('usePlaybackClock must be used inside PlaybackProvider');
  return value;
}

export function PlaybackProvider({
  children,
  initialState = INITIAL_PLAYBACK,
}: {
  children: ReactNode;
  /** Optional seed for mounted tests. */
  initialState?: PlaybackState;
}) {
  const queryClient = useQueryClient();
  const audioRef = useRef<HTMLAudioElement>(null);
  const [state, setState] = useState(initialState);
  const latest = useRef(state);
  const generation = useRef(0);
  const dispatch = useCallback((action: PlaybackAction) => {
    latest.current = playbackReducer(latest.current, action);
    setState(latest.current);
  }, []);
  const [media, setMedia] = useReducer(reduceMedia, IDLE_MEDIA);
  const [clock, setClock] = useState<PlaybackClock>({
    currentTime: 0,
    duration: null,
    volume: 1,
    muted: false,
  });

  // Event handlers read these; commands update `currentRef` eagerly so a
  // handler firing before the next render still sees the new item.
  const currentRef = useRef<PlaybackItem | null>(state.current);
  const mediaRef = useRef<MediaDisplay>(media);
  useEffect(() => {
    mediaRef.current = media;
  }, [media]);

  const syncClock = useCallback(() => {
    const el = audioRef.current;
    if (!el) return;
    setClock({
      currentTime: Number.isFinite(el.currentTime) ? el.currentTime : 0,
      duration: resolveDuration(el.duration, currentRef.current?.durationSeconds ?? null),
      volume: el.volume,
      muted: el.muted,
    });
  }, []);

  const releaseSource = useCallback(() => {
    const el = audioRef.current;
    if (!el) return;
    el.pause();
    el.removeAttribute('src');
    el.load();
  }, []);

  const startLoad = useCallback((item: PlaybackItem) => {
    const el = audioRef.current;
    if (!el) return;
    const token = ++generation.current;
    setMedia({ type: 'source-changed' });
    el.src = api.audioUrl(item.fileId, item.revision);
    setClock((c) => ({ ...c, currentTime: 0, duration: resolveDuration(NaN, item.durationSeconds) }));
    // Called from the owner's click, so the autoplay policy allows it. A
    // refusal is an event too: it settles the state to paused.
    // `play()` returns undefined in environments without media support.
    Promise.resolve(el.play()).catch((error: unknown) => {
      // A newer source interrupting this one is not a failure.
      if (error instanceof DOMException && error.name === 'AbortError') return;
      // NotSupportedError also raises an `error` event, which carries the
      // diagnosis; only a policy refusal is settled here.
      if (generation.current === token && error instanceof DOMException && error.name === 'NotAllowedError') {
        setMedia({ type: 'play-rejected' });
      }
    });
  }, []);

  const command = useCallback(
    (action: PlaybackAction) => {
      const before = latest.current;
      dispatch(action);
      const item = latest.current.current;
      if (
        item &&
        before !== latest.current &&
        (action.type === 'take' ||
          action.type === 'previous' ||
          (action.type === 'skip' && before.queue.length))
      ) {
        currentRef.current = item;
        startLoad(item);
      }
    },
    [dispatch, startLoad],
  );

  const play = useCallback(
    (item: PlaybackItem) => {
      const el = audioRef.current;
      const loaded = currentRef.current;
      if (
        loaded &&
        loaded.fileId === item.fileId &&
        loaded.revision === item.revision &&
        el &&
        mediaRef.current.status !== 'error'
      ) {
        // The same physical file: resume or replay, never reload.
        if (mediaRef.current.status === 'ended') el.currentTime = 0;
        if (el.paused) void el.play().catch(() => undefined);
        return;
      }
      dispatch({ type: 'play', item });
      currentRef.current = item;
      startLoad(item);
    },
    [startLoad, dispatch],
  );

  const togglePause = useCallback(() => {
    const el = audioRef.current;
    if (!el || !currentRef.current) return;
    if (el.paused || mediaRef.current.status === 'ended') {
      if (mediaRef.current.status === 'ended') el.currentTime = 0;
      void el.play().catch(() => undefined);
    } else {
      el.pause();
    }
  }, []);

  const dismiss = useCallback(() => {
    releaseSource();
    generation.current++;
    currentRef.current = null;
    dispatch({ type: 'dismiss' });
    setMedia({ type: 'cleared' });
    setClock((c) => ({ ...c, currentTime: 0, duration: null }));
  }, [releaseSource, dispatch]);

  const reset = useCallback(() => {
    releaseSource();
    generation.current++;
    currentRef.current = null;
    dispatch({ type: 'reset' });
    setMedia({ type: 'cleared' });
    setClock((c) => ({ ...c, currentTime: 0, duration: null }));
  }, [releaseSource, dispatch]);

  const seek = useCallback(
    (seconds: number) => {
      const el = audioRef.current;
      if (!el || !Number.isFinite(seconds)) return;
      el.currentTime = Math.max(0, seconds);
      syncClock();
    },
    [syncClock],
  );

  const setVolume = useCallback(
    (volume: number) => {
      const el = audioRef.current;
      if (!el) return;
      el.volume = Math.min(1, Math.max(0, volume));
      syncClock();
    },
    [syncClock],
  );

  const setMuted = useCallback(
    (muted: boolean) => {
      const el = audioRef.current;
      if (!el) return;
      el.muted = muted;
      syncClock();
    },
    [syncClock],
  );

  // The audio element is the shell's, and the shell going away is the session
  // ending: stop the sound and drop the source rather than rely on the
  // browser's handling of a detached element.
  useEffect(() => {
    const el = audioRef.current;
    return () => {
      if (!el) return;
      el.pause();
      el.removeAttribute('src');
      el.load();
    };
  }, []);

  // The real events, and nothing else, drive the display state.
  const onMediaEvent = useCallback(
    (type: MediaEventType) => (event: SyntheticEvent<HTMLAudioElement>) => {
      const el = event.currentTarget;
      if (!currentRef.current) return;
      const errorCode = type === 'error' ? (el.error?.code ?? null) : null;
      setMedia({ type, paused: el.paused, ended: el.ended, errorCode });
      if (type === 'ended' && el.ended) command({ type: 'take', index: 0 });
      if (type !== 'error') return;

      // The element says only "failed". Ask the server why, so the message is
      // honest about whether this is the codec, the file, or the session.
      const token = generation.current;
      const failing = currentRef.current;
      void api.probeAudio(failing.fileId, failing.revision).then((probe) => {
        if (generation.current !== token) return;
        const failure = classifyFailure(errorCode, probe);
        setMedia({ type: 'failure-classified', failure });
        if (failure.kind === 'signed_out') {
          // Route out of the session: the media request itself was refused.
          reset();
          void queryClient.invalidateQueries({ queryKey: ['session'] });
        } else {
          command({ type: 'skip', message: failing.path + ' — ' + describeFailure(failure, failing) });
        }
      });
    },
    [queryClient, reset, command],
  );

  const value = useMemo<PlaybackContextValue>(
    () => ({ state, media, command, play, togglePause, dismiss, reset, seek, setVolume, setMuted }),
    [state, media, command, play, togglePause, dismiss, reset, seek, setVolume, setMuted],
  );

  return (
    <PlaybackContext.Provider value={value}>
      <ClockContext.Provider value={clock}>
        {children}
        {/* The one audio element. It has no controls of its own and is a
            sibling of the pages, not an ancestor, so navigation cannot
            unmount it. */}
        <audio
          ref={audioRef}
          preload="metadata"
          onLoadStart={onMediaEvent('loadstart')}
          onLoadedMetadata={(e) => {
            onMediaEvent('loadedmetadata')(e);
            syncClock();
          }}
          onLoadedData={onMediaEvent('loadeddata')}
          onCanPlay={onMediaEvent('canplay')}
          onCanPlayThrough={onMediaEvent('canplaythrough')}
          onWaiting={onMediaEvent('waiting')}
          onStalled={onMediaEvent('stalled')}
          onPlaying={onMediaEvent('playing')}
          onPause={onMediaEvent('pause')}
          onEnded={onMediaEvent('ended')}
          onError={onMediaEvent('error')}
          onTimeUpdate={syncClock}
          onDurationChange={syncClock}
          onSeeked={syncClock}
          onVolumeChange={syncClock}
        />
      </ClockContext.Provider>
    </PlaybackContext.Provider>
  );
}
