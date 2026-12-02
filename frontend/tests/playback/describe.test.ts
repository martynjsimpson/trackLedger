import { describe, expect, it } from 'vitest';

import {
  classifyFailure, codecLabel, describeFailure, displayArtist, displayTitle, filename, formatClock,
  formatLabel, qualityLabel, resolveDuration,
} from '../../src/playback/describe';
import type { PlaybackItem } from '../../src/playback/playbackState';

const aac: PlaybackItem = {
  fileId: 'f', path: '/music/Album/01 Track.m4a', title: null, artist: null, album: null, container: 'mp4',
  audioCodec: 'aac', codec: 'aac-lc', lossless: false, bitrateBps: 256000, bitrateMode: null, bitDepth: null,
  sampleRateHz: 44100, durationSeconds: 100,
};

describe('classifyFailure', () => {
  it('treats 401 as signed out', () => {
    expect(classifyFailure(4, { status: 401, reason: null })).toEqual({ kind: 'signed_out' });
  });

  it('does not treat 403 as signed out: it is how the server refuses a quarantined or excluded file', () => {
    for (const reason of ['file_quarantined', 'path_excluded', 'path_escaped', 'symlink_refused']) {
      expect(classifyFailure(4, { status: 403, reason })).toEqual({ kind: 'refused', status: 403, reason });
    }
  });

  it('keeps the server reason for any 4xx or 5xx, whatever the element code was', () => {
    expect(classifyFailure(4, { status: 404, reason: 'file_missing' })).toEqual({ kind: 'refused', status: 404, reason: 'file_missing' });
    expect(classifyFailure(3, { status: 500, reason: null })).toEqual({ kind: 'refused', status: 500, reason: null });
  });

  it('names the codec only when the server served bytes and the element still failed', () => {
    expect(classifyFailure(4, { status: 206, reason: null })).toEqual({ kind: 'unsupported_codec' });
    expect(classifyFailure(3, { status: 206, reason: null })).toEqual({ kind: 'decode_failed' });
    expect(classifyFailure(2, { status: 206, reason: null })).toEqual({ kind: 'network' });
    expect(classifyFailure(1, { status: 200, reason: null })).toEqual({ kind: 'unknown' });
  });

  it('reports a probe that could not be made as a network failure, not as a codec problem', () => {
    expect(classifyFailure(4, { status: null, reason: null })).toEqual({ kind: 'network' });
  });
});

describe('describeFailure', () => {
  it('names the codec for an undecodable file and says nothing about the extension', () => {
    const text = describeFailure({ kind: 'unsupported_codec' }, aac);
    expect(text).toContain('AAC (aac-lc)');
    expect(text).toContain('does not transcode');
    expect(text.toLowerCase()).not.toContain('.m4a');
    expect(describeFailure({ kind: 'decode_failed' }, aac)).toContain('AAC (aac-lc)');
  });

  it('explains a refusal from the server reason, falling back to the status', () => {
    expect(describeFailure({ kind: 'refused', status: 403, reason: 'file_quarantined' }, aac)).toContain('quarantined');
    expect(describeFailure({ kind: 'refused', status: 418, reason: 'novel_reason' }, aac)).toContain('HTTP 418');
  });

  it('says honestly when the codec is unknown', () => {
    const bare = { ...aac, audioCodec: null, codec: null };
    expect(describeFailure({ kind: 'unsupported_codec' }, bare)).toContain('unknown codec');
  });
});

describe('labels', () => {
  it('formats container and codec, collapsing when they are the same', () => {
    expect(formatLabel(aac)).toBe('MP4 / AAC');
    expect(formatLabel({ container: 'flac', audioCodec: 'flac' })).toBe('FLAC');
    expect(formatLabel({ container: null, audioCodec: null })).toBe('Unknown format');
  });

  it('states lossless explicitly with depth and rate, and a bitrate otherwise', () => {
    expect(qualityLabel({ lossless: true, bitDepth: 16, sampleRateHz: 44100, bitrateBps: null, bitrateMode: null })).toBe('Lossless · 16-bit · 44.1 kHz');
    expect(qualityLabel({ lossless: false, bitDepth: null, sampleRateHz: 44100, bitrateBps: 320000, bitrateMode: null })).toBe('320 kbps');
  });

  it('never assumes lossy for an unknown file with no bitrate', () => {
    expect(qualityLabel({ lossless: null, bitDepth: null, sampleRateHz: null, bitrateBps: null, bitrateMode: null })).toBe('Bitrate unknown');
  });

  it('describes the codec with its detail only when it adds something', () => {
    expect(codecLabel(aac)).toBe('AAC (aac-lc)');
    expect(codecLabel({ container: 'flac', audioCodec: 'flac', codec: 'flac' })).toBe('FLAC');
  });

  it('falls back to the filename for a missing or blank title, and null for a missing artist', () => {
    expect(displayTitle(aac)).toBe('01 Track.m4a');
    expect(displayTitle({ title: '  ', path: 'C:\\m\\x.mp3' })).toBe('x.mp3');
    expect(displayTitle({ ...aac, title: 'Real' })).toBe('Real');
    expect(displayArtist({ artist: ' ' })).toBeNull();
    expect(displayArtist({ artist: 'A' })).toBe('A');
    expect(filename('/a/b/')).toBe('/a/b/');
  });
});

describe('clock', () => {
  it('formats m:ss and h:mm:ss, and shows nonsense as 0:00', () => {
    expect(formatClock(0)).toBe('0:00');
    expect(formatClock(65.9)).toBe('1:05');
    expect(formatClock(3661)).toBe('1:01:01');
    for (const bad of [NaN, Infinity, -1, null, undefined]) expect(formatClock(bad)).toBe('0:00');
  });

  it('prefers the element duration, else the catalogue, else null', () => {
    expect(resolveDuration(180, 100)).toBe(180);
    expect(resolveDuration(NaN, 100)).toBe(100);
    expect(resolveDuration(Infinity, 100)).toBe(100);
    expect(resolveDuration(NaN, null)).toBeNull();
    expect(resolveDuration(0, 0)).toBeNull();
  });
});
