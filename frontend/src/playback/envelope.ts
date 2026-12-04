export type Envelope =
  | { status: 'pending'; retry_after_ms: number }
  | { status: 'unavailable' }
  | {
      status: 'ready';
      file_id: string;
      duration_ms?: number;
      encoding: string;
      channel_reduction: string;
      amplitude_scaling: string;
      sample_format: string;
      full_scale: number;
      truncated: boolean;
      bucket_count: number;
      peaks: string;
    };

/** Each bucket occupies an equal fraction of the decoded track. */
export function waveform(data: Envelope | undefined, fileId: string) {
  if (
    data?.status !== 'ready' ||
    data.file_id !== fileId ||
    data.truncated !== false ||
    data.encoding !== 'int16le-minmax-interleaved' ||
    data.sample_format !== 's16le' ||
    data.channel_reduction !== 'peak-across-channels' ||
    data.amplitude_scaling !== 'none' ||
    data.full_scale !== 32767 ||
    !Number.isInteger(data.bucket_count) ||
    data.bucket_count < 1 ||
    data.bucket_count > 8000 ||
    typeof data.peaks !== 'string' ||
    data.peaks.length > 43000
  )
    return null;
  let raw: string;
  try {
    raw = atob(data.peaks);
  } catch {
    return null;
  }
  if (raw.length !== data.bucket_count * 4) return null;
  const view = new DataView(Uint8Array.from(raw, (c) => c.charCodeAt(0)).buffer);
  const y = (v: number) => (1 - Math.max(-1, v / data.full_scale)).toFixed(4);
  let path = '';
  for (let i = 0; i < data.bucket_count; i++) {
    const low = view.getInt16(4 * i, true),
      high = view.getInt16(4 * i + 2, true);
    if (low > high) return null;
    path += `M${i} ${y(high)}h1V${y(low)}h-1Z`;
  }
  return { path, count: data.bucket_count };
}

export function seekTime(x: number, left: number, width: number, duration: number) {
  return Math.max(0, Math.min(1, (x - left) / width)) * duration;
}
