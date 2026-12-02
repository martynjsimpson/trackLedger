/**
 * The shared media fake (ADR-0026, part 4).
 *
 * jsdom implements no playback: `play()` is unimplemented, `currentTime` never
 * advances and no media event fires. This helper stubs what jsdom lacks at the
 * prototype level and gives each element a controller whose methods are the
 * explicit transitions a browser would make. Four rules, each because the
 * opposite yields a green suite and a broken player:
 *
 * 1. It drives the real element through real events (`dispatchEvent`), never
 *    through a call into the component.
 * 2. It emits what a browser emits, in a browser's order. A tidier sequence is
 *    the likeliest way for these tests to be worthless.
 * 3. Nothing happens on its own. There is no timer in this file and nothing
 *    here advances `currentTime`. If a timer exists in a test, it is the
 *    component's.
 * 4. It is installed and removed per file. `restoreMocks` does not undo a raw
 *    `Object.defineProperty` on the prototype, so `uninstall` restores the
 *    original descriptors itself, and `withMediaFake` calls it in `afterAll`.
 *
 * Use only from a file that opted into a DOM with `// @vitest-environment jsdom`.
 */
import { afterAll, beforeAll } from 'vitest';

export const HAVE_NOTHING = 0;
export const HAVE_METADATA = 1;
export const HAVE_CURRENT_DATA = 2;
export const HAVE_FUTURE_DATA = 3;
export const HAVE_ENOUGH_DATA = 4;

/** MediaError codes, as in the HTML specification. */
export const MEDIA_ERR_ABORTED = 1;
export const MEDIA_ERR_NETWORK = 2;
export const MEDIA_ERR_DECODE = 3;
export const MEDIA_ERR_SRC_NOT_SUPPORTED = 4;

export type CanPlayTypeResult = '' | 'maybe' | 'probably';

interface FakeState {
  paused: boolean;
  ended: boolean;
  seeking: boolean;
  readyState: number;
  currentTime: number;
  duration: number;
  bufferedEnd: number;
  error: MediaError | null;
  /** play() has been called and `playing` has not yet been emitted. */
  playRequested: boolean;
  playResolvers: Array<{ resolve: () => void; reject: (e: unknown) => void }>;
}

function freshState(): FakeState {
  return {
    paused: true,
    ended: false,
    seeking: false,
    readyState: HAVE_NOTHING,
    currentTime: 0,
    duration: NaN,
    bufferedEnd: 0,
    error: null,
    playRequested: false,
    playResolvers: [],
  };
}

const PROTOTYPE_MEMBERS = [
  'play',
  'pause',
  'load',
  'canPlayType',
  'currentTime',
  'duration',
  'paused',
  'ended',
  'seeking',
  'readyState',
  'buffered',
  'error',
] as const;

/**
 * Per-element transitions. Every method emits real events on the real element,
 * in the order a browser would, and changes nothing else. None of them is ever
 * called by the fake itself except where the prototype stubs say so.
 */
export class MediaController {
  constructor(
    readonly element: HTMLMediaElement,
    private readonly state: FakeState,
  ) {}

  private emit(...types: string[]): void {
    for (const type of types) this.element.dispatchEvent(new Event(type));
  }

  /** The src has been set and fetching begins. */
  loadStart(): void {
    this.state.readyState = HAVE_NOTHING;
    this.emit('loadstart');
  }

  /** Headers decoded: the duration is now known. */
  loadMetadata(duration: number): void {
    this.state.duration = duration;
    this.state.readyState = HAVE_METADATA;
    this.emit('durationchange', 'loadedmetadata');
  }

  /**
   * Enough data to play. If play() was requested while loading, this is the
   * moment `playing` fires, after `canplay`, as in a browser.
   */
  canPlay(): void {
    this.state.readyState = HAVE_ENOUGH_DATA;
    this.emit('loadeddata', 'canplay');
    this.startPlayingIfRequested();
    this.emit('canplaythrough');
  }

  /** Playback stalls for lack of data while playing. */
  stall(): void {
    this.state.readyState = HAVE_CURRENT_DATA;
    this.emit('waiting');
  }

