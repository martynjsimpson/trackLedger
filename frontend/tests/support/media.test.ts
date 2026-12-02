// @vitest-environment jsdom
// The fake is the pattern every playback test is built on, so it is tested
// itself: a fake that is tidier than a browser makes every later test worthless.
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  HAVE_ENOUGH_DATA,
  MEDIA_ERR_SRC_NOT_SUPPORTED,
  installMediaFake,
  type MediaFake,
} from './media';

const MEMBERS = ['play', 'pause', 'load', 'currentTime', 'duration', 'paused', 'buffered', 'readyState'];

function descriptors() {
  return MEMBERS.map((name) => Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, name));
}

function record(el: HTMLMediaElement): string[] {
  const seen: string[] = [];
  for (const type of [
    'loadstart', 'durationchange', 'loadedmetadata', 'loadeddata', 'canplay', 'canplaythrough', 'play',
    'playing', 'waiting', 'pause', 'seeking', 'seeked', 'timeupdate', 'ended', 'error', 'emptied',
  ]) {
    el.addEventListener(type, () => seen.push(type));
  }
  return seen;
}

let fake: MediaFake | undefined;
afterEach(() => {
  fake?.uninstall();
  fake = undefined;
  vi.useRealTimers();
});

describe('media fake teardown', () => {
  it('restores every prototype descriptor it replaced, by identity', () => {
    const before = descriptors();
    fake = installMediaFake();
    expect(Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'play')?.value).not.toBe(before[0]?.value);
    fake.uninstall();
    // Descriptor objects hold the function and accessor references, so equality
    // here is identity of the original members, not merely of their behaviour.
    expect(descriptors()).toEqual(before);
    expect(Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'play')?.value).toBe(before[0]?.value);
  });

  it('refuses a second install while one is live, so a leak cannot nest silently', () => {
    fake = installMediaFake();
    expect(() => installMediaFake()).toThrow(/already installed/);
  });

  it('can be installed again after uninstall', () => {
    installMediaFake().uninstall();
    fake = installMediaFake();
    expect(fake).toBeDefined();
  });
});

describe('media fake behaviour', () => {
  it('play() with no data emits play then waiting; playing arrives only with canplay data', async () => {
    fake = installMediaFake();
    const el = new Audio();
    const seen = record(el);
    const control = fake.controllerFor(el);
    const promise = el.play();
    expect(seen).toEqual(['play', 'waiting']);
    expect(el.paused).toBe(false);
    control.loadMetadata(200);
    control.canPlay();
    await promise;
    expect(seen).toEqual(['play', 'waiting', 'durationchange', 'loadedmetadata', 'loadeddata', 'canplay', 'playing', 'canplaythrough']);
  });

  it('play() on buffered media emits play then playing', async () => {
    fake = installMediaFake();
    const el = new Audio();
    const control = fake.controllerFor(el);
    control.loadMetadata(60);
    control.canPlay();
    const seen = record(el);
    await el.play();
    expect(seen).toEqual(['play', 'playing']);
  });

  it('buffering emits waiting then canplay and playing', () => {
    fake = installMediaFake();
    const el = new Audio();
    const control = fake.controllerFor(el);
    control.canPlay();
    void el.play();
    const seen = record(el);
    control.stall();
    control.resume();
    expect(seen).toEqual(['waiting', 'canplay', 'playing']);
  });

  it('a seek emits seeking on assignment, then timeupdate and seeked on completion', () => {
    fake = installMediaFake();
    const el = new Audio();
    const control = fake.controllerFor(el);
    control.loadMetadata(100);
    const seen = record(el);
    el.currentTime = 42;
    expect(seen).toEqual(['seeking']);
    expect(el.seeking).toBe(true);
    expect(el.currentTime).toBe(42);
    control.completeSeek();
    expect(seen).toEqual(['seeking', 'timeupdate', 'seeked']);
    expect(el.seeking).toBe(false);
  });

  it('reaching the end emits timeupdate, pause, ended and leaves currentTime at the duration', async () => {
    fake = installMediaFake();
    const el = new Audio();
    const control = fake.controllerFor(el);
    control.loadMetadata(10);
    control.canPlay();
    await el.play();
    const seen = record(el);
    control.end();
    expect(seen).toEqual(['timeupdate', 'pause', 'ended']);
    expect(el.ended).toBe(true);
    expect(el.currentTime).toBe(10);
    expect(el.paused).toBe(true);
  });

  it('fail() exposes the MediaError before the error event, and rejects a pending play()', async () => {
    fake = installMediaFake();
    const el = new Audio();
    const control = fake.controllerFor(el);
    let codeAtEvent: number | undefined;
    el.addEventListener('error', () => (codeAtEvent = el.error?.code));
    const pending = el.play();
    control.fail(MEDIA_ERR_SRC_NOT_SUPPORTED, 'cannot decode');
    await expect(pending).rejects.toBeInstanceOf(DOMException);
    expect(codeAtEvent).toBe(MEDIA_ERR_SRC_NOT_SUPPORTED);
  });

  it('nothing happens on its own: no timer exists and currentTime never moves', () => {
    vi.useFakeTimers();
    fake = installMediaFake();
    const el = new Audio();
    const control = fake.controllerFor(el);
    control.loadMetadata(100);
    control.canPlay();
    void el.play();
    const seen = record(el);
    expect(vi.getTimerCount()).toBe(0);
    vi.advanceTimersByTime(60_000);
    expect(el.currentTime).toBe(0);
    expect(seen).toEqual([]);
    expect(el.readyState).toBe(HAVE_ENOUGH_DATA);
  });

  it('keeps state per element', () => {
    fake = installMediaFake();
    const a = new Audio();
    const b = new Audio();
    fake.controllerFor(a).tick(5);
    expect(a.currentTime).toBe(5);
    expect(b.currentTime).toBe(0);
  });
});
