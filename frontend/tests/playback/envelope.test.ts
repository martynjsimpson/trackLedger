import { expect, it } from 'vitest';
import { seekTime, waveform } from '../../src/playback/envelope';

it('renders signed little-endian extrema only for a complete, recognised envelope', () => {
  const data = {
    status: 'ready' as const,
    file_id: 'one',
    bucket_count: 1,
    peaks: 'AID/fw==',
    full_scale: 32767,
    sample_format: 's16le',
    encoding: 'int16le-minmax-interleaved',
    channel_reduction: 'peak-across-channels',
    amplitude_scaling: 'none',
    truncated: false,
  };
  expect(waveform(data, 'one')?.path).toBe('M0 0.0000h1V2.0000h-1Z');
  for (const patch of [
    { file_id: 'two' },
    { truncated: true },
    { peaks: '??' },
    { bucket_count: 2 },
    { channel_reduction: 'average' },
    { amplitude_scaling: 'normalised' },
    { peaks: '/38AgA==' },
  ]) {
    expect(waveform({ ...data, ...patch }, 'one')).toBeNull();
  }
  expect(seekTime(-2, 0, 100, 50)).toBe(0);
  expect(seekTime(102, 0, 100, 50)).toBe(50);
});