  /** Data arrives again after a stall. `playing` follows if still unpaused. */
  resume(): void {
    this.state.readyState = HAVE_ENOUGH_DATA;
    this.emit('canplay');
    if (!this.state.paused) this.emit('playing');
  }

  /** Move the playhead and report it, as a browser does about four times a second. */
  tick(seconds: number): void {
    this.state.currentTime = seconds;
    this.emit('timeupdate');
  }

  setBuffered(end: number): void {
    this.state.bufferedEnd = end;
    this.emit('progress');
  }

  /**
   * Finish a seek begun by assigning `currentTime`. `seeking` was emitted by
   * the assignment; the specification then fires `timeupdate` before `seeked`.
   */
  completeSeek(): void {
    this.state.seeking = false;
    this.emit('timeupdate', 'seeked');
  }

  /** Playback runs off the end: `timeupdate`, then `pause`, then `ended`. */
  end(): void {
    if (Number.isFinite(this.state.duration)) this.state.currentTime = this.state.duration;
    this.state.ended = true;
    this.emit('timeupdate');
    if (!this.state.paused) {
      this.state.paused = true;
      this.emit('pause');
    }
    this.emit('ended');
  }

  /** The element failed. `error` is readable from the handler, as in a browser. */
  fail(code: number = MEDIA_ERR_SRC_NOT_SUPPORTED, message = ''): void {
    this.state.error = { code, message } as MediaError;
    this.state.playRequested = false;
    const rejects = this.state.playResolvers.splice(0);
    for (const r of rejects) r.reject(new DOMException(message, 'NotSupportedError'));
    this.emit('error');
  }

  /** Browser-driven pause (for example an OS media key), not a call from the app. */
  pauseExternally(): void {
    if (this.state.paused) return;
    this.state.paused = true;
    this.emit('pause');
  }

  private startPlayingIfRequested(): void {
    if (!this.state.playRequested || this.state.paused) return;
    this.state.playRequested = false;
    this.emit('playing');
    for (const r of this.state.playResolvers.splice(0)) r.resolve();
  }

  /** @internal Called by the prototype `play` stub. */
  onPlayCalled(): Promise<void> {
    const s = this.state;
    if (s.ended) {
      // Playing from the end restarts, as a browser does.
      s.ended = false;
      s.currentTime = 0;
    }
    const wasPaused = s.paused;
    s.paused = false;
    if (wasPaused) this.emit('play');
    if (s.readyState >= HAVE_FUTURE_DATA) {
      // Already buffered: a browser emits `playing` straight after `play`.
      if (wasPaused) this.emit('playing');
      return Promise.resolve();
    }
    // Not ready: `waiting` is what a browser emits when play() starts with no
    // data. `playing` comes from canPlay() and nothing else.
    s.playRequested = true;
    if (wasPaused) this.emit('waiting');
    return new Promise<void>((resolve, reject) => s.playResolvers.push({ resolve, reject }));
  }

  /** @internal Called by the prototype `pause` stub. */
  onPauseCalled(): void {
    const s = this.state;
    s.playRequested = false;
    if (!s.paused) {
      s.paused = true;
      this.emit('pause');
    }
    for (const r of s.playResolvers.splice(0)) r.reject(new DOMException('The play() request was interrupted by a call to pause().', 'AbortError'));
  }

  /** @internal Called by the prototype `load` stub: the media element load algorithm. */
  onLoadCalled(): void {
    const s = this.state;
    const hadMedia = s.readyState !== HAVE_NOTHING || !s.paused;
    const fresh = freshState();
    Object.assign(s, fresh);
    if (hadMedia) this.emit('emptied');
  }

  /** @internal Called by the prototype `currentTime` setter. */
  onSeekRequested(seconds: number): void {
    const s = this.state;
    s.currentTime = seconds;
    s.ended = false;
    s.seeking = true;
    this.emit('seeking');
  }
}

export interface MediaFake {
  /** The controller for an element. Creates its state on first use. */
  controllerFor(element: HTMLMediaElement): MediaController;
  /** Convenience: the controller for the first `<audio>` in the document. */
  audio(): { element: HTMLAudioElement; control: MediaController };
  /** Every element a stub has touched, in first-touch order. */
  touched(): HTMLMediaElement[];
  /** Restore the prototype exactly as it was. Safe to call twice. */
  uninstall(): void;
}

