/**
 * Wording and formatting for the player. Framework-free (ADR-0026, part 3).
 *
 * The bar exists so the owner can tell *which physical copy* is playing, so
 * the copy descriptor is the part that matters most here: container/codec and
 * either a bitrate or an explicit lossless indicator, never a bare filename.
 */

import type { PlaybackFailure } from './mediaState';
import type { PlaybackItem } from './playbackState';
import type { AudioProbe } from '../api';

const CODEC_NAMES: Record<string, string> = {
  mp3: 'MP3',
  flac: 'FLAC',
  aac: 'AAC',
  alac: 'ALAC',
};

const CONTAINER_NAMES: Record<string, string> = {
  mp3: 'MP3',
  flac: 'FLAC',
  mp4: 'MP4',
};

export function filename(path: string): string {
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

export function displayTitle(item: Pick<PlaybackItem, 'title' | 'path'>): string {
  const title = item.title?.trim();
  return title ? title : filename(item.path);
}

/** `null` when there is no artist, so the caller can say so honestly. */
export function displayArtist(item: Pick<PlaybackItem, 'artist'>): string | null {
  const artist = item.artist?.trim();
  return artist ? artist : null;
}

/** The codec as the owner should read it: "AAC (aac-lc)", "FLAC", "unknown". */
export function codecLabel(item: Pick<PlaybackItem, 'audioCodec' | 'codec' | 'container'>): string {
  const family = item.audioCodec ? (CODEC_NAMES[item.audioCodec] ?? item.audioCodec) : null;
  if (family) {
    const detail = item.codec && item.codec.toLowerCase() !== item.audioCodec?.toLowerCase() ? item.codec : null;
    return detail ? `${family} (${detail})` : family;
  }
  if (item.codec) return item.codec;
  return 'unknown codec';
}

/** "FLAC", "MP3", "MP4 / AAC": the container, and the codec when it differs. */
export function formatLabel(item: Pick<PlaybackItem, 'audioCodec' | 'container'>): string {
  const container = item.container ? (CONTAINER_NAMES[item.container] ?? item.container.toUpperCase()) : null;
  const codec = item.audioCodec ? (CODEC_NAMES[item.audioCodec] ?? item.audioCodec.toUpperCase()) : null;
  if (container && codec) return container === codec ? container : `${container} / ${codec}`;
  return container ?? codec ?? 'Unknown format';
}

/**
 * The quality indicator: "Lossless" (with depth and rate where known) or a
 * bitrate. Lossless is stated only when the catalogue says so; an unknown
 * `lossless` with no bitrate is reported as unknown, not assumed lossy.
 */
export function qualityLabel(item: Pick<PlaybackItem, 'lossless' | 'bitrateBps' | 'bitrateMode' | 'bitDepth' | 'sampleRateHz'>): string {
  if (item.lossless === true) {
    const parts = ['Lossless'];
    if (item.bitDepth) parts.push(`${item.bitDepth}-bit`);
    if (item.sampleRateHz) parts.push(`${trimFixed(item.sampleRateHz / 1000)} kHz`);
    return parts.join(' · ');
  }
  if (item.bitrateBps) {
    const rate = `${Math.round(item.bitrateBps / 1000)} kbps`;
    const mode = item.bitrateMode?.trim();
    return mode ? `${rate} ${mode.toUpperCase()}` : rate;
  }
  return 'Bitrate unknown';
}

function trimFixed(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

/** m:ss, or h:mm:ss from an hour. Non-finite or negative values show as 0:00. */
export function formatClock(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return '0:00';
  const total = Math.floor(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const ss = String(s).padStart(2, '0');
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`;
}

/**
 * The element's duration when it has a real one, else the catalogue's, else
 * null. `duration` is NaN before metadata and Infinity for unbounded streams.
 */
export function resolveDuration(elementDuration: number, catalogueSeconds: number | null): number | null {
  if (Number.isFinite(elementDuration) && elementDuration > 0) return elementDuration;
  if (catalogueSeconds !== null && Number.isFinite(catalogueSeconds) && catalogueSeconds > 0) return catalogueSeconds;
  return null;
}

/**
 * Turn an element error code plus the audio endpoint's answer into a failure.
 *
 * A media element reports "not supported" (code 4) both for an undecodable
 * codec and for an HTTP error response, so the code alone cannot be honest
 * about which. Playability is never inferred from the file extension: the
 * element failing on bytes the server did serve is the evidence.
 */
export function classifyFailure(code: number | null, probe: AudioProbe): PlaybackFailure {
  if (probe.status === 401) return { kind: 'signed_out' };
  if (probe.status !== null && probe.status >= 400) {
    return { kind: 'refused', status: probe.status, reason: probe.reason };
  }
  if (probe.status === null) return { kind: 'network' };
  // The server served bytes and the element still failed.
  if (code === 4) return { kind: 'unsupported_codec' };
  if (code === 3) return { kind: 'decode_failed' };
  if (code === 2) return { kind: 'network' };
  return { kind: 'unknown' };
}

const REFUSAL_REASON: Record<string, string> = {
  not_audio: 'This file is not recognised as audio.',
  unsupported_format: 'TrackLedger does not support this audio format for playback.',
  file_missing: 'This file is no longer on disk.',
  file_quarantined: 'This file is quarantined and is not served.',
  path_excluded: 'This file is in an excluded path and is not served.',
  path_escaped: 'This file resolves outside the library and is not served.',
  symlink_refused: 'This file is reached through a symbolic link and is not served.',
  changed_on_disk: 'This file has changed since the last scan. Rescan the library to play it.',
  revision_stale: 'This copy has changed. Refresh the catalogue and select it again.',
  no_revision: 'This file has no analysed revision yet.',
};

/** The sentence shown in the bar for a failure. Names the codec where it matters. */
export function describeFailure(failure: PlaybackFailure, item: PlaybackItem): string {
  const codec = codecLabel(item);
  switch (failure.kind) {
    case 'pending':
      return 'Playback failed. Checking why.';
    case 'unsupported_codec':
      return `This browser cannot decode ${codec} audio. TrackLedger does not transcode.`;
    case 'decode_failed':
      return `The ${codec} audio could not be decoded. The file may be damaged or use features this browser does not support.`;
    case 'network':
      return 'The audio could not be fetched. Check the connection and try again.';
    case 'refused':
      return (failure.reason && REFUSAL_REASON[failure.reason]) || `The server refused to serve this file (HTTP ${failure.status}).`;
    case 'signed_out':
      return 'Your session has ended. Sign in again to play audio.';
    case 'unknown':
      return `Playback failed for an unknown reason (${codec}).`;
  }
}