export interface InstallOptions {
  /** What `canPlayType` answers. Defaults to 'maybe'. */
  canPlayType?: (type: string) => CanPlayTypeResult;
}

let installed = false;

export function installMediaFake(options: InstallOptions = {}): MediaFake {
  if (installed) {
    throw new Error('installMediaFake: already installed. Uninstall before installing again; one fake per file.');
  }
  const proto = HTMLMediaElement.prototype;
  const originals = new Map<string, PropertyDescriptor | undefined>();
  for (const name of PROTOTYPE_MEMBERS) {
    originals.set(name, Object.getOwnPropertyDescriptor(proto, name));
  }

  const states = new WeakMap<HTMLMediaElement, FakeState>();
  const controllers = new WeakMap<HTMLMediaElement, MediaController>();
  const touched: HTMLMediaElement[] = [];

  function stateOf(el: HTMLMediaElement): FakeState {
    let s = states.get(el);
    if (!s) {
      s = freshState();
      states.set(el, s);
      controllers.set(el, new MediaController(el, s));
      touched.push(el);
    }
    return s;
  }
  function controllerFor(el: HTMLMediaElement): MediaController {
    stateOf(el);
    const controller = controllers.get(el);
    if (!controller) throw new Error('media fake: controller missing after state creation');
    return controller;
  }

  const define = (name: string, descriptor: PropertyDescriptor) =>
    Object.defineProperty(proto, name, { configurable: true, enumerable: true, ...descriptor });

  define('play', {
    writable: true,
    value(this: HTMLMediaElement) {
      stateOf(this);
      return controllerFor(this).onPlayCalled();
    },
  });
  define('pause', {
    writable: true,
    value(this: HTMLMediaElement) {
      stateOf(this);
      controllerFor(this).onPauseCalled();
    },
  });
  define('load', {
    writable: true,
    value(this: HTMLMediaElement) {
      stateOf(this);
      controllerFor(this).onLoadCalled();
    },
  });
  define('canPlayType', {
    writable: true,
    value(this: HTMLMediaElement, type: string) {
      return options.canPlayType ? options.canPlayType(type) : 'maybe';
    },
  });
  define('currentTime', {
    get(this: HTMLMediaElement) {
      return stateOf(this).currentTime;
    },
    set(this: HTMLMediaElement, value: number) {
      stateOf(this);
      controllerFor(this).onSeekRequested(Number(value));
    },
  });
  for (const key of ['duration', 'paused', 'ended', 'seeking', 'readyState', 'error'] as const) {
    define(key, {
      get(this: HTMLMediaElement) {
        return stateOf(this)[key];
      },
    });
  }
  define('buffered', {
    get(this: HTMLMediaElement) {
      const end = stateOf(this).bufferedEnd;
      return {
        length: end > 0 ? 1 : 0,
        start: () => 0,
        end: () => end,
      };
    },
  });

  installed = true;
  let removed = false;
  return {
    controllerFor,
    audio() {
      const element = document.querySelector('audio');
      if (!element) throw new Error('media fake: no <audio> element is mounted');
      return { element, control: controllerFor(element) };
    },
    touched: () => [...touched],
    uninstall() {
      if (removed) return;
      removed = true;
      for (const [name, descriptor] of originals) {
        if (descriptor) Object.defineProperty(proto, name, descriptor);
        else Reflect.deleteProperty(proto, name);
      }
      installed = false;
    },
  };
}

/**
 * Install the fake for the whole file and remove it afterwards. Call once at
 * the top level of a test file. The returned handle is valid inside tests.
 */
export function withMediaFake(options: InstallOptions = {}): MediaFake {
  let fake: MediaFake | undefined;
  const handle: MediaFake = {
    controllerFor: (el) => current().controllerFor(el),
    audio: () => current().audio(),
    touched: () => current().touched(),
    uninstall: () => fake?.uninstall(),
  };
  function current(): MediaFake {
    if (!fake) throw new Error('withMediaFake: used outside a test; the fake installs in beforeAll');
    return fake;
  }
  beforeAll(() => {
    fake = installMediaFake(options);
  });
  afterAll(() => {
    fake?.uninstall();
    fake = undefined;
  });
  return handle;
}
